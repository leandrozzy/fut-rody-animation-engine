#!/usr/bin/env python3
"""Backend Fut Rody Studio (stdlib + SQLite). API REST JSON, autenticação por token, fila persistente com worker,
progresso por cena, cancelamento, retomada, cache por hash de cena, memória narrativa/temporadas.
Uso: FUTRODY_DATA=./data python3 backend/server.py --port 8080"""
import argparse, base64, collections, datetime, hashlib, hmac, json, os, re, secrets, shutil, subprocess, sys, threading, time, traceback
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
BEATS = ("carry", "pass", "shot", "talk", "celebrate", "run", "idle")
db = None
ENGINE_VERSION = "scene_render-1"; MOTION_VERSION = "motion-fk-procedural-1"
SIGN_KEY = None
TOKEN_TTL = 30 * 86400
LIMITS = {"req_per_min": int(os.environ.get("FUTRODY_RPM", "240")), "auth_per_min": 10, "llm_per_day": int(os.environ.get("FUTRODY_LLM_DAILY", "40")), "voice_chars_per_day": int(os.environ.get("FUTRODY_VOICE_CHARS_DAILY", "20000"))}
_hits = collections.defaultdict(collections.deque)
def rate_ok(key, limit, window=60):
    now = time.time(); q = _hits[key]
    while q and q[0] < now - window: q.popleft()
    if len(q) >= limit: return False
    q.append(now); return True
def sign(path, ttl=600):
    exp = int(time.time()) + ttl; sig = hmac.new(SIGN_KEY, f"{path}|{exp}".encode(), hashlib.sha256).hexdigest()[:32]; return f"{path}?exp={exp}&sig={sig}"
def check_sig(path, q):
    try: exp = int(q["exp"]); sig = q["sig"]
    except Exception: return False
    return exp > time.time() and hmac.compare_digest(sig, hmac.new(SIGN_KEY, f"{path}|{exp}".encode(), hashlib.sha256).hexdigest()[:32])
def spend(uid, kind, n, cap):
    day = datetime.date.today().isoformat(); r = db.one("SELECT n FROM usage WHERE user_id=? AND day=? AND kind=?", (uid, day, kind)); used = r["n"] if r else 0
    if used + n > cap: raise Err(429, f"limite diário de {kind} atingido ({int(used)}/{cap}); protege o consumo de APIs pagas")
    db.x("INSERT INTO usage VALUES(?,?,?,?) ON CONFLICT(user_id,day,kind) DO UPDATE SET n=n+?", (uid, day, kind, n, n))
_mh = {}
def model_version(cid):
    if cid not in _mh:
        f = ROOT / "models" / cid / "v2" / f"{cid}_rigged.blend"; _mh[cid] = hashlib.sha256(f.read_bytes()).hexdigest()[:12] if f.exists() else "sem-modelo"
    return _mh[cid]

def hash_pw(pw, salt): return hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), 200_000).hex()

def seed_characters(uid):
    src = json.loads((ROOT / "characters" / "characters.json").read_text(encoding="utf-8"))
    for cid in src["canonical_cast"]:
        if db.one("SELECT id FROM characters WHERE id=? AND user_id=?", (cid, uid)): continue
        c = src["characters"][cid]; lt = c.get("locked_traits", {})
        data = {"id": cid, "name": c["display_name"], "role": c.get("role"), "kind": c.get("kind"), "height_m": None, "age": None, "personality": None,
                "dominant_leg": lt.get("dominant_leg", "pending_user_definition"), "dominant_hand": lt.get("handedness", "pending_user_definition"), "voice_id": None,
                "locked": cid == "rody", "model_status": "nao_aprovado"}
        db.x("INSERT INTO characters(user_id,id,data) VALUES(?,?,?)", (uid, cid, json.dumps(data, ensure_ascii=False)))

def chars(uid): return [json.loads(r["data"]) for r in db.q("SELECT data FROM characters WHERE user_id=?", (uid,))]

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
PLOT_SYS = ("Você é roteirista de série infantil de animação 3D (Fut Rody), em português do Brasil. Responda SOMENTE JSON válido: "
  "{title, logline, acts{intro,development,conflict,resolution}, extras[{id,name,description,appearance,voice_hint}], "
  "scenes[{idx,location,summary,duration_s,camera,emotions,characters,beats[{t,type,actor,to_actor,text,emotion}]}], continuity_notes}. "
  "beats.type ∈ carry|pass|shot|talk|celebrate|run|idle; t em segundos dentro da cena (0..duration_s). 'talk' exige text em pt-BR e emotion. "
  "pass exige to_actor; só use personagens fornecidos (ids) ou extras declarados. Rody é canhoto (chuta de esquerda). A soma das durações = duração pedida. "
  "Obedeça à memória narrativa e aos ajustes do usuário.")
