#!/usr/bin/env python3
"""Backend Fut Rody Studio (stdlib + SQLite). API REST JSON, autenticação por token, fila persistente com worker,
progresso por cena, cancelamento, retomada, cache por hash de cena, memória narrativa/temporadas.
Uso: FUTRODY_DATA=./data python3 backend/server.py --port 8080"""
import argparse, hashlib, hmac, json, os, re, secrets, shutil, subprocess, sys, threading, time, traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from db import DB
from providers import LLM, Voice, ProviderNotConfigured

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("FUTRODY_DATA", ROOT / "backend" / "data")); DATA.mkdir(parents=True, exist_ok=True)
(DATA / "media").mkdir(exist_ok=True)
LEGS = ("left", "right", "ambidextrous", "pending_user_definition")
SCENARIOS = json.loads((ROOT / "sets" / "catalog.json").read_text(encoding="utf-8")) if (ROOT / "sets" / "catalog.json").exists() else []
db = None

def hash_pw(pw, salt): return hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), 200_000).hex()

def seed_characters():
    src = json.loads((ROOT / "characters" / "characters.json").read_text(encoding="utf-8"))
    for cid in src["canonical_cast"]:
        if db.one("SELECT id FROM characters WHERE id=?", (cid,)): continue
        c = src["characters"][cid]; lt = c.get("locked_traits", {})
        data = {"id": cid, "name": c["display_name"], "role": c.get("role"), "kind": c.get("kind"), "height_m": None, "age": None, "personality": None,
                "dominant_leg": lt.get("dominant_leg", "pending_user_definition"), "dominant_hand": lt.get("handedness", "pending_user_definition"), "voice_id": None,
                "locked": cid == "rody", "model_status": "nao_aprovado"}
        db.x("INSERT INTO characters(id,data) VALUES(?,?)", (cid, json.dumps(data, ensure_ascii=False)))

def chars(): return [json.loads(r["data"]) for r in db.q("SELECT data FROM characters")]

class Err(Exception):
    def __init__(s, code, msg, **kw): s.code, s.msg, s.kw = code, msg, kw

# ---------------- cenários (recomendação por regras; NÃO é IA) ----------------
def recommend_scenarios(idea, n=3, exclude=()):
    words = set(re.findall(r"\w+", (idea or "").lower())); sc = []
    for s in SCENARIOS:
        if s["id"] in exclude: continue
        score = len(words & set(s.get("keywords", []))) + (0.5 if s.get("default") else 0)
        sc.append((score, s))
    sc.sort(key=lambda t: -t[0]); return [dict(s, score=sc_) for sc_, s in sc[:n]]

# ---------------- roteiro (IA) ----------------
PLOT_SYS = ("Você é roteirista de série infantil de animação 3D (Fut Rody), em português do Brasil. Responda SOMENTE JSON válido com: "
            "title, logline, acts{intro,development,conflict,resolution}, scenes[{idx,location,summary,characters,emotions,dialogue[{actor,text,emotion}],camera,duration_s,action}], continuity_notes. "
            "Respeite lateralidade (Rody canhoto), use só os personagens fornecidos e os extras indicados. Soma das durações = duração pedida.")
def generate_plot(ep, feedback=None):
    cfg = db.setting("providers", {}).get("llm", {})
    cast = [c for c in chars() if c["id"] in json.loads(ep["characters"])]
    mem = (db.one("SELECT memory FROM series WHERE id=?", (ep["series_id"],)) or {}).get("memory") or "[]"
    prompt = json.dumps({"ideia": ep["idea"], "duracao_s": ep["duration_s"], "personagens": cast, "extras": ep["extras"], "cenario": json.loads(ep["scenario"] or "null"),
                         "memoria_narrativa": json.loads(mem)[-10:], "ajustes_do_usuario": feedback, "plot_anterior": json.loads(ep["plot"]) if ep["plot"] else None}, ensure_ascii=False)
    txt = LLM(cfg).complete(PLOT_SYS, prompt)
    m = re.search(r"\{.*\}", txt, re.S)
    if not m: raise Err(502, "LLM não devolveu JSON", raw=txt[:300])
    plot = json.loads(m.group(0)); tot = sum(s.get("duration_s", 0) for s in plot.get("scenes", []))
    if abs(tot - ep["duration_s"]) > max(2, ep["duration_s"] * 0.1): raise Err(422, f"duração do roteiro ({tot}s) diverge do pedido ({ep['duration_s']}s); regenere", plot=plot)
    return plot

