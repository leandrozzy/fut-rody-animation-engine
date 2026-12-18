#!/usr/bin/env python3
"""Controle de qualidade mínimo e objetivo da renderização de teste.
Uso: python3 qa/check_render.py DIR   (requer Pillow). Falha (exit 1) se qualquer checagem falhar.
Verifica: arquivos existem; PNG com a resolução do relatório; imagem não é branca/preta/uniforme;
MP4 tem contêiner válido e tamanho plausível. Não julga estética nem fidelidade dos personagens.
"""
import json
import sys
from pathlib import Path

from PIL import Image, ImageStat


def main(d):
    d = Path(d)
    rep = json.loads((d / "render_report.json").read_text(encoding="utf-8"))
    errs, res = [], {}
    png = d / rep["still"]["file"]
    if not png.is_file():
        errs.append("still ausente")
    else:
        im = Image.open(png).convert("RGB")
        if list(im.size) != rep["still"]["resolution"]:
            errs.append(f"resolução {im.size} != {rep['still']['resolution']}")
        st = ImageStat.Stat(im)
        res["still_mean_rgb"] = [round(x, 1) for x in st.mean]
        res["still_stddev_rgb"] = [round(x, 1) for x in st.stddev]
        if max(st.stddev) < 5:
            errs.append("imagem praticamente uniforme (render vazio?)")
        if max(st.mean) > 250 or max(st.mean) < 5:
            errs.append("imagem estourada/preta")
    mp4 = d / rep["video"]["file"]
    if not mp4.is_file() or mp4.stat().st_size < 10_000:
        errs.append("vídeo ausente ou pequeno demais")
    elif mp4.read_bytes()[4:8] != b"ftyp":
        errs.append("vídeo sem cabeçalho MP4 (ftyp)")
    res["video_bytes"] = mp4.stat().st_size if mp4.is_file() else 0
    out = {"passed": not errs, "errors": errs, "metrics": res}
    (d / "qa_report.json").write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps(out, ensure_ascii=False))
    return 0 if not errs else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
