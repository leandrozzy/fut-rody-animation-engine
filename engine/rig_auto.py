"""WP2: rig automático por anatomia + pesos automáticos + pose de teste.

blender -b -noaudio --python engine/rig_auto.py -- --char rody --type humanoid --blend models/rody/rody_prep.blend --out models/rody
Convenção: personagem olha para -Y; lado ESQUERDO do personagem = +X (sufixo .L). Nunca espelhar.
As posições das articulações vêm de medições em fatias da malha (ver docs/PROGRESSO.md) e
DEVEM ser aprovadas visualmente; este script não afirma qualidade, apenas a mede.
"""
import argparse, json, math, sys
from pathlib import Path
import bpy, numpy as np
from mathutils import Vector

# (nome, parent, head, tail); lados: {s} = +1 (.L) / -1 (.R)
HUMANOID = [
 ("root", None, (0,0,0), (0,0,0.1)),
 ("pelvis", "root", (0,0,0.62), (0,0,0.80)),
 ("spine", "pelvis", (0,0,0.80), (0,0,1.05)),
 ("chest", "spine", (0,0,1.05), (0,0,1.30)),
 ("neck", "chest", (0,0,1.30), (0,0,1.40)),
 ("head", "neck", (0,0,1.40), (0,0,1.90)),
 ("clavicle{S}", "chest", (0.03,0,1.27), (0.17,0,1.27)),
 ("upper_arm{S}", "clavicle{S}", (0.20,0,1.25), (0.25,0,1.00)),
 ("forearm{S}", "upper_arm{S}", (0.25,0,1.00), (0.245,0,0.86)),
 ("hand{S}", "forearm{S}", (0.245,0,0.86), (0.245,-0.02,0.64)),
 ("thigh{S}", "pelvis", (0.11,0,0.62), (0.13,0.02,0.36)),
 ("shin{S}", "thigh{S}", (0.13,0.02,0.36), (0.13,0,0.13)),
 ("foot{S}", "shin{S}", (0.13,0,0.13), (0.13,-0.14,0.04)),
]
BALL = [
 ("root", None, (0,0,0), (0,0,0.1)),
 ("body", "root", (0,0,0.55), (0,0,1.85)),
 ("upper_arm{S}", "body", (0.68,0,0.97), (0.76,0,0.72)),
 ("forearm{S}", "upper_arm{S}", (0.76,0,0.72), (0.68,0,0.52)),
 ("hand{S}", "forearm{S}", (0.68,0,0.52), (0.66,0,0.36)),
 ("thigh{S}", "root", (0.23,0,0.52), (0.23,0,0.34)),
 ("shin{S}", "thigh{S}", (0.23,0,0.34), (0.24,0,0.17)),
 ("foot{S}", "shin{S}", (0.24,0,0.17), (0.24,-0.35,0.05)),
]
SIDED = lambda n: "{S}" in n

def build(spec, name):
    arm = bpy.data.armatures.new(name); ob = bpy.data.objects.new(name, arm)
    bpy.context.collection.objects.link(ob); bpy.context.view_layer.objects.active = ob
    bpy.ops.object.mode_set(mode="EDIT")
    for (n, par, h, t) in spec:
        for s, suf in ((1, ".L"), (-1, ".R")) if SIDED(n) else ((0, ""),):
            f = lambda v: Vector((v[0] * (s if s else 1), v[1], v[2]))
            bn = arm.edit_bones.new(n.replace("{S}", suf)); bn.head, bn.tail = f(h), f(t)
            if par:
                bn.parent = arm.edit_bones[par.replace("{S}", suf if SIDED(par) else "")]
    bpy.ops.object.mode_set(mode="OBJECT"); return ob

def smooth(t):
    t = min(max(t, 0.0), 1.0); return t * t * (3 - 2 * t)

def seg_dist(p, bone):
    a, b = bone.head_local, bone.tail_local; ab = b - a
    t = max(0.0, min(1.0, (Vector(p) - a).dot(ab) / ab.length_squared)); return (Vector(p) - (a + ab * t)).length