def validate_plot(plot, ep, allowed):
    errs = []; sc = plot.get("scenes")
    if not isinstance(sc, list) or not sc: return ["sem cenas"]
    extras = {x.get("id") for x in plot.get("extras", []) if isinstance(x, dict)}; okc = set(allowed) | extras
    if len(extras) != ep["extras"]: errs.append(f"esperados {ep['extras']} extras, recebidos {len(extras)}")
    tot = 0
    for i, s in enumerate(sc):
        d = s.get("duration_s"); 
        if not isinstance(d, (int, float)) or d <= 0: errs.append(f"cena {i}: duration_s inválido"); continue
        tot += d
        for b in s.get("beats", []):
            if b.get("type") not in BEATS: errs.append(f"cena {i}: beat desconhecido {b.get('type')}")
            if b.get("actor") not in okc: errs.append(f"cena {i}: ator inexistente {b.get('actor')}")
            if b.get("type") == "pass" and b.get("to_actor") not in okc: errs.append(f"cena {i}: pass sem destinatário válido")
            if b.get("type") == "talk" and not str(b.get("text", "")).strip(): errs.append(f"cena {i}: fala vazia")
            if not (isinstance(b.get("t"), (int, float)) and 0 <= b["t"] <= d): errs.append(f"cena {i}: t fora da cena")
    if abs(tot - ep["duration_s"]) > max(1, ep["duration_s"] * 0.05): errs.append(f"duração total {tot}s ≠ pedida {ep['duration_s']}s")
    return errs

def generate_plot(uid, ep, feedback=None):
    cfg = db.setting("providers", {}).get("llm", {}); spend(uid, "llm_calls", 1, LIMITS["llm_per_day"])
    allowed = json.loads(ep["characters"]); cast = [c for c in chars(uid) if c["id"] in allowed]
    mem = (db.one("SELECT memory FROM series WHERE id=?", (ep["series_id"],)) or {}).get("memory") or "[]"
    prompt = json.dumps({"ideia": ep["idea"], "duracao_s": ep["duration_s"], "personagens": cast, "extras": ep["extras"], "cenario": json.loads(ep["scenario"] or "null"),
                         "memoria_narrativa": json.loads(mem)[-10:], "ajustes_do_usuario": feedback, "plot_anterior": json.loads(ep["plot"]) if ep["plot"] else None}, ensure_ascii=False)
    for attempt in range(2):
        txt = LLM(cfg).complete(PLOT_SYS, prompt); m = re.search(r"\{.*\}", txt, re.S)
        if not m: errs = ["resposta sem JSON"]; plot = None
        else:
            try: plot = json.loads(m.group(0)); errs = validate_plot(plot, ep, allowed)
            except json.JSONDecodeError as e: errs = [f"JSON inválido: {e}"]; plot = None
        if not errs: return plot
        prompt = prompt[:-1] + ', "erros_da_tentativa_anterior_corrija": ' + json.dumps(errs, ensure_ascii=False) + "}"
    raise Err(422, "roteiro da IA inválido após 2 tentativas", errors=errs)

# ---------------- produção ----------------
def char_ctx(uid, ep):
    snap = json.loads(ep["config"]) if ep.get("config") else None
    cast = {c["id"]: c for c in chars(uid) if c["id"] in json.loads(ep["characters"])}
    if snap: cast = {k: snap.get(k, v) for k, v in cast.items()}   # snapshot congelado na 1ª produção: nada muda sozinho
    return cast
def scene_hash(uid, ep, spec):
    cc = {cid: {**{k: c.get(k) for k in ("height_m", "dominant_leg", "voice_id", "personality", "age")}, "model": model_version(cid)} for cid, c in char_ctx(uid, ep).items()}
    return hashlib.sha256(json.dumps({"spec": spec, "chars": cc, "scenario": ep["scenario"], "quality": ep["quality"], "engine": ENGINE_VERSION, "motion": MOTION_VERSION,
                                      "extras": json.loads(ep["plot"]).get("extras", [])}, sort_keys=True, ensure_ascii=False).encode()).hexdigest()

