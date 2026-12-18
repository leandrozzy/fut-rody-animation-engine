#!/usr/bin/env python3
"""Áudio do episódio: falas (Piper TTS, vozes de voices/voices.json), trilha instrumental
original sintetizada, efeitos (chute, rede, torcida) e mixagem com ducking.

Uso: python engine/audio_mix.py --plan episodes/ep001_piloto/plan.json --report out/build_report.json \
        --models DIR_ONNX --out out/audio
Saídas: dialogue.json (envelopes por quadro p/ boca/cabeça), mix.wav (estéreo 44,1 kHz), audio_report.json.
Tudo gerado localmente, sem serviço pago e sem material de terceiros (trilha 100% procedural)."""
import argparse, json, subprocess, sys, wave
from pathlib import Path
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
ROOT = Path(__file__).resolve().parent.parent
SR = 44100


def read_wav(p):
    w = wave.open(str(p)); n = w.getnframes(); ch = w.getnchannels()
    x = np.frombuffer(w.readframes(n), dtype=np.int16).astype(np.float32) / 32768.0
    return (x.reshape(-1, ch).mean(axis=1) if ch > 1 else x), w.getframerate()


def write_wav(p, st):
    st = np.clip(st, -1, 1); pcm = (st * 32767).astype(np.int16)
    with wave.open(str(p), "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR); w.writeframes(pcm.tobytes())


def env_per_frame(x, sr, fps):
    h = int(sr / fps); n = len(x) // h + 1
    e = np.array([np.sqrt(np.mean(x[i * h:(i + 1) * h] ** 2)) if len(x[i * h:(i + 1) * h]) else 0 for i in range(n)])
    return (e / (e.max() + 1e-9)).round(3).tolist()


# ---------- síntese procedural ----------
def adsr(n, a=0.005, d=0.1, s=0.5, r=0.1):
    e = np.ones(n) * s; na, nd, nr = int(a * SR), int(d * SR), int(r * SR)
    e[:na] = np.linspace(0, 1, max(na, 1)); e[na:na + nd] = np.linspace(1, s, max(nd, 1))[:max(0, min(nd, n - na))]
    if nr: e[-nr:] *= np.linspace(1, 0, nr)[:len(e[-nr:])]
    return e


def tone(f, dur, kind="saw", vol=0.3):
    n = int(dur * SR); t = np.arange(n) / SR
    if kind == "saw": w = 2 * ((t * f) % 1) - 1; w = 0.5 * w + 0.5 * np.sin(2 * np.pi * f * t)
    elif kind == "sq": w = np.sign(np.sin(2 * np.pi * f * t)) * 0.5 + 0.5 * np.sin(2 * np.pi * f * t)
    else: w = np.sin(2 * np.pi * f * t)
    return w * adsr(n, 0.004, 0.08, 0.45, 0.06) * vol


def midi(n): return 440.0 * 2 ** ((n - 69) / 12)


def drum_kick():
    n = int(0.28 * SR); t = np.arange(n) / SR; f = 110 * np.exp(-t * 18) + 45
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 11)


def drum_hat(rng):
    n = int(0.05 * SR); x = rng.standard_normal(n); x = np.diff(x, prepend=0); return x * np.exp(-np.arange(n) / SR * 90) * 0.5


def drum_snare(rng):
    n = int(0.16 * SR); t = np.arange(n) / SR; return (rng.standard_normal(n) * 0.7 + np.sin(2 * np.pi * 190 * t) * 0.4) * np.exp(-t * 22)


def put(buf, x, at, g=1.0):
    i = int(at * SR)
    if i >= len(buf): return
    j = min(len(buf), i + len(x)); buf[i:j] += x[:j - i] * g


def music(dur, bpm, rng):
    buf = np.zeros(int(dur * SR)); beat = 60.0 / bpm
    prog = [(48, [60, 64, 67]), (45, [57, 60, 64]), (41, [53, 57, 60]), (43, [55, 59, 62])]  # C Am F G
    nb = int(dur / beat) + 1
    for b in range(nb):
        t = b * beat; bar = b // 4; root, chord = prog[bar % 4]
        put(buf, tone(midi(root), beat * 0.9, "sin", 0.55), t)                                 # baixo
        for k, off in enumerate((0, 0.5)):                                                      # arpejo (colcheias)
            nt = chord[(b * 2 + k) % 3] + 12
            put(buf, tone(midi(nt), beat * 0.45, "sq", 0.16), t + off * beat)
        if b % 4 == 0 and b % 16 == 0 or b % 4 in (0, 2): put(buf, drum_kick() * 0.9, t)
        if b % 4 in (1, 3): put(buf, drum_snare(rng) * 0.5, t)
        for h in (0.0, 0.5): put(buf, drum_hat(rng), t + h * beat, 0.5)
        if b % 8 == 0:                                                                          # acorde sustentado
            for nt in chord: put(buf, tone(midi(nt + 12), beat * 3.6, "saw", 0.07), t)
        mel = [0, 2, 4, 7, 4, 2, 0, -3][b % 8]                                                  # melodia simples
        if b >= 4: put(buf, tone(midi(chord[0] + 24 + mel), beat * 0.8, "sq", 0.11), t + 0.0)
    fade = np.ones_like(buf); k = int(0.8 * SR); fade[-k:] = np.linspace(1, 0, k); return buf * fade