# ---------------- produção ----------------
def scene_hash(ep, spec):
    cc = {c["id"]: {k: c[k] for k in ("height_m", "dominant_leg", "voice_id", "personality", "age")} for c in chars() if c["id"] in json.loads(ep["characters"])}
    return hashlib.sha256(json.dumps([spec, cc, ep["scenario"], ep["quality"]], sort_keys=True, ensure_ascii=False).encode()).hexdigest()

def create_scenes(ep_id):
    ep = db.one("SELECT * FROM episodes WHERE id=?", (ep_id,)); plot = json.loads(ep["plot"])
    old = {r["idx"]: r for r in db.q("SELECT * FROM scenes WHERE episode_id=?", (ep_id,))}
    for i, spec in enumerate(plot["scenes"]):
        h = scene_hash(ep, spec)
        if i in old:
            if old[i]["hash"] == h: continue            # cena inalterada: mantém resultado (correção só reprocessa afetadas)
            db.x("UPDATE scenes SET spec=?,hash=?,status='queued',progress=0,artifact=NULL,error=NULL WHERE id=?", (json.dumps(spec, ensure_ascii=False), h, old[i]["id"]))
        else: db.x("INSERT INTO scenes(episode_id,idx,spec,hash,status,progress) VALUES(?,?,?,?,'queued',0)", (ep_id, i, json.dumps(spec, ensure_ascii=False), h))
    db.x("DELETE FROM scenes WHERE episode_id=? AND idx>=?", (ep_id, len(plot["scenes"])))

def enqueue(ep_id):
    create_scenes(ep_id)
    if db.one("SELECT id FROM jobs WHERE episode_id=? AND status IN ('queued','running')", (ep_id,)): return
    db.x("INSERT INTO jobs(episode_id,status,created,updated) VALUES(?,?,?,?)", (ep_id, "queued", time.time(), time.time()))
    db.x("UPDATE episodes SET status='queued',updated=? WHERE id=?", (time.time(), ep_id))

class Executors:
    """Renderizadores de cena. 'blender' usa o motor real (engine/scene_render.py); 'test' só existe para testar a fila e NUNCA produz vídeo de episódio."""
    @staticmethod
    def blender(ep, scene, out):
        script = ROOT / "engine" / "scene_render.py"
        if not script.exists(): raise ProviderNotConfigured("executor blender: engine/scene_render.py ainda não implementado")
        blender = os.environ.get("BLENDER_BIN") or shutil.which("blender")
        if not blender: raise ProviderNotConfigured("executor blender: BLENDER_BIN não definido")
        subprocess.run([blender, "-b", "-noaudio", "--python", str(script), "--", "--spec", json.dumps(scene), "--out", str(out)], check=True)
    @staticmethod
    def test(ep, scene, out):
        if os.environ.get("FUTRODY_ALLOW_TEST_EXECUTOR") != "1": raise ProviderNotConfigured("executor de teste desabilitado")
        d = scene["spec"].get("duration_s", 1); time.sleep(float(os.environ.get("FUTRODY_TEST_DELAY", "0.05")))
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"color=c=gray:s=270x480:d={d}:r=10", "-pix_fmt", "yuv420p", str(out)], check=True)

def worker_loop(stop):
    db.x("UPDATE jobs SET status='queued' WHERE status='running'")   # recuperação após queda
    while not stop.is_set():
        job = db.one("SELECT * FROM jobs WHERE status='queued' ORDER BY id LIMIT 1")
        if not job: stop.wait(0.3); continue
        try: run_job(job)
        except Exception as e:
            db.x("UPDATE jobs SET status='failed',log=log||?,updated=? WHERE id=?", (traceback.format_exc()[-800:], time.time(), job["id"]))
            db.x("UPDATE episodes SET status='failed',updated=? WHERE id=?", (time.time(), job["episode_id"]))

