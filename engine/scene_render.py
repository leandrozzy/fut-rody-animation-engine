#!/usr/bin/env python3
"""Motor de produção de CENA do Fut Rody (chamado pelo backend). Python puro (orquestra Blender, TTS, áudio e FFmpeg).
Entrada: --job job.json  {spec(cena com beats), characters{id:{height_m,dominant_leg,voice_id,...}}, extras, scenario, quality "WxH@fps", voice_providers, t_offset, episode_duration}
Saída: MP4 H.264/AAC da cena + out.report.json. Sem mock: se algo não for suportado, FALHA com mensagem clara (exit 2) ou pede provedor (exit 3).
Limites reais declarados no relatório (ex.: cenário usa campo procedural, extras sem modelo 3D → recusados)."""
import argparse, json, math, os, shutil, subprocess, sys, tempfile, time, wave
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "engine")); sys.path.insert(0, str(ROOT / "backend"))
import audio_mix as am
from providers import Voice, ProviderNotConfigured

class Unsupported(Exception): pass

def die(code, msg): print(("PROVIDER_NOT_CONFIGURED: " if code == 3 else "UNSUPPORTED: ") + msg, flush=True); sys.exit(code)

GOAL_X, SHOT_X, X0 = 12.0, 7.0, -5.0
HUMAN_RIG = {"bolinha": "ball"}

def parse_quality(q):
    wh, _, fps = (q or "1080x1920@30").partition("@"); w, h = wh.split("x"); return int(w), int(h), int(fps or 30)