def create_scenes(uid, ep_id):
    ep = db.one("SELECT * FROM episodes WHERE id=?", (ep_id,)); plot = json.loads(ep["plot"])
    old = {r["idx"]: r for r in db.q("SELECT * FROM scenes WHERE episode_id=?", (ep_id,))}
    for i, spec in enumerate(plot["scenes"]):
        h = scene_hash(uid, ep, spec)
        if i in old:
            if old[i]["hash"] == h: continue
            db.x("UPDATE scenes SET spec=?,hash=?,status='queued',progress=0,artifact=NULL,error=NULL WHERE id=?", (json.dumps(spec, ensure_ascii=False), h, old[i]["id"]))
        else: db.x("INSERT INTO scenes(episode_id,idx,spec,hash,status,progress) VALUES(?,?,?,?,'queued',0)", (ep_id, i, json.dumps(spec, ensure_ascii=False), h))
    db.x("DELETE FROM scenes WHERE episode_id=? AND idx>=?", (ep_id, len(plot["scenes"])))

def enqueue(uid, ep_id):
    ep = db.one("SELECT * FROM episodes WHERE id=?", (ep_id,))
    if not ep["config"]:   # congela voz/lateralidade/altura usadas: nada muda sozinho entre re-renders
        db.x("UPDATE episodes SET config=? WHERE id=?", (json.dumps(char_ctx(uid, ep), ensure_ascii=False), ep_id))
    create_scenes(uid, ep_id)
    if db.one("SELECT id FROM jobs WHERE episode_id=? AND status IN ('queued','running')", (ep_id,)): return
    db.x("INSERT INTO jobs(episode_id,status,created,updated) VALUES(?,?,?,?)", (ep_id, "queued", time.time(), time.time()))
    db.x("UPDATE episodes SET status='queued',updated=? WHERE id=?", (time.time(), ep_id))

class Cancelled(Exception): pass

def run_proc(cmd, cancel, env=None):
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env); tail = collections.deque(maxlen=30)
    import queue; qq = queue.Queue()
    threading.Thread(target=lambda: [qq.put(l) for l in p.stdout] or qq.put(None), daemon=True).start()
    while True:
        if cancel(): p.terminate(); p.wait(); raise Cancelled()
        try: l = qq.get(timeout=0.3)
        except queue.Empty: continue
        if l is None: break
        tail.append(l)
    if p.wait() != 0: raise RuntimeError("falha: " + "".join(tail)[-600:])

class Executors:
    """'blender' = motor real (engine/scene_render.py). 'test' = clipes cinza SÓ para testar a fila; nunca é aceito como produção de episódio."""
    @staticmethod
    def blender(ctx, out, progress, cancel):
        job = Path(str(out) + ".job.json"); job.write_text(json.dumps(ctx, ensure_ascii=False)); pf = Path(str(out) + ".progress")
        cmd = [sys.executable, str(ROOT / "engine" / "scene_render.py"), "--job", str(job), "--out", str(out), "--progress", str(pf)]
        stop = threading.Event()
        def poll():
            while not stop.wait(1):
                try: progress(float(pf.read_text()))
                except Exception: pass
        threading.Thread(target=poll, daemon=True).start()
        try: run_proc(cmd, cancel, env={**os.environ, "FUTRODY_PYTHON": os.environ.get("FUTRODY_PYTHON", sys.executable)})
        except RuntimeError as e:
            if "PROVIDER_NOT_CONFIGURED" in str(e): raise ProviderNotConfigured(str(e).split("PROVIDER_NOT_CONFIGURED:")[-1].strip()[:300])
            raise
        finally: stop.set()
    @staticmethod
    def test(ctx, out, progress, cancel):
        if os.environ.get("FUTRODY_ALLOW_TEST_EXECUTOR") != "1": raise ProviderNotConfigured("executor de teste desabilitado")
        d = ctx["spec"].get("duration_s", 1); t0 = time.time(); delay = float(os.environ.get("FUTRODY_TEST_DELAY", "0.05"))
        while time.time() - t0 < delay:
            if cancel(): raise Cancelled()
            progress(min(0.95, (time.time() - t0) / delay)); time.sleep(0.05)
        run_proc(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"color=c=gray:s=270x480:d={d}:r=10", "-pix_fmt", "yuv420p", str(out)], cancel)

def worker_loop(stop):
    db.x("UPDATE jobs SET status='queued' WHERE status='running'"); db.x("UPDATE scenes SET status='queued' WHERE status='rendering'")   # recuperação
    while not stop.is_set():
        job = db.one("SELECT * FROM jobs WHERE status='queued' ORDER BY id LIMIT 1")
        if not job: stop.wait(0.3); continue
        try: run_job(job)
        except Exception as e:
            db.x("UPDATE jobs SET status='failed',log=log||?,updated=? WHERE id=?", (traceback.format_exc()[-800:], time.time(), job["id"]))
            db.x("UPDATE episodes SET status='failed',updated=? WHERE id=?", (time.time(), job["episode_id"]))

