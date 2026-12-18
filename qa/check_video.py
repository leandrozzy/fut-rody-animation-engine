#!/usr/bin/env python3
"""QA do vídeo final: duração, resolução, fps, áudio presente, quadros não pretos/não idênticos.
Uso: python qa/check_video.py VIDEO.mp4 --duration 15 --size 720x1280 --fps 24 --out qa_report.json"""
import argparse, json, subprocess, sys
ap = argparse.ArgumentParser(); ap.add_argument("video"); ap.add_argument("--duration", type=float, required=True)
ap.add_argument("--size", required=True); ap.add_argument("--fps", type=int, required=True); ap.add_argument("--out", required=True)
a = ap.parse_args()
pr = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", a.video]))
v = next(s for s in pr["streams"] if s["codec_type"] == "video"); au = [s for s in pr["streams"] if s["codec_type"] == "audio"]
num, den = map(int, v["r_frame_rate"].split("/")); fps = num / den; dur = float(pr["format"]["duration"])
# luminância média por segundo (detecta preto/congelado)
raw = subprocess.check_output(["ffmpeg", "-v", "error", "-i", a.video, "-vf", "fps=2,scale=16:16,format=gray", "-f", "rawvideo", "-"])
fr = [raw[i:i + 256] for i in range(0, len(raw), 256)]; lum = [sum(f) / 256 for f in fr]
diffs = [sum(abs(x - y) for x, y in zip(fr[i], fr[i + 1])) / 256 for i in range(len(fr) - 1)]
vol = subprocess.run(["ffmpeg", "-i", a.video, "-af", "volumedetect", "-f", "null", "-"], capture_output=True, text=True).stderr
mean_db = next((float(l.split("mean_volume:")[1].split("dB")[0]) for l in vol.splitlines() if "mean_volume" in l), None)
chk = {"duracao_ok": abs(dur - a.duration) <= 0.15, "resolucao_ok": f'{v["width"]}x{v["height"]}' == a.size, "fps_ok": abs(fps - a.fps) < 0.01,
       "codec_h264": v["codec_name"] == "h264", "audio_presente": bool(au) and mean_db is not None and mean_db > -50,
       "sem_quadro_preto": min(lum) > 8, "sem_congelamento": all(d > 0.05 for d in diffs), "sem_superexposicao": max(lum) < 225}
rep = {"arquivo": a.video, "duracao_s": round(dur, 3), "fps": fps, "tamanho": f'{v["width"]}x{v["height"]}', "audio_mean_db": mean_db,
       "luminancia_min": round(min(lum), 1), "mudanca_min_entre_amostras": round(min(diffs), 2) if diffs else None, "checks": chk, "aprovado": all(chk.values())}
open(a.out, "w").write(json.dumps(rep, ensure_ascii=False, indent=1)); print(json.dumps(rep, ensure_ascii=False))
sys.exit(0 if rep["aprovado"] else 1)