def compile_plan(job, line_durs):
    """Beats → plano de coreografia/câmera do motor de cena. line_durs[i] = duração real da fala i (do TTS)."""
    spec = job["spec"]; D = float(spec["duration_s"]); W, H, fps = parse_quality(job.get("quality")); chars = job["characters"]
    beats = sorted(spec.get("beats", []), key=lambda b: b["t"])
    names = []
    for b in beats + [{"actor": a} for a in spec.get("characters", [])]:
        for k in ("actor", "to_actor"):
            a = b.get(k)
            if a and a not in names: names.append(a)
    extras = {x["id"] for x in job.get("extras", [])}
    bad = [a for a in names if a in extras]
    if bad: raise Unsupported(f"personagens extras {bad} ainda não têm modelo 3D no motor; remova-os desta cena")
    unk = [a for a in names if a not in chars]
    if unk: raise Unsupported(f"personagens fora do episódio: {unk}")
    if not names: raise Unsupported("cena sem personagens")
    for a in names:
        if not (ROOT / "models" / a / "v2" / f"{a}_rigged.blend").exists(): raise Unsupported(f"{a}: sem modelo riggado")
    # --- bola/futebol
    fb = [b for b in beats if b["type"] in ("carry", "pass", "shot")]; kicks = [b for b in fb if b["type"] in ("pass", "shot")]
    plan = {"schema_version": 2, "episode": {"id": "scene", "title": spec.get("summary", "")}, "format": {"fps": fps, "duration_s": D, "width": W, "height": H, "aspect": "9:16"},
            "pitch": {"goal_x": GOAL_X, "goal_width": 3.2, "goal_height": 1.6, "goal_depth": 1.4}, "ball": {"radius_m": 0.11, "start": [X0, 0.0]}, "characters": {}, "paths": {}, "ball_timeline": [], "celebrate": [], "dialogue": [], "face": [], "validation": {"max_ball_speed_mps": 25.0, "kick_contact_max_m": 0.22}}
    for a in names:
        c = chars[a]; leg = c["dominant_leg"]
        if leg == "pending_user_definition": raise Unsupported(f"{a}: lateralidade pendente")
        plan["characters"][a] = {"model": f"models/{a}/v2/{a}_rigged.blend", "rig": HUMAN_RIG.get(a, "humanoid"), "height_m": float(c["height_m"]),
                                 "dominant_leg": "registry" if a == "rody" else ("right" if leg == "ambidextrous" else leg),
                                 "dominant_leg_status": "ambidestro configurado: perna direita usada nesta cena" if leg == "ambidextrous" else "configurada no app"}
    lane = {a: (1.1 if i % 2 else -1.1) for i, a in enumerate(names)}
    wp = {a: [] for a in names}; tl = []; notes = []
    if kicks:
        holder = fb[0]["actor"]; n = len(kicks); tprev = 0.0; X = [X0 + 3.0 + (SHOT_X - (X0 + 3.0)) * (i / max(n - 1, 1)) for i in range(n)]
        if not any(k["type"] == "shot" for k in kicks): X = [X0 + 3.0 + 1.5 * i for i in range(n)]
        start = (X[0] - min(3.4, 2.2 * kicks[0]["t"]), lane[holder]); plan["ball"]["start"] = [start[0] + 0.8, start[1] + 0.4]; wp[holder].append((0.0, start))
        prev_arrive_adv = None
        for i, k in enumerate(kicks):
            if k["actor"] != holder: raise Unsupported(f"cena {spec.get('idx')}: {k['actor']} chuta mas a bola está com {holder}")
            tk = float(k["t"])
            if tk - tprev < 0.9: raise Unsupported(f"tempo insuficiente (<0,9 s) para conduzir antes do {k['type']} em t={tk}")
            Kp = (X[i], lane[holder]); wp[holder] += [(tk - 0.5, (Kp[0] - 0.6, Kp[1])), (tk, Kp), (tk + 0.4, (Kp[0] + 0.15, Kp[1]))]   # aproxima, planta o pé de apoio e segue
            tl.append({"type": "carry", "actor": holder, "t0": tprev, "t1": tk})
            if k["type"] == "pass":
                to = k.get("to_actor"); tgt_lane = lane[to]; dist = math.hypot(X[i + 1] - X[i] if i + 1 < n else 3.0, tgt_lane - Kp[1]); arr = tk + max(0.8, dist / 6.0)
                tnext = float(kicks[i + 1]["t"]) if i + 1 < n else D
                if tnext - arr < 0.5: raise Unsupported(f"passe em t={tk} chega tarde demais para o próximo chute")
                adv = min(1.8, 2.2 * (tnext - arr)); xr = (X[i + 1] if i + 1 < n else X[i] + 3.0) - adv; Rp = (xr, tgt_lane)
                wp[to].append((arr, Rp)); tl.append({"type": "pass", "actor": holder, "t_kick": tk, "to_actor": to, "t_arrive": arr}); holder = to; tprev = arr
            else:
                gy = 0.9 if lane[holder] < 0 else -0.9; tl.append({"type": "shot", "actor": holder, "t_kick": tk, "target": [GOAL_X + 0.2, gy, 0.45], "t_arrive": tk + 0.65}); tprev = tk + 0.65
        if kicks[-1]["type"] == "pass": tl.append({"type": "carry", "actor": holder, "t0": tprev, "t1": D})
    else:
        notes.append("sem beats de futebol: bola parada no centro")
        plan["ball"]["start"] = [1.6, 0.0]
        for i, a in enumerate(names): wp[a].append((0.0, (-0.2 + 0.0 * i, (i - (len(names) - 1) / 2) * 1.3)))
    plan["ball_timeline"] = tl
    # espectadores/atores sem passe: seguem a ação à distância curta
    cx = [e[1][0] for a in names for e in wp[a]] or [0]
    for i, a in enumerate(names):
        pts = sorted(wp[a]);
        if not pts: pts = [(0.0, (np.mean(cx) - 1.8, lane[a] * 2.0))]
        if pts[0][0] > 0.05: pts.insert(0, (0.0, (pts[0][1][0] - 1.5, pts[0][1][1])))
        last = pts[-1]
        if last[0] < D - 0.05: pts.append((D, (last[1][0] + (0.8 if kicks else 0.0), last[1][1])))
        # remove tempos duplicados/muito próximos
        clean = []
        for t, p in pts:
            if clean and t - clean[-1][0] < 0.08: continue
            clean.append((t, p))
        plan["paths"][a] = [[round(t, 3), round(p[0], 3), round(p[1], 3)] for t, p in clean]
    # --- falas / faces / celebrações
    li = 0; dialogue = []
    for b in beats:
        if b["type"] == "talk":
            dur = line_durs[li]; li += 1; dialogue.append({"actor": b["actor"], "text": b["text"], "t": float(b["t"]), "emotion": b.get("emotion"), "dur": dur})
            if float(b["t"]) + dur > D: raise Unsupported(f"fala '{b['text'][:20]}…' ({dur:.1f}s) não cabe na cena de {D}s")
            others = [a for a in names if a != b["actor"]]; lst = b.get("to_actor") if b.get("to_actor") in names else (others[0] if others else None)
            if lst:
                for a, tg in ((b["actor"], lst), (lst, b["actor"])): plan["face"].append({"actor": a, "target": tg, "t0": float(b["t"]) - 0.15, "t1": float(b["t"]) + dur + 0.4})
        if b["type"] == "celebrate":
            who = [b["actor"]] if b.get("actor") in names else names
            for a in who: plan["celebrate"].append({"actor": a, "t0": float(b["t"]), "t1": min(D, float(b["t"]) + 3.0)})
    plan["dialogue"] = [{k: v for k, v in d.items() if k != "dur"} for d in dialogue]
    # --- direção de câmera por finalidade narrativa
    segs = []   # (t0, t1, kind, target)
    for d in dialogue: segs.append((d["t"] - 0.1, d["t"] + d["dur"] + 0.3, "close" if d["emotion"] in ("empolgado", "emocionado", "feliz", "animado", "alegre", "surpreso", "triste") else "two_shot", d["actor"]))
    for k in kicks:
        if k["type"] == "shot": segs.append((k["t"] - 0.9, k["t"] + 0.3, "behind_shooter", k["actor"]))
    for c in plan["celebrate"]: segs.append((c["t0"], c["t1"], "close", c["actor"]))
    segs = sorted(((max(0, a), min(D, b), k, t) for a, b, k, t in segs if b > a), key=lambda s: s[0]); shots = []; t = 0.0
    for a, b, k, tg in segs:
        a = max(a, t)
        if b - a < 0.6: continue
        if a - t >= 0.1: shots.append({"t0": t, "t1": a, "kind": "follow_ball" if kicks else "two_shot", "target": ",".join(names[:2])})
        shots.append({"t0": a, "t1": b, "kind": k, "target": tg or ",".join(names[:2])}); t = b
    if t < D: shots.append({"t0": t, "t1": D, "kind": "follow_ball" if kicks else "two_shot", "target": ",".join(names[:2])})
    # funde planos curtos (<0.8s) no anterior
    out = []
    for s in shots:
        if out and s["t1"] - s["t0"] < 0.8: out[-1]["t1"] = s["t1"]
        else: out.append(s)
    out[0]["t0"] = 0.0; out[-1]["t1"] = D + 1; plan["shots"] = out; plan["_notes"] = notes
    return plan, dialogue

