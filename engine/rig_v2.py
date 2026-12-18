"""Rig automático para modelos em T-pose (v2). Detecta articulações pela geometria de cada modelo.

blender -b -noaudio --python engine/rig_v2.py -- --char rody --type humanoid --blend models/rody/v2/rody_prep.blend --out models/rody/v2
Convenção: personagem olha para -Y; esquerda do personagem = +X (.L). Nunca espelhar.
"""
import argparse, json, sys
from pathlib import Path
import bpy, numpy as np
from mathutils import Vector

def verts(ob):
    me = ob.data; co = np.empty(len(me.vertices) * 3); me.vertices.foreach_get("co", co); return co.reshape(-1, 3)

def landmarks_humanoid(co):
    H = co[:, 2].max(); xmax = np.abs(co[:, 0]).max()
    tips = np.abs(co[:, 0]) > 0.88 * xmax
    za = float(co[tips, 2].mean()); ya = float(co[tips, 1].mean())
    m = (co[:, 2] > za - 0.20 * H) & (co[:, 2] < za - 0.10 * H) & (np.abs(co[:, 0]) < 0.6 * xmax)
    wt = float(np.abs(co[m, 0]).max())
    sx = 0.85 * wt; ex = sx + 0.45 * (xmax - sx); wx = sx + 0.80 * (xmax - sx)
    # virilha: menor z em que as pernas deixam de estar separadas
    crotch = None
    for z in np.linspace(0.05 * H, 0.65 * H, 80):
        s = np.abs(co[:, 2] - z) < 0.01 * H
        if s.sum() < 5: continue
        xs = np.sort(co[s, 0]); gap = np.diff(xs).max() if len(xs) > 1 else 0
        mid_gap = (xs[xs < 0].max() if (xs < 0).any() else 0, xs[xs > 0].min() if (xs > 0).any() else 0)
        sep = (mid_gap[1] - mid_gap[0]) > 0.012 * H
        if not sep: crotch = z; break
    crotch = crotch or 0.45 * H
    low = co[:, 2] < crotch - 0.04 * H
    lx = float(co[low & (co[:, 0] > 0) & (co[:, 2] > 0.2 * H), 0].mean())
    hip_z = crotch + 0.03 * H; ank_z = 0.075 * H; knee_z = (hip_z + ank_z) / 2 + 0.01 * H
    foot = co[:, 2] < 0.08 * H; ytoe = float(co[foot, 1].min()); yheel = float(co[foot, 1].max())
    neck_z = za + 0.035 * H
    return dict(H=H, za=za, ya=ya, wt=wt, sx=sx, ex=ex, wx=wx, xmax=xmax, crotch=crotch, lx=lx, hip_z=hip_z,
                knee_z=knee_z, ank_z=ank_z, ytoe=ytoe, yheel=yheel, neck_z=neck_z)

def humanoid_spec(L):
    H = L["H"]; ya = L["ya"]; hx = L["lx"]
    return [
     ("root", None, (0,0,0), (0,0,0.05*H)),
     ("pelvis", "root", (0,0,L["hip_z"]), (0,0,L["hip_z"]+0.12*H)),
     ("spine", "pelvis", (0,0,L["hip_z"]+0.12*H), (0,0,(L["hip_z"]+L["neck_z"])/2+0.04*H)),
     ("chest", "spine", (0,0,(L["hip_z"]+L["neck_z"])/2+0.04*H), (0,0,L["neck_z"])),
     ("neck", "chest", (0,0,L["neck_z"]), (0,0,L["neck_z"]+0.05*H)),
     ("head", "neck", (0,0,L["neck_z"]+0.05*H), (0,0,H)),
     ("clavicle{S}", "chest", (0.1*L["wt"],0,L["neck_z"]-0.02*H), (L["sx"],ya,L["za"])),
     ("upper_arm{S}", "clavicle{S}", (L["sx"],ya,L["za"]), (L["ex"],ya,L["za"])),
     ("forearm{S}", "upper_arm{S}", (L["ex"],ya,L["za"]), (L["wx"],ya,L["za"])),
     ("hand{S}", "forearm{S}", (L["wx"],ya,L["za"]), (L["xmax"],ya,L["za"])),
     ("thigh{S}", "pelvis", (hx,0,L["hip_z"]), (hx,0.01,L["knee_z"])),
     ("shin{S}", "thigh{S}", (hx,0.01,L["knee_z"]), (hx,0,L["ank_z"])),
     ("foot{S}", "shin{S}", (hx,0,L["ank_z"]), (hx,L["ytoe"]*0.85,0.03*H)),
    ]

def landmarks_ball(co):
    H = co[:, 2].max(); ys = {}
    best = (0, 0)
    for z in np.linspace(0.3 * H, 0.95 * H, 60):
        s = np.abs(co[:, 2] - z) < 0.01 * H
        if s.sum() > 20:
            r = (co[s, 1].max() - co[s, 1].min()) / 2
            if r > best[0]: best = (r, z)
    R, zc = best
    low = (co[:, 2] < zc - R + 0.05 * H)
    lx = float(co[low & (co[:, 0] > 0) & (co[:, 2] > 0.1 * H), 0].mean()) if (low & (co[:, 0] > 0)).any() else 0.22
    foot = co[:, 2] < 0.1 * H
    arm = (np.abs(co[:, 0]) > R * 0.98)
    ax = float(np.abs(co[arm, 0]).mean()); az_hi = float(co[arm, 2].max()); az_lo = float(co[arm, 2].min())
    return dict(H=H, R=R, zc=zc, lx=lx, ytoe=float(co[foot, 1].min()), ax=ax, az_hi=az_hi, az_lo=az_lo, ball_bottom=zc - R)

