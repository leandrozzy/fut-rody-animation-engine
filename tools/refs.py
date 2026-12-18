#!/usr/bin/env python3
"""Guarda das referências originais imutáveis do Fut Rody.

Comandos:
  add     Acrescenta ao manifesto SOMENTE arquivos novos (nunca altera entradas existentes).
  init    Gera references/MANIFEST.json (RECUSA se já existir: o manifesto é imutável).
  verify  Confere cada arquivo de references/originals/ contra o manifesto
          e valida characters/characters.json. Sai com código != 0 em qualquer divergência.

Somente biblioteca padrão + Pillow (apenas para ler dimensões).
"""
import hashlib
import json
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ORIG = ROOT / "references" / "originals"
MANIFEST = ROOT / "references" / "MANIFEST.json"
REGISTRY = ROOT / "characters" / "characters.json"

# Nomes de arquivo como chegaram ao repositório (histórico git preserva os bytes).
ORIGINAL_NAMES = {
    "rody/body.jpg": "Rody Corpo.jpg", "rody/portrait.jpg": "Rody Retrato.jpg",
    "bolinha/body.jpg": "Bolinha Corpo.jpg", "bolinha/portrait.jpg": "Bolinha Retrato.jpg",
    "luna/body.jpg": "Luna Corpo.jpg", "luna/portrait.jpg": "Luna Retrato.jpg",
    "robo/body.jpg": "Robot Corpo.jpg", "robo/portrait.jpg": "Robot Retrato.jpg",
    "max/body.png": "Max Corpo.png", "max/portrait.png": "Max Retrato.png",
    "professor_leo/body.jpg": "Professor Leo Corpo.jpg",
    "professor_leo/portrait.jpg": "Professor Leo Retrato.jpg",
    "tico/body.jpg": "Tico Corpo.jpg", "tico/portrait.jpg": "Tico Retrato.jpg",
    "rody/sheet.png": "Rody.png", "bolinha/sheet.png": "Bolinha.png", "luna/sheet.png": "Luna.png", "max/sheet.png": "Max.png",
    "professor_leo/sheet.png": "Professor Leo.png", "robo/sheet.png": "Robot.png",
    "tico/sheet.png": "Tico.png",
}
CAST = ["rody", "bolinha", "luna", "robo", "max", "professor_leo", "tico"]


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def dims(p: Path):
    b = p.read_bytes()
    if b[:8] == b"\x89PNG\r\n\x1a\n":
        return struct.unpack(">II", b[16:24])
    # JPEG: procurar marcador SOFn
    i = 2
    while i < len(b):
        if b[i] != 0xFF:
            i += 1
            continue
        m = b[i + 1]
        if 0xC0 <= m <= 0xCF and m not in (0xC4, 0xC8, 0xCC):
            h, w = struct.unpack(">HH", b[i + 5:i + 9])
            return w, h
        i += 2 + struct.unpack(">H", b[i + 2:i + 4])[0]
    raise ValueError(f"dimensões não encontradas: {p}")


def files():
    return sorted(p for p in ORIG.rglob("*") if p.is_file())


def cmd_init():
    if MANIFEST.exists():
        print("RECUSADO: references/MANIFEST.json já existe e é imutável.", file=sys.stderr)
        return 2
    entries = {}
    for p in files():
        rel = p.relative_to(ORIG).as_posix()
        w, h = dims(p)
        entries[rel] = {"sha256": sha256(p), "bytes": p.stat().st_size, "width": w,
                        "height": h, "original_filename": ORIGINAL_NAMES.get(rel)}
    MANIFEST.write_text(json.dumps({"schema_version": 1, "files": entries}, indent=2,
                                   ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"manifesto criado com {len(entries)} arquivos")
    return 0


def cmd_add():
    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    entries, n = data["files"], 0
    for p in files():
        rel = p.relative_to(ORIG).as_posix()
        if rel in entries:
            continue
        w, h = dims(p)
        entries[rel] = {"sha256": sha256(p), "bytes": p.stat().st_size, "width": w,
                        "height": h, "original_filename": ORIGINAL_NAMES.get(rel)}
        n += 1
    MANIFEST.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{n} arquivo(s) novo(s) adicionado(s); entradas existentes intactas")
    return 0


def cmd_verify():
    errors = []
    if not MANIFEST.exists():
        print("ERRO: manifesto ausente", file=sys.stderr)
        return 1
    man = json.loads(MANIFEST.read_text(encoding="utf-8"))["files"]
    present = {p.relative_to(ORIG).as_posix(): p for p in files()}
    for rel, meta in man.items():
        p = present.get(rel)
        if p is None:
            errors.append(f"AUSENTE: {rel}")
        elif sha256(p) != meta["sha256"]:
            errors.append(f"ALTERADO: {rel}")
    for rel in present:
        if rel not in man:
            errors.append(f"NÃO REGISTRADO: {rel}")
    # registro de personagens
    reg = json.loads(REGISTRY.read_text(encoding="utf-8"))
    cast = reg["canonical_cast"]
    if sorted(cast) != sorted(CAST):
        errors.append(f"elenco canônico divergente: {cast}")
    for cid in cast:
        c = reg["characters"].get(cid)
        if not c:
            errors.append(f"personagem sem cadastro: {cid}")
            continue
        for r in c["references"]:
            if not (ROOT / r).is_file():
                errors.append(f"{cid}: referência inexistente {r}")
            elif Path(r).relative_to("references/originals").as_posix() not in man:
                errors.append(f"{cid}: referência fora do manifesto {r}")
    mm = ROOT / "models_source" / "MANIFEST.json"
    if mm.exists():
        for name, meta in json.loads(mm.read_text(encoding="utf-8"))["files"].items():
            p = ROOT / "models_source" / name
            if not p.is_file():
                errors.append(f"MODELO AUSENTE: {name}")
                continue
            head = p.read_bytes()[:200]
            if head.startswith(b"version https://git-lfs"):  # checkout sem LFS: comparar o oid do ponteiro
                ok = f"oid sha256:{meta['sha256']}".encode() in p.read_bytes()
            else:
                ok = sha256(p) == meta["sha256"]
            if not ok:
                errors.append(f"MODELO ALTERADO: {name}")
    rody = reg["characters"].get("rody", {})
    lt = rody.get("locked_traits", {})
    if lt.get("dominant_leg") != "left" or lt.get("handedness") != "left":
        errors.append("REGRA VIOLADA: Rody deve ser canhoto (perna e mão dominantes = 'left')")
    pending = []
    for cid in cast:
        leg = reg["characters"].get(cid, {}).get("dominant_leg")
        if leg not in ("left", "right", "ambidextrous", "pending_user_definition"):
            errors.append(f"{cid}: 'dominant_leg' ausente ou inválida ({leg!r})")
        elif leg == "pending_user_definition":
            pending.append(cid)
    if pending:
        print(f"AVISO: perna dominante ainda não definida pelo responsável: {', '.join(pending)} "
              "(bloqueia animação desses personagens)")
    for e in errors:
        print(e, file=sys.stderr)
    if errors:
        return 1
    print(f"OK: {len(man)} referências íntegras; elenco de {len(cast)} personagens; Rody canhoto (perna e mão esquerdas).")
    return 0


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "verify"
    sys.exit({"init": cmd_init, "add": cmd_add, "verify": cmd_verify}.get(cmd, lambda: (print(__doc__), 2)[1])())
