#!/usr/bin/env python3
"""Síntese de voz (Piper, local, gratuita) com a biblioteca voices/voices.json.
Uso: python tts.py --voice crianca_m_jeff --text "Olá!" --out saida.wav [--models DIR]
Efeitos/tom aplicados com FFmpeg. Retorna duração em segundos no stdout (JSON)."""
import argparse, json, subprocess, sys, tempfile, wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIB = json.loads((ROOT / "voices" / "voices.json").read_text(encoding="utf-8"))

def synth(voice_id, text, out, models_dir, sr=44100):
    v = next(x for x in LIB["voices"] if x["id"] == voice_id)
    from piper import PiperVoice
    model = Path(models_dir) / LIB["base_models"][v["base"]]["file"]
    pv = PiperVoice.load(str(model))
    tmp = Path(tempfile.mkdtemp()) / "raw.wav"
    with wave.open(str(tmp), "wb") as w:
        pv.synthesize_wav(text, w)
    src_sr = wave.open(str(tmp)).getframerate()
    p, s = v["pitch"], v["speed"]
    # tom: asetrate muda tom+velocidade; atempo compensa para controlar velocidade final
    flt = [f"asetrate={int(src_sr * p)}", f"aresample={sr}", f"atempo={min(max(s / p, 0.5), 2.0):.4f}"]
    if v["effect"] == "robot":
        flt += ["aecho=0.8:0.7:12:0.45", "acrusher=bits=10:mix=0.5:mode=lin", "tremolo=f=38:d=0.35"]
    flt += ["highpass=f=80", "loudnorm=I=-18:TP=-2:LRA=7"]
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(tmp), "-af", ",".join(flt), "-ar", str(sr), "-ac", "1", str(out)], check=True)
    w = wave.open(str(out)); return w.getnframes() / w.getframerate()

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--voice"); ap.add_argument("--text"); ap.add_argument("--out"); ap.add_argument("--models", required=True)
    a = ap.parse_args(); d = synth(a.voice, a.text, a.out, a.models)
    print(json.dumps({"voice": a.voice, "seconds": round(d, 3), "out": a.out}))