def ball_spec(L):
    H, R, zc, hx = L["H"], L["R"], L["zc"], L["lx"]
    bb = L["ball_bottom"]; ax = L["ax"]
    return [
     ("root", None, (0,0,0), (0,0,0.05*H)),
     ("body", "root", (0,0,bb), (0,0,H*0.97)),
     ("upper_arm{S}", "body", (R*0.95,0,zc-0.1*R), (ax,0,(zc-0.1*R+L["az_lo"])/2+0.05*H)),
     ("forearm{S}", "upper_arm{S}", (ax,0,(zc-0.1*R+L["az_lo"])/2+0.05*H), (ax*0.97,0,L["az_lo"]+0.15*H)),
     ("hand{S}", "forearm{S}", (ax*0.97,0,L["az_lo"]+0.15*H), (ax*0.95,0,L["az_lo"])),
     ("thigh{S}", "root", (hx,0,bb), (hx,0,bb-0.5*bb)),
     ("shin{S}", "thigh{S}", (hx,0,bb-0.5*bb), (hx,0,0.09*H)),
     ("foot{S}", "shin{S}", (hx,0,0.09*H), (hx,L["ytoe"]*0.8,0.03*H)),
    ]
SIDED = lambda n: "{S}" in n

def build(spec, name):
    arm = bpy.data.armatures.new(name); ob = bpy.data.objects.new(name, arm)
    bpy.context.collection.objects.link(ob); bpy.context.view_layer.objects.active = ob
    bpy.ops.object.mode_set(mode="EDIT")
    for (n, par, h, t) in spec:
        for s, suf in (((1, ".L"), (-1, ".R")) if SIDED(n) else ((1, ""),)):
            f = lambda v: Vector((v[0] * s, v[1], v[2]))
            bn = arm.edit_bones.new(n.replace("{S}", suf)); bn.head, bn.tail = f(h), f(t)
            if par: bn.parent = arm.edit_bones[par.replace("{S}", suf if SIDED(par) else "")]
    bpy.ops.object.mode_set(mode="OBJECT"); return ob

def keep_body_inside_sphere(mesh, L):
    """Vértices dentro da esfera do corpo pertencem 100% ao osso 'body' (a bola não deforma com braços/pernas)."""
    R, zc = L["R"], L["zc"]; body = mesh.vertex_groups["body"]
    limbs = [vg for vg in mesh.vertex_groups if vg.name.startswith(("upper_arm", "forearm", "hand", "thigh", "shin", "foot"))]
    sm = lambda t: min(max(t, 0.0), 1.0) ** 2 * (3 - 2 * min(max(t, 0.0), 1.0))
    for v in mesh.data.vertices:
        d = (v.co.x ** 2 + v.co.y ** 2 + (v.co.z - zc) ** 2) ** 0.5
        keep = sm((d - R * 0.97) / (R * 0.08))      # 0 dentro da esfera, 1 fora
        if keep >= 0.999: continue
        moved = 0.0
        for g in v.groups:
            vg = mesh.vertex_groups[g.group]
            if vg in limbs:
                moved += g.weight * (1 - keep); vg.add([v.index], g.weight * keep, "REPLACE")
        if moved > 0:
            cur = next((g.weight for g in v.groups if g.group == body.index), 0.0); body.add([v.index], cur + moved, "REPLACE")

def main():
    a = sys.argv[sys.argv.index("--") + 1:]
    ap = argparse.ArgumentParser(); ap.add_argument("--char"); ap.add_argument("--type"); ap.add_argument("--blend"); ap.add_argument("--out"); p = ap.parse_args(a)
    bpy.ops.wm.open_mainfile(filepath=p.blend)
    mesh = next(o for o in bpy.data.objects if o.type == "MESH"); co = verts(mesh)
    L = landmarks_humanoid(co) if p.type == "humanoid" else landmarks_ball(co)
    arm = build(humanoid_spec(L) if p.type == "humanoid" else ball_spec(L), f"{p.char}_rig")
    bpy.ops.object.select_all(action="DESELECT"); mesh.select_set(True); arm.select_set(True)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.parent_set(type="ARMATURE_AUTO")
    if p.type == "ball":
        keep_body_inside_sphere(mesh, L)
    me = mesh.data; n = len(me.vertices); wsum = np.zeros(n)
    for i, v in enumerate(me.vertices): wsum[i] = sum(g.weight for g in v.groups)
    rep = {"character": p.char, "rig_type": p.type, "landmarks": {k: round(float(v), 4) for k, v in L.items()},
           "bones": len(arm.data.bones), "unweighted_vertices": int((wsum < 1e-4).sum()), "verts": n}
    bpy.ops.wm.save_as_mainfile(filepath=str(Path(p.out) / f"{p.char}_rigged.blend"))
    (Path(p.out) / "rig_report.json").write_text(json.dumps(rep, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("RIG_DONE", json.dumps(rep))
main()
