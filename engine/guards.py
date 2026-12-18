"""Guardas permanentes (CLAUDE.md). Funcionam dentro do Blender (bpy) ou com objetos simulados."""


def assert_no_mirror(objects):
    """Proíbe escala negativa (espelhamento). Espelhar o Rody o tornaria destro e inverteria logotipos."""
    bad = [o.name for o in objects if any(s < 0 for s in o.scale)]
    if bad:
        raise RuntimeError(f"ESPELHAMENTO PROIBIDO (escala negativa) em: {bad}")


def require_dominant_leg(registry, char_id):
    """Bloqueia animar/rigar personagem sem perna dominante definida pelo responsável."""
    leg = registry["characters"][char_id].get("dominant_leg")
    if leg not in ("left", "right", "ambidextrous"):
        raise RuntimeError(f"{char_id}: perna dominante não definida pelo responsável (valor: {leg!r})")
    return leg