def run_job(job):
    ep = db.one("SELECT * FROM episodes WHERE id=?", (job["episode_id"],)); jid = job["id"]
    db.x("UPDATE jobs SET status='running',updated=? WHERE id=?", (time.time(), jid)); db.x("UPDATE episodes SET status='producing' WHERE id=?", (ep["id"],))
    ex = getattr(Executors, os.environ.get("FUTRODY_EXECUTOR", "blender")); edir = DATA / "media" / f"ep{ep['id']}"; edir.mkdir(parents=True, exist_ok=True)
    for sc in db.q("SELECT * FROM scenes WHERE episode_id=? ORDER BY idx", (ep["id"],)):
        if db.one("SELECT cancel FROM jobs WHERE id=?", (jid,))["cancel"]:
            db.x("UPDATE jobs SET status='cancelled' WHERE id=?", (jid,)); db.x("UPDATE episodes SET status='cancelled' WHERE id=?", (ep["id"],)); return
        if sc["status"] == "done" and sc["artifact"] and Path(sc["artifact"]).exists(): continue
        hit = db.one("SELECT artifact FROM cache WHERE hash=?", (sc["hash"],))
        if hit and Path(hit["artifact"]).exists():
            db.x("UPDATE scenes SET status='done',progress=1,artifact=?,error='cache' WHERE id=?", (hit["artifact"], sc["id"])); continue
        out = DATA / "media" / f"scene_{sc['hash'][:16]}.mp4"; db.x("UPDATE scenes SET status='rendering',progress=0.1 WHERE id=?", (sc["id"],))
        try:
            ex(ep, {"spec": json.loads(sc["spec"]), "idx": sc["idx"]}, out)
        except ProviderNotConfigured as e:
            db.x("UPDATE scenes SET status='blocked',error=? WHERE id=?", (str(e), sc["id"])); db.x("UPDATE jobs SET status='blocked',log=? WHERE id=?", (str(e), jid))
            db.x("UPDATE episodes SET status='blocked' WHERE id=?", (ep["id"],)); return
        except Exception as e:
            db.x("UPDATE scenes SET status='failed',error=? WHERE id=?", (str(e)[:300], sc["id"])); db.x("UPDATE jobs SET status='failed',log=? WHERE id=?", (str(e)[:300], jid))
            db.x("UPDATE episodes SET status='failed' WHERE id=?", (ep["id"],)); return
        db.x("INSERT OR REPLACE INTO cache(hash,artifact,created) VALUES(?,?,?)", (sc["hash"], str(out), time.time()))
        db.x("UPDATE scenes SET status='done',progress=1,artifact=? WHERE id=?", (str(out), sc["id"]))
    arts = [r["artifact"] for r in db.q("SELECT artifact FROM scenes WHERE episode_id=? ORDER BY idx", (ep["id"],))]
    lst = edir / "list.txt"; lst.write_text("".join(f"file '{a}'\n" for a in arts)); final = edir / "episode.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(final)], check=True)
    db.x("UPDATE episodes SET status='done',video=?,updated=? WHERE id=?", (str(final), time.time(), ep["id"])); db.x("UPDATE jobs SET status='done',updated=? WHERE id=?", (time.time(), jid))
    remember(ep["id"])

def remember(ep_id):
    ep = db.one("SELECT * FROM episodes WHERE id=?", (ep_id,)); plot = json.loads(ep["plot"])
    s = db.one("SELECT * FROM series WHERE id=?", (ep["series_id"],)); mem = json.loads(s["memory"] or "[]")
    mem.append({"season": ep["season"], "episode": ep["number"], "title": plot.get("title"), "logline": plot.get("logline"), "continuity": plot.get("continuity_notes")})
    db.x("UPDATE series SET memory=? WHERE id=?", (json.dumps(mem, ensure_ascii=False), s["id"]))

