#!/usr/bin/env bash
# Baixa os modelos Piper (pt-BR, gratuitos) usados pelas vozes. Uso: engine/fetch_voices.sh DESTINO
set -euo pipefail
D="${1:?destino}"; mkdir -p "$D"; B="https://huggingface.co/rhasspy/piper-voices/resolve/main/pt/pt_BR"
for m in faber/medium/pt_BR-faber-medium cadu/medium/pt_BR-cadu-medium jeff/medium/pt_BR-jeff-medium edresson/low/pt_BR-edresson-low; do
  f="$(basename "$m")"; [ -s "$D/$f.onnx" ] || curl -fsSL --retry 4 -o "$D/$f.onnx" "$B/$m.onnx"
  [ -s "$D/$f.onnx.json" ] || curl -fsSL --retry 4 -o "$D/$f.onnx.json" "$B/$m.onnx.json"
done
ls -l "$D"