def sfx_kick(rng):
    n = int(0.22 * SR); t = np.arange(n) / SR
    return (np.sin(2 * np.pi * (150 * np.exp(-t * 25) + 55) * t) * 0.9 + rng.standard_normal(n) * 0.25 * np.exp(-t * 60)) * np.exp(-t * 14)


def sfx_net(rng):
    n = int(0.7 * SR); t = np.arange(n) / SR; x = rng.standard_normal(n)
    k = 40; x = np.convolve(x, np.ones(k) / k, "same") * 3 + 0.2 * rng.standard_normal(n)
    return x * np.exp(-t * 5) * (1 + 0.5 * np.sin(2 * np.pi * 14 * t))


def sfx_crowd(dur, rng):
    n = int(dur * SR); t = np.arange(n) / SR; x = rng.standard_normal(n)
    k = 6; x = np.convolve(x, np.ones(k) / k, "same")
    return x * (np.sin(np.pi * np.clip(t / dur, 0, 1)) ** 1.5) * (0.8 + 0.2 * np.sin(2 * np.pi * 5 * t)) * 0.9


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan", required=True); ap.add_argument("--report"); ap.add_argument("--models", required=True)
    ap.add_argument("--out", required=True); ap.add_argument("--voice-assign", help="JSON {ator: voice_id} (sobrepõe voices.json)")
    a = ap.parse_args()
    plan = json.loads(Path(a.plan).read_text(encoding="utf-8")); out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    lib = json.loads((ROOT / "voices/voices.json").read_text(encoding="utf-8"))
    assign = dict(lib["character_assignments"]); assign.update(plan.get("voices", {}))
    if a.voice_assign: assign.update(json.loads(a.voice_assign))
    fps = plan["format"]["fps"]; dur = plan["format"]["duration_s"]; rng = np.random.default_rng(7)
    from tts import synth
    total = np.zeros(int(dur * SR)); voice = np.zeros_like(total); lines = []
    for i, d in enumerate(plan["dialogue"]):
        v = assign.get(d["actor"])
        if not v: sys.exit(f"ERRO: {d['actor']} sem voz definida (configure no aplicativo)")
        wp = out / f"line_{i}_{d['actor']}.wav"; synth(v, d["text"], wp, a.models, SR)
        x, sr = read_wav(wp); assert sr == SR
        put(voice, x * 0.95, d["t"]); lines.append({"actor": d["actor"], "t": d["t"], "duration": round(len(x) / SR, 3), "text": d["text"], "voice": v, "env": env_per_frame(x, SR, fps)})
        if d["t"] + len(x) / SR > dur: sys.exit(f"ERRO: fala {i} ultrapassa a duração do episódio")
    (out / "dialogue.json").write_text(json.dumps({"lines": lines}, ensure_ascii=False))
    m = music(dur, plan.get("music", {}).get("bpm", 124), rng) * 0.33
    vmask = np.convolve(np.abs(voice), np.ones(int(0.12 * SR)) / int(0.12 * SR), "same"); duck = 1 - 0.55 * np.clip(vmask * 30, 0, 1)
    duck = np.convolve(duck, np.ones(int(0.05 * SR)) / int(0.05 * SR), "same"); m *= duck
    fx = np.zeros_like(total)
    ev = json.loads(Path(a.report).read_text())["events"] if a.report else []
    for e in ev:
        if e["type"] in ("kick", "shot"): put(fx, sfx_kick(rng), e["t"], 0.9 if e["type"] == "shot" else 0.6)
        if e["type"] == "goal": put(fx, sfx_net(rng), e["t"], 0.8); put(fx, sfx_crowd(min(3.2, dur - e["t"] - 0.1), rng), e["t"] + 0.1, 0.55)
    mix = m + voice * 1.0 + fx
    peak = np.abs(mix).max(); mix = mix / peak * 0.89 if peak > 0.89 else mix
    l = mix * 1.0; r = np.roll(mix, 12) * 0.98  # leve largura estéreo
    write_wav(out / "mix.wav", np.column_stack([l, r]).reshape(-1))
    rep = {"duration_s": dur, "peak": round(float(np.abs(mix).max()), 3), "rms_db": round(float(20 * np.log10(np.sqrt(np.mean(mix ** 2)) + 1e-9)), 1),
           "lines": [{k: v for k, v in l_.items() if k != "env"} for l_ in lines], "events_used": ev, "voices": assign,
           "music": "procedural original, 124 BPM, Dó–Lám–Fá–Sol", "provisional_voices": True}
    (out / "audio_report.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1)); print(json.dumps(rep, ensure_ascii=False))


if __name__ == "__main__":
    main()
