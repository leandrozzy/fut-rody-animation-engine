"""Teste de renderização do pipeline Fut Rody (Blender headless, Cycles CPU).

Uso:  blender -b -noaudio --python engine/render_test.py -- --out DIR [--samples N] [--frames N]

IMPORTANTE: isto NÃO é um modelo de personagem. Os personagens aparecem apenas como
CARTÕES PLANOS com as imagens originais (somente leitura), para provar que o pipeline
carrega referências, ilumina, renderiza imagem estática e vídeo. Nenhum personagem foi modelado.
"""
import argparse
import json
import math
import os
import sys
import time
from pathlib import Path

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
from guards import assert_no_mirror  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
CAST = ["rody", "bolinha", "luna", "robo", "max", "professor_leo", "tico"]


def parse():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--samples", type=int, default=32)
    ap.add_argument("--frames", type=int, default=24)
    return ap.parse_args(argv)


def reset():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def add_card(cid, x, height=2.0):
    """Cartão plano com a imagem original (cópia em memória; arquivo nunca é escrito)."""
    folder = ROOT / "references" / "originals" / cid
    src = next(p for p in sorted(folder.iterdir()) if p.stem == "body")
    img = bpy.data.images.load(str(src))
    img.pack()  # empacota na cena; o original em disco permanece intocado
    w, h = img.size
    plane_w = height * w / h
    bpy.ops.mesh.primitive_plane_add(size=1)
    o = bpy.context.active_object
    o.name = f"card_{cid}"
    o.dimensions = (plane_w, height, 0)
    o.rotation_euler = (math.pi / 2, 0, 0)  # em pé, voltado para -Y (câmera)
    o.location = (x, 0, height / 2)
    bpy.ops.object.transform_apply(scale=True)
    mat = bpy.data.materials.new(f"mat_{cid}")
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = img
    emit = nt.nodes.new("ShaderNodeEmission")
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    nt.links.new(tex.outputs["Color"], emit.inputs["Color"])
    nt.links.new(emit.outputs["Emission"], out.inputs["Surface"])
    o.data.materials.append(mat)
    return o, plane_w


def build_scene():
    cards, x = [], 0.0
    widths = []
    for cid in CAST:
        o, w = add_card(cid, 0)
        cards.append(o)
        widths.append(w)
    gap = 0.25
    total = sum(widths) + gap * (len(widths) - 1)
    x = -total / 2
    for o, w in zip(cards, widths):
        o.location.x = x + w / 2
        x += w + gap
    # chão neutro
    bpy.ops.mesh.primitive_plane_add(size=40)
    floor = bpy.context.active_object
    floor.name = "floor"
    m = bpy.data.materials.new("floor")
    m.use_nodes = True
    m.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.35, 0.35, 0.37, 1)
    floor.data.materials.append(m)
    # luz de área suave (afeta só o chão; cartões são emissivos)
    bpy.ops.object.light_add(type="AREA", location=(0, -4, 6))
    light = bpy.context.active_object
    light.data.energy = 800
    light.data.size = 6
    # câmera com empty alvo para órbita
    bpy.ops.object.empty_add(location=(0, 0, 1.0))
    target = bpy.context.active_object
    target.name = "orbit_target"
    bpy.ops.object.camera_add(location=(0, -total * 0.95, 1.4))
    cam = bpy.context.active_object
    c = cam.constraints.new("TRACK_TO")
    c.target = target
    c.track_axis = "TRACK_NEGATIVE_Z"
    c.up_axis = "UP_Y"
    cam.data.lens = 35
    bpy.context.scene.camera = cam
    assert_no_mirror(cards)
    return cam, target, total


def configure(scene, samples, res, path, fmt="PNG"):
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = samples
    scene.cycles.use_denoising = False
    scene.render.resolution_x, scene.render.resolution_y = res
    scene.render.resolution_percentage = 100
    scene.view_settings.view_transform = "Standard"
    scene.world = bpy.data.worlds.new("w")
    scene.world.use_nodes = True
    scene.world.node_tree.nodes["Background"].inputs[0].default_value = (0.12, 0.12, 0.14, 1)
    scene.render.filepath = str(path)
    if fmt == "PNG":
        scene.render.image_settings.file_format = "PNG"
    else:
        scene.render.image_settings.file_format = "FFMPEG"
        scene.render.ffmpeg.format = "MPEG4"
        scene.render.ffmpeg.codec = "H264"
        scene.render.ffmpeg.constant_rate_factor = "MEDIUM"


def main():
    a = parse()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    reset()
    cam, target, total = build_scene()
    scene = bpy.context.scene
    report = {"blender": bpy.app.version_string, "engine": "CYCLES", "device": "CPU",
              "cast_cards": CAST, "note": "cartões planos de referência; NÃO são modelos 3D"}

    # 1) imagem estática
    configure(scene, a.samples, (1280, 720), out / "still.png")
    t = time.perf_counter()
    bpy.ops.render.render(write_still=True)
    report["still"] = {"file": "still.png", "resolution": [1280, 720], "samples": a.samples,
                       "seconds": round(time.perf_counter() - t, 2)}

    # 2) vídeo curto: pequena órbita da câmera ao redor do alvo
    scene.frame_start, scene.frame_end = 1, a.frames
    scene.render.fps = 24
    cam.parent = None
    r = total * 0.95
    for f in range(1, a.frames + 1):
        ang = math.radians(-20 + 40 * (f - 1) / max(a.frames - 1, 1))
        cam.location = (r * math.sin(ang), -r * math.cos(ang), 1.4)
        cam.keyframe_insert("location", frame=f)
    configure(scene, max(a.samples // 2, 8), (854, 480), out / "orbit.mp4", fmt="VIDEO")
    t = time.perf_counter()
    bpy.ops.render.render(animation=True)
    report["video"] = {"file": "orbit.mp4", "resolution": [854, 480], "frames": a.frames, "fps": 24,
                       "seconds": round(time.perf_counter() - t, 2)}
    (out / "render_report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    print("RENDER_TEST_DONE", json.dumps(report))


main()
