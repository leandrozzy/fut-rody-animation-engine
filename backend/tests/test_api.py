"""Teste de integração do backend: servidor real + SQLite + worker + FFmpeg. O LLM é um servidor local DUBLÊ (compatível com OpenAI) —
prova a fila/API/cache, NÃO prova qualidade de roteiro nem renderização Blender (executor 'test' gera clipes cinza)."""
import json, os, subprocess, sys, tempfile, threading, time, unittest, urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
os.environ["no_proxy"] = "127.0.0.1"; os.environ["NO_PROXY"] = "127.0.0.1"
tmp = tempfile.mkdtemp(); os.environ.update(FUTRODY_DATA=tmp, FUTRODY_EXECUTOR="test", FUTRODY_ALLOW_TEST_EXECUTOR="1")
sys.path.insert(0, str(Path(__file__).resolve().parents[1])); import server

PLOT = {"title": "T", "logline": "L", "acts": {}, "continuity_notes": "n", "scenes": [{"idx": 0, "summary": "a", "duration_s": 3}, {"idx": 1, "summary": "b", "duration_s": 4}]}
class Stub(BaseHTTPRequestHandler):
    calls = []; plot = PLOT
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
        cls.tok = call(cls.b, "POST", "/api/auth/register", {"name": "tester", "password": "senha-forte-1"})[1]["token"]
    def c(self, m, p, body=None, tok=True): return call(self.b, m, p, body, self.tok if tok else None)
    def wait(self, eid, st, t=30):
        for _ in range(int(t / 0.2)):
            e = self.c("GET", f"/api/episodes/{eid}")[1]
            if e["status"] in st: return e
            time.sleep(0.2)
        self.fail(f"timeout, status={e['status']} progress={self.c('GET', f'/api/episodes/{eid}/progress')[1]}")
    def test_flow(self):
        self.assertEqual(self.c("GET", "/api/characters", tok=False)[0], 401)
        cs = self.c("GET", "/api/characters")[1]; self.assertEqual(len(cs), 7)
        self.assertEqual(self.c("PUT", "/api/characters/rody", {"dominant_leg": "right"})[0], 403)           # Rody canhoto travado
        self.assertEqual(self.c("PUT", "/api/characters/rody", {"dominant_leg": "left", "height_m": 1.3, "age": 10})[0], 200)
        self.assertEqual(self.c("PUT", "/api/characters/bolinha", {"dominant_leg": "ambidextrous", "height_m": 0.95})[0], 200)
        self.assertEqual(self.c("PUT", "/api/characters/bolinha", {"height_m": 9})[0], 400)
        for cid in ("rody", "bolinha"): self.assertEqual(self.c("PUT", f"/api/characters/{cid}/voice", {"voice_id": "piper:crianca_m_jeff"})[0], 200)
        sc = self.c("GET", "/api/scenarios/recommend?idea=treino+com+o+professor")[1]; self.assertEqual(sc[0]["id"], "centro_treino")
        code, ep = self.c("POST", "/api/episodes", {"idea": "Rody e Bolinha treinam", "minutes": 0, "seconds": 7, "characters": ["rody", "bolinha"], "extras": 1, "scenario": sc[0]})
        self.assertEqual(code, 200); eid = ep["id"]
        self.c("PUT", "/api/settings/providers", {})
        self.assertEqual(self.c("POST", f"/api/episodes/{eid}/plot", {})[0], 503)                              # sem LLM configurado: não finge IA
        self.c("PUT", "/api/settings/providers", {"llm": {"provider": "openai_compatible", "base_url": f"http://127.0.0.1:{self.llm.server_address[1]}", "api_key": "x", "model": "m"}})
        self.assertEqual(self.c("GET", "/api/settings/providers")[1]["llm"]["api_key"], "***configurada***")  # segredo não volta
        self.assertEqual(self.c("POST", f"/api/episodes/{eid}/produce", {})[0], 409)                           # sem aprovar
        self.assertEqual(self.c("POST", f"/api/episodes/{eid}/plot", {})[0], 200)
        self.assertEqual(self.c("POST", f"/api/episodes/{eid}/approve", {})[1]["status"], "approved")
        self.assertEqual(self.c("POST", f"/api/episodes/{eid}/produce", {})[0], 200)
        e = self.wait(eid, ("done",)); self.assertTrue(e["video_url"])
        pr = self.c("GET", f"/api/episodes/{eid}/progress")[1]; self.assertEqual(pr["percent"], 100.0)
        r = urllib.request.urlopen(self.b + e["video_url"]); data = r.read(); self.assertGreater(len(data), 1000)
        f = Path(tmp) / "x.mp4"; f.write_bytes(data); dur = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(f)]))
        self.assertAlmostEqual(dur, 7, delta=0.6)
        # correção por texto: só a cena 1 muda → cena 0 vem do cache
        Stub.plot = json.loads(json.dumps(PLOT)); Stub.plot["scenes"][1]["summary"] = "b corrigida"
        self.c("POST", f"/api/episodes/{eid}/corrections", {"text": "mude a cena 2"}); self.wait(eid, ("done",))
        sc = self.c("GET", f"/api/episodes/{eid}/progress")[1]["scenes"]; self.assertEqual(len(sc), 2)
        self.assertIn("anterior", json.dumps(Stub.calls[-1], ensure_ascii=False)); self.assertIn("CORREÇÃO", json.dumps(Stub.calls[-1], ensure_ascii=False))
        # memória narrativa registrada
        self.assertGreaterEqual(len(json.loads(server.db.one("SELECT memory FROM series")["memory"])), 1)
        # duração divergente é recusada
        Stub.plot = dict(PLOT, scenes=[{"idx": 0, "duration_s": 60}]); code, _ = self.c("POST", f"/api/episodes/{eid}/plot", {}); self.assertEqual(code, 422)
        Stub.plot = PLOT
    def llm_on(self): self.c("PUT", "/api/settings/providers", {"llm": {"provider": "openai_compatible", "base_url": f"http://127.0.0.1:{self.llm.server_address[1]}", "api_key": "x", "model": "m"}})
    def test_pending_leg_and_voice_block(self):
        self.llm_on()
        eid = self.c("POST", "/api/episodes", {"idea": "x", "seconds": 6, "characters": ["luna"]})[1]["id"]
        self.c("POST", f"/api/episodes/{eid}/plot", {}); self.c("POST", f"/api/episodes/{eid}/approve", {})
        code, r = self.c("POST", f"/api/episodes/{eid}/produce", {}); self.assertEqual(code, 409); self.assertIn("luna", r["missing"])
    def test_cancel(self):
        self.llm_on()
        os.environ["FUTRODY_TEST_DELAY"] = "1.5"
        self.c("PUT", "/api/characters/max", {"dominant_leg": "right"}); self.c("PUT", "/api/characters/max/voice", {"voice_id": "piper:adulto_m_cadu"})
        eid = self.c("POST", "/api/episodes", {"idea": "cancelar", "seconds": 7, "characters": ["max"]})[1]["id"]
        Stub.plot = dict(PLOT, scenes=[dict(s, summary="cancel" + str(i)) for i, s in enumerate(PLOT["scenes"])])
        self.c("POST", f"/api/episodes/{eid}/plot", {}); self.c("POST", f"/api/episodes/{eid}/approve", {}); self.c("POST", f"/api/episodes/{eid}/produce", {})
        time.sleep(0.5); self.c("POST", f"/api/episodes/{eid}/cancel", {}); self.wait(eid, ("cancelled",), 20)
        os.environ["FUTRODY_TEST_DELAY"] = "0.05"; self.c("POST", f"/api/episodes/{eid}/produce", {}); self.wait(eid, ("done",), 30)   # retomada
        Stub.plot = PLOT
if __name__ == "__main__": unittest.main(verbosity=2)