def run_job(job):
    ep = db.one("SELECT * FROM episodes WHERE id=?", (job["episode_id"],)); jid = job["id"]; uid = ep["user_id"]
    db.x("UPDATE jobs SET status='running',updated=? WHERE id=?", (time.time(), jid)); db.x("UPDATE episodes SET status='producing' WHERE id=?", (ep["id"],))
    ex = getattr(Executors, os.environ.get("FUTRODY_EXECUTOR", "blender")); edir = DATA / "media" / f"ep{ep['id']}"; edir.mkdir(parents=True, exist_ok=True)
    cancel = lambda: bool(db.one("SELECT cancel FROM jobs WHERE id=?", (jid,))["cancel"])
    cfg = json.loads(ep["config"]); plot = json.loads(ep["plot"])
    for sc in db.q("SELECT * FROM scenes WHERE episode_id=? ORDER BY idx", (ep["id"],)):
        if cancel(): return finish_cancel(jid, ep["id"])
        if sc["status"] == "done" and sc["artifact"] and Path(sc["artifact"]).exists(): continue
        hit = db.one("SELECT artifact FROM cache WHERE hash=?", (sc["hash"],))
        if hit and Path(hit["artifact"]).exists():
            db.x("UPDATE scenes SET status='done',progress=1,artifact=?,error='cache' WHERE id=?", (hit["artifact"], sc["id"])); continue
        out = DATA / "media" / f"scene_{sc['hash'][:16]}.mp4"; db.x("UPDATE scenes SET status='rendering',progress=0.01 WHERE id=?", (sc["id"],))
        off = sum(x.get("duration_s", 0) for x in plot["scenes"][:sc["idx"]])
        ctx = {"t_offset": off, "episode_duration": ep["duration_s"], "spec": json.loads(sc["spec"]), "idx": sc["idx"], "characters": cfg, "extras": plot.get("extras", []), "scenario": json.loads(ep["scenario"] or "null"), "quality": ep["quality"],
               "voice_providers": db.setting("providers", {}).get("voice", {}), "models_version": {c: model_version(c) for c in cfg}}
        try: ex(ctx, out, lambda f, i=sc["id"]: db.x("UPDATE scenes SET progress=? WHERE id=?", (max(0.01, min(f, 0.99)), i)), cancel)
        except Cancelled:
            db.x("UPDATE scenes SET status='queued',progress=0 WHERE id=?", (sc["id"],)); return finish_cancel(jid, ep["id"])
        except ProviderNotConfigured as e:
            db.x("UPDATE scenes SET status='blocked',error=? WHERE id=?", (str(e), sc["id"])); db.x("UPDATE jobs SET status='blocked',log=? WHERE id=?", (str(e), jid))
            db.x("UPDATE episodes SET status='blocked' WHERE id=?", (ep["id"],)); return
        except Exception as e:
            db.x("UPDATE scenes SET status='failed',error=? WHERE id=?", (str(e)[:600], sc["id"])); db.x("UPDATE jobs SET status='failed',log=? WHERE id=?", (str(e)[:600], jid))
            db.x("UPDATE episodes SET status='failed' WHERE id=?", (ep["id"],)); return
        db.x("INSERT OR REPLACE INTO cache(hash,artifact,created) VALUES(?,?,?)", (sc["hash"], str(out), time.time()))
        db.x("UPDATE scenes SET status='done',progress=1,artifact=? WHERE id=?", (str(out), sc["id"]))
    arts = [r["artifact"] for r in db.q("SELECT artifact FROM scenes WHERE episode_id=? ORDER BY idx", (ep["id"],))]
    lst = edir / "list.txt"; lst.write_text("".join(f"file '{a}'\n" for a in arts)); final = edir / "episode.mp4"
    run_proc(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(final)], cancel)
    db.x("UPDATE episodes SET status='done',video=?,updated=? WHERE id=?", (str(final), time.time(), ep["id"])); db.x("UPDATE jobs SET status='done',updated=? WHERE id=?", (time.time(), jid))
    remember(ep["id"])

def finish_cancel(jid, eid):
    db.x("UPDATE jobs SET status='cancelled' WHERE id=?", (jid,)); db.x("UPDATE episodes SET status='cancelled' WHERE id=?", (eid,))

def remember(ep_id):
    ep = db.one("SELECT * FROM episodes WHERE id=?", (ep_id,)); plot = json.loads(ep["plot"])
    s = db.one("SELECT * FROM series WHERE id=?", (ep["series_id"],)); mem = [m for m in json.loads(s["memory"] or "[]") if not (m["season"] == ep["season"] and m["episode"] == ep["number"])]
    mem.append({"season": ep["season"], "episode": ep["number"], "title": plot.get("title"), "logline": plot.get("logline"), "continuity": plot.get("continuity_notes"), "extras": plot.get("extras")})
    db.x("UPDATE series SET memory=? WHERE id=?", (json.dumps(mem, ensure_ascii=False), s["id"]))