def synth_lines(job, tmp):
    spec = job["spec"]; vp = Voice(job.get("voice_providers", {})); out = []; used = []
    for i, b in enumerate([b for b in sorted(spec.get("beats", []), key=lambda b: b["t"]) if b["type"] == "talk"]):
        vid = job["characters"].get(b["actor"], {}).get("voice_id")
        if not vid: raise Unsupported(f"{b['actor']}: sem voz permanente")
        ext = "mp3" if vid.startswith("elevenlabs") else "wav"; raw = Path(tmp) / f"raw{i}.{ext}"
        try: vp.synth(vid, b["text"], str(raw))
        except ProviderNotConfigured as e: die(3, str(e))
        wav = Path(tmp) / f"line{i}.wav"; subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(raw), "-ar", "44100", "-ac", "1", "-af", "loudnorm=I=-18:TP=-2:LRA=7", str(wav)], check=True)
        x, sr = am.read_wav(wav); out.append((b, x)); used.append({"actor": b["actor"], "voice": vid, "tier": "provisoria (Piper)" if vid.startswith("piper") else "neural"})
    return out, used

def prepare(job, work):
    """Fase 1: síntese de voz, plano, validação física/lateralidade, áudio. Grava tudo em `work`."""
    blender = os.environ.get("BLENDER_BIN") or shutil.which("blender")
    if not blender: die(3, "BLENDER_BIN não definido")
    try:
        lines, voices_used = synth_lines(job, work)
        plan, dialogue = compile_plan(job, [len(x) / 44100 for _, x in lines])
    except Unsupported as e: die(2, str(e))
    W, H, fps = parse_quality(job.get("quality")); D = float(job["spec"]["duration_s"]); N = int(round(D * fps))
    plan_f = work / "plan.json"; plan_f.write_text(json.dumps(plan, ensure_ascii=False))
    env_lines = [{"actor": d["actor"], "t": d["t"], "duration": round(len(x) / 44100, 3), "env": am.env_per_frame(x, 44100, fps)} for d, (b, x) in zip(dialogue, lines)]
    (work / "dialogue.json").write_text(json.dumps({"lines": env_lines}))
    rep_run = subprocess.run([blender, "-b", "-noaudio", "--python", str(ROOT / "engine" / "pilot_build.py"), "--", "--plan", str(plan_f), "--out", str(work), "--audio", str(work / "dialogue.json"), "--report-only"], capture_output=True, text=True)
    line = next((l for l in rep_run.stdout.splitlines() if l.startswith("BUILD_REPORT")), None)
    if not line: die(2, "motor Blender falhou: " + (rep_run.stdout + rep_run.stderr)[-500:])
    rep = json.loads(line[13:])
    if plan["ball_timeline"]:
        if not (rep["ball_max_speed_ok"] and rep["ball_teleports_gt_0.9m_per_frame"] == 0 and not rep["ball_below_floor"]): die(2, f"validação da bola reprovada: {rep}")
        if not (rep["kick_foot_is_dominant_leg"] and rep["kick_contact_ok"]): die(2, f"chute reprovado (perna dominante/contato): {rep['kicks']}")
    lines_mix = [(d["t"], x) for d, (b, x) in zip(dialogue, lines)]
    off = float(job.get("t_offset", 0)); rng = np.random.default_rng(7); sr = am.SR; voice = np.zeros(int(D * sr)); fx = np.zeros_like(voice)
    for t, x in lines_mix: am.put(voice, x * 0.95, t)
    m = am.music(off + D, 124, rng)[int(off * sr):int((off + D) * sr)] * 0.33
    vm = np.convolve(np.abs(voice), np.ones(int(0.12 * sr)) / int(0.12 * sr), "same"); duck = 1 - 0.55 * np.clip(vm * 30, 0, 1); m = m[:len(duck)] * duck[:len(m)]
    for e in rep["events"]:
        if e["type"] in ("kick", "shot"): am.put(fx, am.sfx_kick(rng), e["t"], 0.9 if e["type"] == "shot" else 0.6)
        if e["type"] == "goal": am.put(fx, am.sfx_net(rng), e["t"], 0.8); am.put(fx, am.sfx_crowd(min(3.2, D - e["t"] - 0.1), rng), e["t"] + 0.1, 0.55)
    mix = np.zeros_like(voice); mix[:len(m)] += m; mix += voice + fx; pk = np.abs(mix).max(); mix = mix / pk * 0.89 if pk > 0.89 else mix
    am.write_wav(work / "mix.wav", np.column_stack([mix, np.roll(mix, 12) * 0.98]).reshape(-1))
    meta = {"W": W, "H": H, "fps": fps, "N": N, "D": D, "voices": voices_used, "build": rep, "notes": plan.get("_notes"), "scenario_requested": (job.get("scenario") or {}).get("id")}
    (work / "meta.json").write_text(json.dumps(meta, ensure_ascii=False)); return meta

