#!/usr/bin/env bash
# Instala o Blender oficial (versão fixa) em Linux x64, verificando o SHA-256. Sem serviços pagos.
# Uso: tools/setup_blender.sh [DIR_DESTINO]   -> imprime o caminho do executável na última linha.
set -euo pipefail
VER="4.2.9"
SHA="dfbc127a7d28f9c2175b23bf9d6701b2855f31eedfb391f9a6e60adb24572846"
DEST="${1:-$HOME/.cache/fut-rody/blender}"
TAR="blender-${VER}-linux-x64.tar.xz"
URL="https://download.blender.org/release/Blender4.2/${TAR}"
BIN="$DEST/blender-${VER}-linux-x64/blender"
mkdir -p "$DEST"
if [ ! -x "$BIN" ]; then
  if [ ! -f "$DEST/$TAR" ]; then curl -fsSL --retry 4 -o "$DEST/$TAR" "$URL"; fi
  echo "$SHA  $DEST/$TAR" | sha256sum -c - >&2
  tar -xf "$DEST/$TAR" -C "$DEST"
fi
"$BIN" -b --version >&2
echo "$BIN"