def gc_media(max_age_days=30):
    """Gestão de arquivos: remove clipes de cena sem referência (cache expirado)."""
    keep = {r["artifact"] for r in db.q("SELECT artifact FROM scenes WHERE artifact IS NOT NULL")}; n = 0
    for f in (DATA / "media").glob("scene_*.mp4*"):
        if str(f) not in keep and not str(f).endswith((".job.json", ".progress")) and time.time() - f.stat().st_mtime > max_age_days * 86400: f.unlink(); n += 1
    for r in db.q("SELECT hash,artifact FROM cache"):
        if not Path(r["artifact"]).exists(): db.x("DELETE FROM cache WHERE hash=?", (r["hash"],))
    return n

def progress(ep_id):
    sc = db.q("SELECT idx,status,progress,error FROM scenes WHERE episode_id=? ORDER BY idx", (ep_id,)); n = max(len(sc), 1)
    job = db.one("SELECT status,log FROM jobs WHERE episode_id=? ORDER BY id DESC LIMIT 1", (ep_id,))
    return {"percent": round(100 * sum(s["progress"] for s in sc) / n, 1), "scenes": sc, "job": job}

# ---------------- API ----------------
MOTIONS = [{"id": m, "source": "procedural FK (motor atual)", "licenca": "original do projeto", "qualidade": "NÃO profissional — substituição por mocap retargetado pendente (ver docs/CUSTOS_E_BLOQUEIOS.md)"} for m in ("idle", "run", "carry", "pass", "shot", "celebrate", "talk")]
class H(BaseHTTPRequestHandler):
    server_version = "FutRodyStudio/0.2"
    def log_message(self, *a): pass
    def send(self, code, obj, ctype="application/json"):
        b = obj if isinstance(obj, bytes) else json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code); self.send_header("content-type", ctype); self.send_header("content-length", str(len(b))); self.send_header("x-content-type-options", "nosniff"); self.end_headers(); self.wfile.write(b)
    def user(self):
        t = (self.headers.get("authorization") or "").replace("Bearer ", "")
        r = db.one("SELECT t.user_id,u.role FROM tokens t JOIN users u ON u.id=t.user_id WHERE t.token=? AND t.revoked=0 AND t.expires>?", (hashlib.sha256(t.encode()).hexdigest(), time.time())) if t else None
        if not r: raise Err(401, "não autenticado ou sessão expirada")
        self.role = r["role"]; self.tok = t; return r["user_id"]
    def body(self):
        n = int(self.headers.get("content-length") or 0)
        if n > 1_000_000: raise Err(413, "corpo grande demais")
        return json.loads(self.rfile.read(n) or b"{}") if n else {}
    def do_GET(self): self.route("GET")
    def do_POST(self): self.route("POST")
    def do_PUT(self): self.route("PUT")
    def route(self, m):
        try:
            ip = self.client_address[0]
            if not rate_ok("ip:" + ip, LIMITS["req_per_min"]): raise Err(429, "muitas requisições")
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
    def admin(self):
        if self.role != "admin": raise Err(403, "apenas administrador")
    def file(self, f, ctype):
        if not f.is_file(): raise Err(404, "arquivo não encontrado")
        rng = self.headers.get("range"); data = f.read_bytes()
        if rng and rng.startswith("bytes="):
            a, _, b = rng[6:].partition("-"); a = int(a or 0); b = int(b) if b else len(data) - 1
            self.send_response(206); self.send_header("content-range", f"bytes {a}-{b}/{len(data)}"); chunk = data[a:b + 1]
        else: self.send_response(200); chunk = data
        self.send_header("content-type", ctype); self.send_header("accept-ranges", "bytes"); self.send_header("content-length", str(len(chunk))); self.end_headers(); self.wfile.write(chunk)
    def api(self, m, p, q):
        if p == "/api/health": return {"ok": True, "executor": os.environ.get("FUTRODY_EXECUTOR", "blender"), "engine": ENGINE_VERSION}
        if p in ("/api/auth/register", "/api/auth/login") and m == "POST":
            if not rate_ok("auth:" + self.client_address[0], LIMITS["auth_per_min"]): raise Err(429, "muitas tentativas de login")
            b = self.body(); name, pw = b.get("name", "").strip(), b.get("password", "")
            if p.endswith("register"):
                if os.environ.get("FUTRODY_OPEN_REGISTRATION", "1") != "1" and db.one("SELECT id FROM users LIMIT 1"): raise Err(403, "cadastro fechado pelo administrador")
                if len(name) < 3 or len(pw) < 8: raise Err(400, "nome ≥3 e senha ≥8 caracteres")
                if db.one("SELECT id FROM users WHERE name=?", (name,)): raise Err(409, "usuário existe")
                salt = secrets.token_hex(16); role = "user" if db.one("SELECT id FROM users LIMIT 1") else "admin"     # primeiro usuário = administrador
                uid = db.x("INSERT INTO users(name,pw_hash,salt,role,created) VALUES(?,?,?,?,?)", (name, hash_pw(pw, salt), salt, role, time.time())); seed_characters(uid)
            else:
                u = db.one("SELECT * FROM users WHERE name=?", (name,))
                if not u or not hmac.compare_digest(u["pw_hash"], hash_pw(pw, u["salt"])): raise Err(401, "credenciais inválidas")
                uid = u["id"]
            t = secrets.token_urlsafe(32); db.x("INSERT INTO tokens(token,user_id,created,expires) VALUES(?,?,?,?)", (hashlib.sha256(t.encode()).hexdigest(), uid, time.time(), time.time() + TOKEN_TTL)); return {"token": t, "expires_in": TOKEN_TTL}
        if p.startswith("/media/") or p.startswith("/models/"):      # acesso só por URL assinada e curta
            if not check_sig(p, q): raise Err(403, "link expirado ou inválido")
            if p.startswith("/media/"):
                f = (DATA / "media" / p[7:]).resolve()
                if not str(f).startswith(str((DATA / "media").resolve())): raise Err(404, "arquivo")
                return self.file(f, "video/mp4" if f.suffix == ".mp4" else "audio/mpeg")
            mm = re.fullmatch(r"/models/(\w+)\.glb", p)
            if not mm: raise Err(404, "modelo")
            return self.file(ROOT / "models" / mm[1] / "v2" / f"{mm[1]}_preview.glb", "model/gltf-binary")
        uid = self.user()
        if p == "/api/me": return {"id": uid, "role": self.role}
        if p == "/api/auth/logout" and m == "POST": db.x("UPDATE tokens SET revoked=1 WHERE token=?", (hashlib.sha256(self.tok.encode()).hexdigest(),)); return {"ok": True}
        if p == "/api/auth/revoke_all" and m == "POST": db.x("UPDATE tokens SET revoked=1 WHERE user_id=?", (uid,)); return {"ok": True}
        if p == "/api/characters" and m == "GET": return chars(uid)
        mm = re.fullmatch(r"/api/characters/(\w+)", p)
        if mm and m == "PUT":
            c = next((x for x in chars(uid) if x["id"] == mm[1]), None)
            if not c: raise Err(404, "personagem")
            b = self.body()
            for k in ("age", "personality", "dominant_hand"):
                if k in b: c[k] = b[k]
            if "height_m" in b:
                if b["height_m"] is not None and not (0.3 <= float(b["height_m"]) <= 2.5): raise Err(400, "altura fora de 0,3–2,5 m")
                c["height_m"] = b["height_m"]
            if "dominant_leg" in b:
                if b["dominant_leg"] not in LEGS: raise Err(400, "lateralidade inválida")
                if c["locked"] and b["dominant_leg"] != "left": raise Err(403, "Rody é obrigatoriamente canhoto (perna esquerda)")
                c["dominant_leg"] = b["dominant_leg"]
            db.x("UPDATE characters SET data=? WHERE id=? AND user_id=?", (json.dumps(c, ensure_ascii=False), c["id"], uid)); return c
        mm = re.fullmatch(r"/api/characters/(\w+)/model", p)
        if mm: return {"url": sign(f"/models/{mm[1]}.glb")}
        if p == "/api/voices": return Voice(db.setting("providers", {}).get("voice", {})).catalog()
        mm = re.fullmatch(r"/api/voices/([^/]+)/sample", p)
        if mm:
            from urllib.parse import unquote; vid = unquote(mm[1]); out = DATA / "media" / ("sample_" + hashlib.md5(vid.encode()).hexdigest() + ".mp3")
            if not out.exists():
                text = "Olá! Eu sou o Fut Rody. Vamos jogar bola juntos hoje?"; spend(uid, "voice_chars", len(text), LIMITS["voice_chars_per_day"])
                Voice(db.setting("providers", {}).get("voice", {})).synth(vid, text, str(out))
            return {"url": sign("/media/" + out.name)}
        mm = re.fullmatch(r"/api/characters/(\w+)/voice", p)
        if mm and m == "PUT":
            vid = self.body().get("voice_id"); c = next((x for x in chars(uid) if x["id"] == mm[1]), None)
            if not c or not vid: raise Err(400, "personagem/voz inválidos")
            c["voice_id"] = vid; db.x("UPDATE characters SET data=? WHERE id=? AND user_id=?", (json.dumps(c, ensure_ascii=False), c["id"], uid)); return c
        if p == "/api/settings/providers":
            if m == "PUT": self.admin(); db.set_setting("providers", self.body())
            if self.role != "admin":   # usuário comum só vê o que está configurado
                s = db.setting("providers", {}); return {"llm_configurado": bool(s.get("llm", {}).get("api_key")), "voz_neural_configurada": bool(s.get("voice", {}).get("elevenlabs_key"))}
            s = json.loads(json.dumps(db.setting("providers", {})))
            for g in s.values():
                for k in list(g):
                    if "key" in k or "secret" in k: g[k] = "***configurada***"
            return s
        if p == "/api/admin/limits":
            self.admin()
            if m == "PUT": LIMITS.update({k: int(v) for k, v in self.body().items() if k in LIMITS})
            return LIMITS
        if p == "/api/admin/gc" and m == "POST": self.admin(); return {"removidos": gc_media()}
        if p == "/api/usage":   # custos/consumo do usuário
            return {"hoje": db.q("SELECT kind,n FROM usage WHERE user_id=? AND day=?", (uid, datetime.date.today().isoformat())), "limites": LIMITS,
                    "estimativa": "contagem de chamadas/caracteres; custo em moeda depende do provedor configurado (ver docs/CUSTOS_E_BLOQUEIOS.md)"}
        if p == "/api/motions": return MOTIONS
        if p == "/api/scenarios": return SCENARIOS
        if p == "/api/scenarios/recommend": return recommend_scenarios(urllib_unquote(q.get("idea", "")), exclude=[x for x in q.get("exclude", "").split(",") if x])
        if p == "/api/scenarios/recommend_ai" and m == "POST":
            b = self.body(); spend(uid, "llm_calls", 1, LIMITS["llm_per_day"])
            txt = LLM(db.setting("providers", {}).get("llm", {})).complete("Escolha cenários do catálogo para a história. Responda SOMENTE JSON: [{\"id\":...,\"motivo\":...}]", json.dumps({"ideia": b.get("idea"), "catalogo": SCENARIOS, "excluir": b.get("exclude", [])}, ensure_ascii=False), 800)
            ids = {s["id"]: s for s in SCENARIOS}; out = []
            for x in json.loads(re.search(r"\[.*\]", txt, re.S).group(0)):
                if x.get("id") in ids: out.append(dict(ids[x["id"]], motivo=x.get("motivo")))
            return out
        if p == "/api/episodes" and m == "POST":
            b = self.body(); cs = b.get("characters", []); known = {c["id"] for c in chars(uid)}
            if not (1 <= len(cs) <= 7) or not set(cs) <= known: raise Err(400, "selecione de 1 a 7 personagens oficiais")
            d = int(b.get("minutes", 0)) * 60 + int(b.get("seconds", 0))
            if d < 5: raise Err(400, "duração mínima 5 s")
            if not b.get("idea", "").strip(): raise Err(400, "informe a ideia")
            ser = db.one("SELECT id FROM series WHERE user_id=? ORDER BY id LIMIT 1", (uid,)); sid = ser["id"] if ser else db.x("INSERT INTO series(user_id,title,memory,created) VALUES(?,?,?,?)", (uid, "Fut Rody", "[]", time.time()))
            season = int(b.get("season", 1)); n = db.one("SELECT COUNT(*) c FROM episodes WHERE series_id=? AND season=?", (sid, season))["c"] + 1
            eid = db.x("INSERT INTO episodes(user_id,series_id,season,number,idea,duration_s,quality,characters,extras,scenario,status,created,updated) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (uid, sid, season, n, b["idea"], d, b.get("quality", "1080x1920@30"), json.dumps(cs), int(b.get("extras", 0)), json.dumps(b.get("scenario")), "draft", time.time(), time.time()))
            return self.ep_out(eid)
        if p == "/api/episodes" and m == "GET": return [self.ep_out(r["id"]) for r in db.q("SELECT id FROM episodes WHERE user_id=? ORDER BY id DESC", (uid,))]
        mm = re.fullmatch(r"/api/episodes/(\d+)(?:/(\w+))?", p)
        if mm:
            ep = self.own_ep(uid, mm[1]); act = mm[2]; b = self.body() if m in ("POST", "PUT") else {}
            if not act: return self.ep_out(ep["id"])
            if act == "plot":
                plot = generate_plot(uid, ep, b.get("feedback")); db.x("UPDATE episodes SET plot=?,status='plot_review',updated=? WHERE id=?", (json.dumps(plot, ensure_ascii=False), time.time(), ep["id"])); return self.ep_out(ep["id"])
            if act == "edit":
                errs = validate_plot(b["plot"], ep, json.loads(ep["characters"]))
                if errs: raise Err(422, "enredo editado inválido", errors=errs)
                db.x("UPDATE episodes SET plot=?,status='plot_review' WHERE id=?", (json.dumps(b["plot"], ensure_ascii=False), ep["id"])); return self.ep_out(ep["id"])
            if act == "approve":
                if not ep["plot"]: raise Err(409, "gere o enredo antes")
                db.x("UPDATE episodes SET status='approved' WHERE id=?", (ep["id"],)); return self.ep_out(ep["id"])
            if act == "storyboard":
                if not ep["plot"]: raise Err(409, "gere o enredo antes")
                return [{"idx": s.get("idx", i), "location": s.get("location"), "summary": s.get("summary"), "duration_s": s.get("duration_s"), "camera": s.get("camera"), "emotions": s.get("emotions"), "beats": s.get("beats", [])} for i, s in enumerate(json.loads(ep["plot"])["scenes"])]
            if act == "produce":
                if ep["status"] not in ("approved", "failed", "cancelled", "blocked", "done"): raise Err(409, "aprove o enredo antes de produzir")
                cs = {c["id"]: c for c in chars(uid)}; sel = json.loads(ep["characters"])
                missing = [c for c in sel if not cs[c]["voice_id"]]
                if missing: raise Err(409, "defina a voz permanente de: " + ", ".join(missing), missing=missing)
                pend = [c for c in sel if cs[c]["dominant_leg"] == "pending_user_definition"]
                if pend: raise Err(409, "defina a lateralidade de: " + ", ".join(pend), pending=pend)
                nh = [c for c in sel if not cs[c]["height_m"]]
                if nh: raise Err(409, "defina a altura de: " + ", ".join(nh), missing_height=nh)
                db.x("UPDATE jobs SET status='superseded' WHERE episode_id=? AND status IN ('blocked','failed','cancelled')", (ep["id"],)); enqueue(uid, ep["id"]); return self.ep_out(ep["id"])
            if act == "progress": return progress(ep["id"])
            if act == "cancel": db.x("UPDATE jobs SET cancel=1 WHERE episode_id=? AND status IN ('queued','running')", (ep["id"],)); return {"ok": True}
            if act == "corrections":
                plot = generate_plot(uid, ep, "CORREÇÃO DO USUÁRIO (altere apenas o necessário e mantenha as demais cenas idênticas): " + b["text"])
                db.x("UPDATE episodes SET plot=?,status='approved' WHERE id=?", (json.dumps(plot, ensure_ascii=False), ep["id"])); enqueue(uid, ep["id"]); return self.ep_out(ep["id"])
        if p == "/api/series":
            sr = db.q("SELECT id,title,memory FROM series WHERE user_id=?", (uid,)); eps = db.q("SELECT id,series_id,season,number,idea,status FROM episodes WHERE user_id=? ORDER BY season,number", (uid,))
            return [{**s, "memory": json.loads(s["memory"]), "seasons": sorted({e["season"] for e in eps if e["series_id"] == s["id"]}), "episodes": [e for e in eps if e["series_id"] == s["id"]]} for s in sr]
        raise Err(404, "rota inexistente")
    def ep_out(self, eid):
        e = db.one("SELECT * FROM episodes WHERE id=?", (eid,))
        for k in ("characters", "scenario", "plot", "config"): e[k] = json.loads(e[k]) if e[k] else None
        e["video_url"] = sign(f"/media/ep{e['id']}/episode.mp4", 3600) if e["video"] else None; e.pop("video"); return e

def urllib_unquote(s):
    from urllib.parse import unquote_plus; return unquote_plus(s)

def make_server(host="127.0.0.1", port=0, db_path=None, start_worker=True):
    global db, SIGN_KEY
    db = DB(db_path or str(DATA / "studio.db"))
    kf = DATA / "sign.key"
    if not kf.exists(): kf.write_bytes(secrets.token_bytes(32)); kf.chmod(0o600)
    SIGN_KEY = kf.read_bytes(); stop = threading.Event()
    srv = ThreadingHTTPServer((host, port), H); srv.stop = stop
    if start_worker: threading.Thread(target=worker_loop, args=(stop,), daemon=True).start()
    return srv

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--host", default="0.0.0.0"); ap.add_argument("--port", type=int, default=8080); a = ap.parse_args()
    s = make_server(a.host, a.port); print(f"Fut Rody Studio em http://{a.host}:{a.port} (use proxy HTTPS na frente)", flush=True); s.serve_forever()