def render_range(work, A, B, scale, samples, threads=None):
    blender = os.environ.get("BLENDER_BIN") or shutil.which("blender")
    cmd = [blender, "-b", "-noaudio"] + (["-t", str(threads)] if threads else []) + ["--python", str(ROOT / "engine" / "pilot_build.py"), "--", "--plan", str(work / "plan.json"), "--out", str(work),
           "--audio", str(work / "dialogue.json"), "--render", f"{A}-{B}", "--samples", str(samples), "--scale", str(scale)]
    return subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

def compose(work, out, scale, samples):
    meta = json.loads((work / "meta.json").read_text()); N, fps, W, H = meta["N"], meta["fps"], meta["W"], meta["H"]
    n = len(list((work / "frames").glob("f_*.png")))
    if n != N: die(2, f"render incompleto: {n}/{N} quadros")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(fps), "-i", str(work / "frames" / "f_%04d.png"), "-i", str(work / "mix.wav"), "-c:v", "libx264", "-preset", "slow", "-crf", "17", "-pix_fmt", "yuv420p",
                    "-vf", f"scale={W * scale // 100 // 2 * 2}:{H * scale // 100 // 2 * 2}", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", "-shortest", str(out)], check=True)
    report = {"scene": None, "duration_s": meta["D"], "fps": fps, "render": {"w": W * scale // 100, "h": H * scale // 100, "samples": samples, "scale_pct": scale}, "voices": meta["voices"], "build": meta["build"], "plan_notes": meta["notes"],
              "limites_declarados": ["cenário: campo procedural do motor (catálogo de cenários ainda sem modelos 3D)", "movimento: FK procedural (sem mocap)", "boca: sem articulação (malha Meshy sem boca separada)", "aprovação artística pendente"],
              "scenario_requested": meta["scenario_requested"], "scenario_applied": False}
    Path(str(out) + ".report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1))

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--job"); ap.add_argument("--out"); ap.add_argument("--progress"); ap.add_argument("--phase", default="all", choices=["all", "prepare", "render", "compose"])
    ap.add_argument("--work"); ap.add_argument("--frames", help="A-B (fase render)"); a = ap.parse_args()
    scale = int(os.environ.get("FUTRODY_RENDER_SCALE", "100")); samples = int(os.environ.get("FUTRODY_SAMPLES", "48"))
    prog = lambda f: Path(a.progress).write_text(f"{f:.3f}") if a.progress else None
    work = Path(a.work) if a.work else Path(tempfile.mkdtemp(prefix="scene_")); work.mkdir(parents=True, exist_ok=True)
    if a.phase in ("all", "prepare"):
        meta = prepare(json.loads(Path(a.job).read_text(encoding="utf-8")), work); prog(0.06)
        if a.phase == "prepare": print("OK", meta["N"], "quadros"); return
    if a.phase == "render":
        A, B = map(int, a.frames.split("-")); p = render_range(work, A, B, scale, samples); sys.exit(p.wait())
    if a.phase == "all":
        meta = json.loads((work / "meta.json").read_text()); N = meta["N"]; nproc = max(1, min(int(os.environ.get("FUTRODY_RENDER_PROCS", os.cpu_count() or 1)), 8)); per = math.ceil(N / nproc)
        procs = [render_range(work, i * per + 1, min(N, (i + 1) * per), scale, samples, max(1, (os.cpu_count() or 1) // nproc)) for i in range(nproc) if i * per + 1 <= N]
        while any(p.poll() is None for p in procs): prog(0.06 + 0.88 * len(list((work / "frames").glob("f_*.png"))) / N); time.sleep(1)
        if any(p.returncode for p in procs): die(2, "falha em processo de render")
    compose(work, Path(a.out), scale, samples); prog(1.0)
    if not a.work: shutil.rmtree(work, ignore_errors=True)
    print("OK")

if __name__ == "__main__": main()
