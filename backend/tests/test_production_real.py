"""TESTE REAL DE PRODUÇÃO (separado dos testes com clipes cinza): backend real -> executor 'blender' -> engine/scene_render.py -> Blender/Cycles + Piper + FFmpeg -> MP4.
Sem dublês de LLM: o enredo entra pelo endpoint de edição manual (aprovação do usuário). Requer BLENDER_BIN, FUTRODY_PIPER_MODELS, FUTRODY_PYTHON com piper e ffmpeg."""
import json, os, sys, tempfile, threading, time, unittest, urllib.request, subprocess
from pathlib import Path
os.environ.update(no_proxy="127.0.0.1", NO_PROXY="127.0.0.1", FUTRODY_DATA=tempfile.mkdtemp(), FUTRODY_EXECUTOR="blender")
os.environ.setdefault("FUTRODY_RENDER_SCALE", "25"); os.environ.setdefault("FUTRODY_SAMPLES", "4"); os.environ.setdefault("FUTRODY_RENDER_PROCS", "4")
sys.path.insert(0, str(Path(__file__).resolve().parents[1])); import server
def call(b, m, p, body=None, tok=None):
    r = urllib.request.Request(b + p, json.dumps(body).encode() if body is not None else None, {"content-type": "application/json", **({"authorization": "Bearer " + tok} if tok else {})}, method=m)
    try:
        with urllib.request.urlopen(r) as x: return x.status, json.loads(x.read())
    except urllib.error.HTTPError as e: return e.code, json.loads(e.read())
class Real(unittest.TestCase):
    def test_episode_real_video(self):
        srv = server.make_server(port=0); threading.Thread(target=srv.serve_forever, daemon=True).start(); b = f"http://127.0.0.1:{srv.server_address[1]}"
        tok = call(b, "POST", "/api/auth/register", {"name": "admin-real", "password": "senha-forte-real"})[1]["token"]
        call(b, "PUT", "/api/settings/providers", {"voice": {"piper_models": os.environ["FUTRODY_PIPER_MODELS"]}}, tok)
        for cid, leg, h, v in (("rody", "left", 1.3, "piper:crianca_m_jeff"), ("bolinha", "right", 0.95, "piper:animada_bolinha")):
            self.assertEqual(call(b, "PUT", f"/api/characters/{cid}", {"dominant_leg": leg, "height_m": h}, tok)[0], 200); call(b, "PUT", f"/api/characters/{cid}/voice", {"voice_id": v}, tok)
        job = json.load(open(Path(__file__).resolve().parents[2] / "episodes" / "ep002_piloto" / "job.json")); spec = job["spec"]
        spec["duration_s"] = int(os.environ.get("TEST_SCENE_S", "30"))
        spec["beats"] = [x for x in spec["beats"] if x["t"] < spec["duration_s"] - 3]
        eid = call(b, "POST", "/api/episodes", {"idea": "Rody e Bolinha treinam e Rody faz gol de esquerda", "seconds": spec["duration_s"], "characters": ["rody", "bolinha"], "quality": "1080x1920@30"}, tok)[1]["id"]
        plot = {"title": "Treino", "logline": "l", "extras": [], "continuity_notes": "n", "scenes": [spec]}
        self.assertEqual(call(b, "PUT", f"/api/episodes/{eid}/edit", {"plot": plot}, tok)[0], 200); call(b, "POST", f"/api/episodes/{eid}/approve", {}, tok)
        self.assertEqual(call(b, "POST", f"/api/episodes/{eid}/produce", {}, tok)[0], 200)
        for _ in range(7000):
            e = call(b, "GET", f"/api/episodes/{eid}", tok=tok)[1]
            if e["status"] in ("done", "failed", "blocked"): break
            time.sleep(1)
        self.assertEqual(e["status"], "done", call(b, "GET", f"/api/episodes/{eid}/progress", tok=tok)[1])
        out = Path(os.environ.get("TEST_OUT", "real_episode.mp4")); out.write_bytes(urllib.request.urlopen(b + e["video_url"]).read())
        info = subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name,width,height,r_frame_rate:format=duration", "-of", "json", str(out)]); print(info.decode())
        self.assertGreater(float(json.loads(info)["format"]["duration"]), spec["duration_s"] - 0.5)
        rep = [f for f in Path(server.DATA, "media").glob("scene_*.mp4.report.json")]; self.assertTrue(rep); print(rep[0].read_text()[:1500])
if __name__ == "__main__": unittest.main(verbosity=2)