def progress(ep_id):
    sc = db.q("SELECT idx,status,progress,error FROM scenes WHERE episode_id=? ORDER BY idx", (ep_id,)); n = max(len(sc), 1)
    job = db.one("SELECT status,log FROM jobs WHERE episode_id=? ORDER BY id DESC LIMIT 1", (ep_id,))
    return {"percent": round(100 * sum(s["progress"] for s in sc) / n, 1), "scenes": sc, "job": job}

# ---------------- API ----------------
class H(BaseHTTPRequestHandler):
    server_version = "FutRodyStudio/0.1"
    def log_message(self, *a): pass
    def send(self, code, obj, ctype="application/json"):
        b = obj if isinstance(obj, bytes) else json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code); self.send_header("content-type", ctype); self.send_header("content-length", str(len(b))); self.send_header("access-control-allow-origin", "*"); self.end_headers(); self.wfile.write(b)
    def user(self):
        t = (self.headers.get("authorization") or "").replace("Bearer ", "")
        r = db.one("SELECT user_id FROM tokens WHERE token=?", (t,)) if t else None
        if not r: raise Err(401, "não autenticado")
        return r["user_id"]
    def body(self):
        n = int(self.headers.get("content-length") or 0); return json.loads(self.rfile.read(n) or b"{}") if n else {}
    def do_OPTIONS(self): self.send(204, b"")
    def do_GET(self): self.route("GET")
    def do_POST(self): self.route("POST")
    def do_PUT(self): self.route("PUT")
    def route(self, m):
        try:
            p, _, qs = self.path.partition("?"); q = dict(x.split("=", 1) for x in qs.split("&") if "=" in x)
            r = self.api(m, p.rstrip("/") or "/", q)
            if r is not None: self.send(200, r)
        except Err as e: self.send(e.code, {"error": e.msg, **e.kw})
        except ProviderNotConfigured as e: self.send(503, {"error": "provider_not_configured", "detail": str(e)})
        except Exception as e: self.send(500, {"error": "interno", "detail": str(e)[:200]})
    def own_ep(self, uid, eid):
        ep = db.one("SELECT * FROM episodes WHERE id=? AND user_id=?", (int(eid), uid))
        if not ep: raise Err(404, "episódio não encontrado")
        return ep
    def api(self, m, p, q):
        if p == "/api/health": return {"ok": True, "executor": os.environ.get("FUTRODY_EXECUTOR", "blender")}
        if p in ("/api/auth/register", "/api/auth/login") and m == "POST":
            b = self.body(); name, pw = b.get("name", "").strip(), b.get("password", "")
            if p.endswith("register"):
                if len(name) < 3 or len(pw) < 8: raise Err(400, "nome ≥3 e senha ≥8 caracteres")
                if db.one("SELECT id FROM users WHERE name=?", (name,)): raise Err(409, "usuário existe")
                salt = secrets.token_hex(16); uid = db.x("INSERT INTO users(name,pw_hash,salt,created) VALUES(?,?,?,?)", (name, hash_pw(pw, salt), salt, time.time()))
            else:
                u = db.one("SELECT * FROM users WHERE name=?", (name,))
                if not u or not hmac.compare_digest(u["pw_hash"], hash_pw(pw, u["salt"])): raise Err(401, "credenciais inválidas")
                uid = u["id"]
            t = secrets.token_urlsafe(32); db.x("INSERT INTO tokens VALUES(?,?,?)", (t, uid, time.time())); return {"token": t}
        if p.startswith("/media/"):
            f = (DATA / "media" / p[7:]).resolve()
            if not str(f).startswith(str((DATA / "media").resolve())) or not f.is_file(): raise Err(404, "arquivo não encontrado")
            return self.send(200, f.read_bytes(), "video/mp4" if f.suffix == ".mp4" else "application/octet-stream")
        mm = re.fullmatch(r"/models/(\w+)\.glb", p)
        if mm:
            f = ROOT / "models" / mm[1] / "v2" / f"{mm[1]}_preview.glb"
            if not f.is_file(): raise Err(404, "modelo")
            return self.send(200, f.read_bytes(), "model/gltf-binary")
        uid = self.user()
        if p == "/api/characters" and m == "GET": return chars()
        mm = re.fullmatch(r"/api/characters/(\w+)", p)
        if mm and m == "PUT":
            c = next((x for x in chars() if x["id"] == mm[1]), None)
            if not c: raise Err(404, "personagem")
            b = self.body()
            for k in ("height_m", "age", "personality", "dominant_hand"):
                if k in b: c[k] = b[k]
            if "height_m" in b and b["height_m"] is not None and not (0.3 <= float(b["height_m"]) <= 2.5): raise Err(400, "altura fora de 0,3–2,5 m")
            if "dominant_leg" in b:
                if b["dominant_leg"] not in LEGS: raise Err(400, "lateralidade inválida")
                if c["locked"] and b["dominant_leg"] != "left": raise Err(403, "Rody é obrigatoriamente canhoto (perna esquerda)")
                c["dominant_leg"] = b["dominant_leg"]
            db.x("UPDATE characters SET data=? WHERE id=?", (json.dumps(c, ensure_ascii=False), c["id"])); return c
        if p == "/api/voices": return Voice(db.setting("providers", {}).get("voice", {})).catalog()
        mm = re.fullmatch(r"/api/voices/([^/]+)/sample", p)
        if mm:
            vid = mm[1].replace("%3A", ":"); out = DATA / "media" / ("sample_" + hashlib.md5(vid.encode()).hexdigest() + ".mp3")
            if not out.exists(): Voice(db.setting("providers", {}).get("voice", {})).synth(vid, "Olá! Eu sou o Fut Rody. Vamos jogar bola juntos hoje?", str(out))
            return {"url": "/media/" + out.name}
        mm = re.fullmatch(r"/api/characters/(\w+)/voice", p)
        if mm and m == "PUT":
            vid = self.body().get("voice_id"); c = next(x for x in chars() if x["id"] == mm[1]); c["voice_id"] = vid
            db.x("UPDATE characters SET data=? WHERE id=?", (json.dumps(c, ensure_ascii=False), c["id"])); return c
        if p == "/api/settings/providers":
            if m == "PUT": db.set_setting("providers", self.body())
            s = json.loads(json.dumps(db.setting("providers", {})))
            for g in s.values():
                for k in list(g):
                    if "key" in k or "secret" in k: g[k] = "***configurada***"
            return s
        if p == "/api/scenarios/recommend": return recommend_scenarios(urllib_unquote(q.get("idea", "")), exclude=[x for x in q.get("exclude", "").split(",") if x])
        if p == "/api/episodes" and m == "POST":
            b = self.body(); cs = b.get("characters", []); known = {c["id"] for c in chars()}
            if not (1 <= len(cs) <= 7) or not set(cs) <= known: raise Err(400, "selecione de 1 a 7 personagens oficiais")
            d = int(b.get("minutes", 0)) * 60 + int(b.get("seconds", 0))
            if d < 5: raise Err(400, "duração mínima 5 s")
            if not b.get("idea", "").strip(): raise Err(400, "informe a ideia")
            sid = b.get("series_id") or (db.one("SELECT id FROM series ORDER BY id LIMIT 1") or {}).get("id") or db.x("INSERT INTO series(title,memory,created) VALUES('Fut Rody','[]',?)", (time.time(),))
            n = (db.one("SELECT COUNT(*) c FROM episodes WHERE series_id=?", (sid,))["c"]) + 1; season = int(b.get("season", 1))
            eid = db.x("INSERT INTO episodes(user_id,series_id,season,number,idea,duration_s,quality,characters,extras,scenario,status,created,updated) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (uid, sid, season, n, b["idea"], d, b.get("quality", "1080x1920@30"), json.dumps(cs), int(b.get("extras", 0)), json.dumps(b.get("scenario")), "draft", time.time(), time.time()))
            return self.ep_out(eid)
        if p == "/api/episodes" and m == "GET": return [self.ep_out(r["id"]) for r in db.q("SELECT id FROM episodes WHERE user_id=? ORDER BY id DESC", (uid,))]
        mm = re.fullmatch(r"/api/episodes/(\d+)(?:/(\w+))?", p)
        if mm:
            ep = self.own_ep(uid, mm[1]); act = mm[2]; b = self.body() if m in ("POST", "PUT") else {}
            if not act: return self.ep_out(ep["id"])
            if act == "plot":      # gerar/regenerar/melhorar
                plot = generate_plot(ep, b.get("feedback")); db.x("UPDATE episodes SET plot=?,status='plot_review',updated=? WHERE id=?", (json.dumps(plot, ensure_ascii=False), time.time(), ep["id"])); return self.ep_out(ep["id"])
            if act == "edit":
                db.x("UPDATE episodes SET plot=?,status='plot_review' WHERE id=?", (json.dumps(b["plot"], ensure_ascii=False), ep["id"])); return self.ep_out(ep["id"])
            if act == "approve":
                if not ep["plot"]: raise Err(409, "gere o enredo antes")
                db.x("UPDATE episodes SET status='approved' WHERE id=?", (ep["id"],)); return self.ep_out(ep["id"])
            if act == "produce":
                if ep["status"] not in ("approved", "failed", "cancelled", "blocked", "done"): raise Err(409, "aprove o enredo antes de produzir")
                missing = [c for c in json.loads(ep["characters"]) if not next(x for x in chars() if x["id"] == c)["voice_id"]]
                if missing and not b.get("allow_missing_voice"): raise Err(409, "defina a voz permanente de: " + ", ".join(missing), missing=missing)
                pend = [c for c in json.loads(ep["characters"]) if next(x for x in chars() if x["id"] == c)["dominant_leg"] == "pending_user_definition"]
                if pend: raise Err(409, "defina a lateralidade de: " + ", ".join(pend), pending=pend)
                db.x("UPDATE jobs SET cancel=0 WHERE episode_id=? AND status IN ('blocked','failed','cancelled')", (ep["id"],)); db.x("UPDATE jobs SET status='superseded' WHERE episode_id=? AND status IN ('blocked','failed','cancelled')", (ep["id"],))
                enqueue(ep["id"]); return self.ep_out(ep["id"])
            if act == "progress": return progress(ep["id"])
            if act == "cancel":
                db.x("UPDATE jobs SET cancel=1 WHERE episode_id=? AND status IN ('queued','running')", (ep["id"],)); return {"ok": True}
            if act == "corrections":   # correção por texto → LLM devolve plot ajustado; só cenas com hash alterado são re-renderizadas
                plot = generate_plot(ep, "CORREÇÃO DO USUÁRIO (altere apenas o necessário e mantenha as demais cenas idênticas): " + b["text"])
                db.x("UPDATE episodes SET plot=?,status='approved' WHERE id=?", (json.dumps(plot, ensure_ascii=False), ep["id"])); enqueue(ep["id"]); return self.ep_out(ep["id"])
        if p == "/api/series" : return {"series": db.q("SELECT * FROM series"), "episodes": db.q("SELECT id,series_id,season,number,idea,status FROM episodes WHERE user_id=?", (uid,))}
        raise Err(404, "rota inexistente")
    def ep_out(self, eid):
        e = db.one("SELECT * FROM episodes WHERE id=?", (eid,))
        for k in ("characters", "scenario", "plot"): e[k] = json.loads(e[k]) if e[k] else None
        e["video_url"] = "/media/" + Path(e["video"]).parent.name + "/episode.mp4" if e["video"] else None; e.pop("video"); return e

def urllib_unquote(s):
    from urllib.parse import unquote_plus; return unquote_plus(s)

def make_server(host="127.0.0.1", port=0, db_path=None, start_worker=True):
    global db
    db = DB(db_path or str(DATA / "studio.db")); seed_characters(); stop = threading.Event()
    srv = ThreadingHTTPServer((host, port), H); srv.stop = stop
    if start_worker: threading.Thread(target=worker_loop, args=(stop,), daemon=True).start()
    return srv

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--host", default="0.0.0.0"); ap.add_argument("--port", type=int, default=8080); a = ap.parse_args()
    s = make_server(a.host, a.port); print(f"Fut Rody Studio em http://{a.host}:{a.port}", flush=True); s.serve_forever()