def clean_weights(mesh, arm, kind):
    """Pesos automáticos vazam dos membros para o tronco (malha única fundida). Corrige por geometria:
    humanoide -> peso dos braços só fora do tronco (|x|>0.15, rampa até 0.22);
    bola -> membros só fora da esfera do corpo (raio ~0.74 do centro)."""
    me = mesh.data; names = [vg.name for vg in mesh.vertex_groups]
    limb = [n for n in names if n.startswith(("upper_arm", "forearm", "hand", "clavicle")) or (kind == "ball" and n.startswith(("thigh", "shin")))]
    core = "chest" if kind == "humanoid" else "body"
    for v in me.vertices:
        x, y, z = v.co
        if kind == "humanoid":
            f = 1.0
            if z < 1.4:
                side = 1 if x >= 0 else -1
                sfx = ".L" if side > 0 else ".R"
                f_arm = max(1 - smooth((seg_dist(v.co, arm.data.bones[b + sfx]) - r) / 0.03)
                            for b, r in (("upper_arm", 0.055), ("forearm", 0.05), ("hand", 0.075)))  # 1 = dentro do braço
                f = f_arm if z < 1.18 else max(f_arm, smooth((z - 1.18) / 0.1))  # fração do peso de membro que se mantém
        else:
            d = ((x * x + y * y + (z - 1.2) ** 2) ** 0.5)
            f = smooth((d - 0.72) / 0.06) if z > 0.5 else 1.0
        if f >= 0.999: continue
        moved = 0.0
        for g in v.groups:
            if mesh.vertex_groups[g.group].name in limb:
                moved += g.weight * (1 - f); mesh.vertex_groups[g.group].add([v.index], g.weight * f, "REPLACE")
        if moved > 0:
            tgt = core
            if kind == "humanoid": tgt = "chest" if z > 1.05 else ("spine" if z > 0.8 else "pelvis")
            vg = mesh.vertex_groups[tgt]
            cur = next((g.weight for g in v.groups if g.group == vg.index), 0.0)
            vg.add([v.index], cur + moved, "REPLACE")

def main():
    a = sys.argv[sys.argv.index("--") + 1:]
    ap = argparse.ArgumentParser(); ap.add_argument("--char"); ap.add_argument("--type")
    ap.add_argument("--blend"); ap.add_argument("--out"); p = ap.parse_args(a)
    out = Path(p.out)
    bpy.ops.wm.open_mainfile(filepath=p.blend)
    mesh = next(o for o in bpy.data.objects if o.type == "MESH")
    arm = build(HUMANOID if p.type == "humanoid" else BALL, f"{p.char}_rig")
    bpy.ops.object.select_all(action="DESELECT"); mesh.select_set(True); arm.select_set(True)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.parent_set(type="ARMATURE_AUTO")
    clean_weights(mesh, arm, p.type)
    # medição de qualidade dos pesos
    me = mesh.data; n = len(me.vertices); wsum = np.zeros(n); maxinf = np.zeros(n, int)
    for i, v in enumerate(me.vertices):
        ws = [g.weight for g in v.groups if g.weight > 1e-4]; wsum[i] = sum(ws); maxinf[i] = len(ws)
    rep = {"character": p.char, "rig_type": p.type, "bones": [b.name for b in arm.data.bones],
           "vertex_groups": len(mesh.vertex_groups), "unweighted_vertices": int((wsum < 1e-4).sum()),
           "verts": n, "max_influences_per_vertex": int(maxinf.max()), "mean_influences": round(float(maxinf.mean()), 2)}
    bpy.ops.wm.save_as_mainfile(filepath=str(out / f"{p.char}_rigged.blend"))
    (out / "rig_report.json").write_text(json.dumps(rep, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("RIG_DONE", json.dumps(rep, ensure_ascii=False))
main()
