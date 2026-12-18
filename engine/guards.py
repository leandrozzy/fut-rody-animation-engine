"""Guardas permanentes (CLAUDE.md). Funcionam dentro do Blender (bpy) ou com objetos simulados."""


def assert_no_mirror(objects):
    """Proíbe escala negativa (espelhamento). Espelhar o Rody o tornaria destro e inverteria logotipos."""
    bad = [o.name for o in objects if any(s < 0 for s in o.scale)]
    if bad:
        raise RuntimeError(f"ESPELHAMENTO PROIBIDO (escala negativa) em: {bad}")
