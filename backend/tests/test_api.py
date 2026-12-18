"""Testes de integração do backend (servidor real + SQLite + worker + FFmpeg).
ATENÇÃO: LLM = servidor local DUBLÊ; executor 'test' = clipes cinza. Provam API/fila/segurança/cache, NÃO roteiro por IA nem render Blender.
A produção real é testada em tests/test_production_real.py (separado)."""
import json, os, subprocess, sys, tempfile, threading, time, unittest, urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
os.environ["no_proxy"] = "127.0.0.1"; os.environ["NO_PROXY"] = "127.0.0.1"
tmp = tempfile.mkdtemp(); os.environ.update(FUTRODY_DATA=tmp, FUTRODY_EXECUTOR="test", FUTRODY_ALLOW_TEST_EXECUTOR="1")
sys.path.insert(0, str(Path(__file__).resolve().parents[1])); import server

def mkplot(summary=("a", "b")):
    return {"title": "T", "logline": "L", "extras": [{"id": "ex1", "name": "Torcedor", "description": "d", "appearance": "a", "voice_hint": "v"}], "continuity_notes": "n",
            "scenes": [{"idx": i, "location": "campo", "summary": s, "duration_s": d, "camera": "medio", "emotions": ["alegre"], "characters": ["rody", "bolinha"],
                        "beats": [{"t": 0.5, "type": "talk", "actor": "rody", "text": "Bora!", "emotion": "alegre"}, {"t": 1.5, "type": "pass", "actor": "rody", "to_actor": "bolinha"}]} for i, (s, d) in enumerate(zip(summary, (3, 4)))]}
class Stub(BaseHTTPRequestHandler):
    calls = []; plot = mkplot()
    def log_message(self, *a): pass
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"]))); Stub.calls.append(body)
        out = json.dumps({"choices": [{"message": {"content": json.dumps(Stub.plot)}}]}).encode()
        self.send_response(200); self.send_header("content-length", str(len(out))); self.end_headers(); self.wfile.write(out)

def call(base, m, path, body=None, tok=None):
    r = urllib.request.Request(base + path, json.dumps(body).encode() if body is not None else None, {"content-type": "application/json", **({"authorization": "Bearer " + tok} if tok else {})}, method=m)
    try:
        with urllib.request.urlopen(r) as x: return x.status, json.loads(x.read())
    except urllib.error.HTTPError as e: return e.code, json.loads(e.read())

class T(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.llm = HTTPServer(("127.0.0.1", 0), Stub); threading.Thread(target=cls.llm.serve_forever, daemon=True).start()
        cls.srv = server.make_server(port=0); threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.b = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        cls.tok = call(cls.b, "POST", "/api/auth/register", {"name": "admin1", "password": "senha-forte-1"})[1]["token"]       # 1º = admin
        cls.tok2 = call(cls.b, "POST", "/api/auth/register", {"name": "usuario2", "password": "senha-forte-2"})[1]["token"]
        server.LIMITS["req_per_min"] = 100000
        for t in (cls.tok, cls.tok2): cls.setup_user(t)
        call(cls.b, "PUT", "/api/settings/providers", {"llm": {"provider": "openai_compatible", "base_url": f"http://127.0.0.1:{cls.llm.server_address[1]}", "api_key": "segredo-xyz", "model": "m"}}, cls.tok)
    @classmethod
    def setup_user(cls, t):
        for cid, leg in (("rody", "left"), ("bolinha", "ambidextrous"), ("max", "right")):
            call(cls.b, "PUT", f"/api/characters/{cid}", {"dominant_leg": leg, "height_m": 1.2}, t); call(cls.b, "PUT", f"/api/characters/{cid}/voice", {"voice_id": "piper:crianca_m_jeff"}, t)
    def c(self, m, p, body=None, tok=None): return call(self.b, m, p, body, tok or self.tok)
    def wait(self, eid, st, t=30, tok=None):
        for _ in range(int(t / 0.2)):
            e = self.c("GET", f"/api/episodes/{eid}", tok=tok)[1]
            if e["status"] in st: return e
            time.sleep(0.2)
        self.fail(f"timeout status={e['status']}")
    def new_ep(self, idea="x", tok=None, chars=("rody", "bolinha"), sec=7):
        return self.c("POST", "/api/episodes", {"idea": idea, "seconds": sec, "characters": list(chars), "extras": 1}, tok)[1]["id"]
    def plot_approve(self, eid, tok=None):
        self.assertEqual(self.c("POST", f"/api/episodes/{eid}/plot", {}, tok)[0], 200); self.c("POST", f"/api/episodes/{eid}/approve", {}, tok)

    def test_flow_cache_corrections_memory(self):
        eid = self.new_ep("Rody e Bolinha treinam"); Stub.plot = mkplot(); self.plot_approve(eid)
        self.assertEqual(self.c("POST", f"/api/episodes/{eid}/produce", {})[0], 200); e = self.wait(eid, ("done",))
        self.assertEqual(self.c("GET", f"/api/episodes/{eid}/progress")[1]["percent"], 100.0)
        with urllib.request.urlopen(self.b + e["video_url"]) as r: self.assertGreater(len(r.read()), 1000)
        Stub.plot = mkplot(("a", "b corrigida")); self.c("POST", f"/api/episodes/{eid}/corrections", {"text": "mude cena 2"}); self.wait(eid, ("done",))
        self.assertTrue(json.dumps(Stub.calls[-1], ensure_ascii=False).count("CORREÇÃO"))
        mem = json.loads(server.db.one("SELECT memory FROM series WHERE user_id=1")["memory"]); ep = self.c("GET", f"/api/episodes/{eid}")[1]; self.assertEqual(len([m for m in mem if m["episode"] == ep["number"] and m["season"] == ep["season"]]), 1)
        sb = self.c("GET", f"/api/episodes/{eid}/storyboard")[1]; self.assertEqual(len(sb), 2); self.assertEqual(sb[0]["beats"][0]["type"], "talk")
    def test_cache_includes_versions(self):
        ep = dict(server.db.one("SELECT * FROM episodes WHERE id=?", (self.new_ep(),)), plot=json.dumps(mkplot())); spec = mkplot()["scenes"][0]; h1 = server.scene_hash(1, ep, spec)
        old = server.MOTION_VERSION; server.MOTION_VERSION = "outro"; h2 = server.scene_hash(1, ep, spec); server.MOTION_VERSION = old
        self.assertNotEqual(h1, h2); self.c("PUT", "/api/characters/rody/voice", {"voice_id": "piper:outra"}); h3 = server.scene_hash(1, dict(ep, config=None), spec)
        self.c("PUT", "/api/characters/rody/voice", {"voice_id": "piper:crianca_m_jeff"}); self.assertNotEqual(h1, h3)
    def test_voice_frozen_after_first_production(self):
        eid = self.new_ep(); Stub.plot = mkplot(); self.plot_approve(eid); self.c("POST", f"/api/episodes/{eid}/produce", {}); self.wait(eid, ("done",))
        self.c("PUT", "/api/characters/rody/voice", {"voice_id": "piper:mudou"})
        self.assertEqual(json.loads(server.db.one("SELECT config FROM episodes WHERE id=?", (eid,))["config"])["rody"]["voice_id"], "piper:crianca_m_jeff")
        self.c("PUT", "/api/characters/rody/voice", {"voice_id": "piper:crianca_m_jeff"})
    def test_security(self):
        self.assertEqual(self.c("GET", "/api/characters", tok="invalido")[0], 401)
        self.assertEqual(self.c("PUT", "/api/settings/providers", {"llm": {}}, self.tok2)[0], 403)             # usuário comum não altera provedores
        self.assertEqual(self.c("PUT", "/api/admin/limits", {"llm_per_day": 1}, self.tok2)[0], 403)
        s = self.c("GET", "/api/settings/providers")[1]; self.assertEqual(s["llm"]["api_key"], "***configurada***"); self.assertNotIn("segredo-xyz", json.dumps(self.c("GET", "/api/settings/providers", tok=self.tok2)[1]))
        self.assertEqual(self.c("PUT", "/api/characters/rody", {"dominant_leg": "right"})[0], 403)
        self.assertEqual(self.c("PUT", "/api/characters/max", {"height_m": 9})[0], 400)
        for path in ("/models/rody.glb", "/media/ep1/episode.mp4"):                                           # sem assinatura
            self.assertEqual(urllib.request.urlopen(urllib.request.Request(self.b + path)).status if False else self._code(path), 403)
        url = self.c("GET", "/api/characters/rody/model")[1]["url"]; self.assertEqual(self._code(url), 200)
        self.assertEqual(self._code(url[:-3] + "000"), 403)                                                    # assinatura adulterada
        self.assertEqual(self._code(url.replace("exp=", "exp=1")), 403)
        t = call(self.b, "POST", "/api/auth/login", {"name": "usuario2", "password": "senha-forte-2"})[1]["token"]
        self.assertEqual(call(self.b, "GET", "/api/me", None, t)[0], 200); call(self.b, "POST", "/api/auth/logout", {}, t); self.assertEqual(call(self.b, "GET", "/api/me", None, t)[0], 401)  # revogação
        server.db.x("UPDATE tokens SET expires=? WHERE token=?", (time.time() - 1, server.hashlib.sha256(self.tok2.encode()).hexdigest()))
        self.assertEqual(self.c("GET", "/api/me", tok=self.tok2)[0], 401)                                      # expiração
        self.tok2 = call(self.b, "POST", "/api/auth/login", {"name": "usuario2", "password": "senha-forte-2"})[1]["token"]
        self.assertEqual(call(self.b, "POST", "/api/auth/login", {"name": "admin1", "password": "errada!!!"})[0], 401)
    def _code(self, path):
        try: return urllib.request.urlopen(self.b + path).status
        except urllib.error.HTTPError as e: return e.code
    def test_isolation(self):
        eid = self.new_ep("segredo do usuario1"); self.assertEqual(self.c("GET", f"/api/episodes/{eid}", tok=self.tok2)[0], 404)
        self.assertEqual(self.c("POST", f"/api/episodes/{eid}/cancel", {}, self.tok2)[0], 404)
        self.assertNotIn(eid, [e["id"] for e in self.c("GET", "/api/episodes", tok=self.tok2)[1]])
        self.c("PUT", "/api/characters/luna", {"height_m": 1.1}); self.assertIsNone(next(c for c in self.c("GET", "/api/characters", tok=self.tok2)[1] if c["id"] == "luna")["height_m"])
    def test_rate_and_budget_limits(self):
        old = server.LIMITS["llm_per_day"]; eid = self.new_ep(tok=self.tok2); Stub.plot = mkplot(); used = server.db.one("SELECT COALESCE(SUM(n),0) n FROM usage WHERE user_id=2 AND kind='llm_calls'")["n"]
        server.LIMITS["llm_per_day"] = int(used) + 1; self.assertEqual(self.c("POST", f"/api/episodes/{eid}/plot", {}, self.tok2)[0], 200)
        self.assertEqual(self.c("POST", f"/api/episodes/{eid}/plot", {}, self.tok2)[0], 429); server.LIMITS["llm_per_day"] = old
        server.LIMITS["req_per_min"] = 3; server._hits.clear(); codes = [self.c("GET", "/api/motions")[0] for _ in range(6)]; server.LIMITS["req_per_min"] = 100000; self.assertIn(429, codes)
    def test_plot_validation(self):
        eid = self.new_ep(); bad = mkplot(); bad["scenes"][0]["beats"][0]["actor"] = "intruso"; bad["scenes"][1]["beats"].append({"t": 99, "type": "voar", "actor": "rody"}); Stub.plot = bad
        code, r = self.c("POST", f"/api/episodes/{eid}/plot", {}); self.assertEqual(code, 422); self.assertTrue(r["errors"]); Stub.plot = mkplot()
        semextra = mkplot(); semextra["extras"] = []; Stub.plot = semextra; self.assertEqual(self.c("POST", f"/api/episodes/{eid}/plot", {})[0], 422); Stub.plot = mkplot()
    def test_blocks_before_produce(self):
        eid = self.new_ep(chars=("luna",)); Stub.plot = mkplot(); Stub.plot["scenes"][0]["beats"] = []; Stub.plot["scenes"][1]["beats"] = []; self.plot_approve(eid)
        code, r = self.c("POST", f"/api/episodes/{eid}/produce", {}); self.assertEqual(code, 409); Stub.plot = mkplot()
    def test_cancel_during_render_and_restart_recovery(self):
        os.environ["FUTRODY_TEST_DELAY"] = "3"; eid = self.new_ep("cancelar"); Stub.plot = mkplot(("c1", "c2")); self.plot_approve(eid); self.c("POST", f"/api/episodes/{eid}/produce", {})
        time.sleep(1); t0 = time.time(); self.c("POST", f"/api/episodes/{eid}/cancel", {}); self.wait(eid, ("cancelled",), 10); self.assertLess(time.time() - t0, 2.5)   # interrompe no meio da cena
        os.environ["FUTRODY_TEST_DELAY"] = "0.05"; self.c("POST", f"/api/episodes/{eid}/produce", {}); self.wait(eid, ("done",), 30)
        # recuperação: simula queda com job 'running' e cena 'rendering' e sobe novo worker
        eid2 = self.new_ep("queda"); Stub.plot = mkplot(("q1", "q2")); self.plot_approve(eid2); self.c("POST", f"/api/episodes/{eid2}/produce", {}); self.wait(eid2, ("done",))
        server.db.x("UPDATE jobs SET status='running' WHERE episode_id=?", (eid2,)); server.db.x("UPDATE scenes SET status='rendering',artifact=NULL WHERE episode_id=? AND idx=1", (eid2,))
        stop = threading.Event(); th = threading.Thread(target=server.worker_loop, args=(stop,), daemon=True); th.start()
        for _ in range(100):
            if server.db.one("SELECT status FROM jobs WHERE episode_id=? ORDER BY id DESC", (eid2,))["status"] == "done": break
            time.sleep(0.2)
        stop.set(); self.assertEqual(server.db.one("SELECT status FROM jobs WHERE episode_id=? ORDER BY id DESC", (eid2,))["status"], "done")
        Stub.plot = mkplot()
    def test_gc_and_series(self):
        self.assertIsInstance(server.gc_media(0), int); s = self.c("GET", "/api/series")[1]; self.assertTrue(s and s[0]["seasons"])
if __name__ == "__main__": unittest.main(verbosity=2)
