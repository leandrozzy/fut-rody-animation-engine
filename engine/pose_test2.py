"""Pose de teste v2: descobre automaticamente o sinal/eixo de rotação de cada osso e renderiza poses extremas.
blender -b -noaudio --python engine/pose_test2.py -- --blend X_rigged.blend --out DIR"""
import argparse, math, sys
from pathlib import Path
import bpy
from mathutils import Euler
a = sys.argv[sys.argv.index("--") + 1:]
ap = argparse.ArgumentParser(); ap.add_argument("--blend"); ap.add_argument("--out"); p = ap.parse_args(a)
bpy.ops.wm.open_mainfile(filepath=p.blend)
rig = next(o for o in bpy.data.objects if o.type == "ARMATURE"); sc = bpy.context.scene
for b in rig.pose.bones: b.rotation_mode = "XYZ"
def tail(bn):
    b = rig.pose.bones[bn]; return (rig.matrix_world @ b.tail).copy()
def reset():
    for b in rig.pose.bones: b.rotation_euler = (0, 0, 0)
    bpy.context.view_layer.update()
def pick(bone, probe_bone, deg, score):
    """escolhe (eixo, sinal) que maximiza score(tail(probe_bone)) ao girar `bone` por deg"""
    best = None
    for ax in range(3):
        for sg in (1, -1):
            reset(); e = [0, 0, 0]; e[ax] = math.radians(deg * sg); rig.pose.bones[bone].rotation_euler = Euler(e)
            bpy.context.view_layer.update(); s = score(tail(probe_bone))
            if best is None or s > best[0]: best = (s, ax, sg)
    return best[1], best[2]
def rot(bone, ax, sg, deg):
    e = list(rig.pose.bones[bone].rotation_euler); e[ax] = math.radians(deg * sg); rig.pose.bones[bone].rotation_euler = Euler(e)
has_arm = "upper_arm.L" in rig.pose.bones
ax_down = {s: pick(f"upper_arm.{s}", f"hand.{s}", 60, lambda t: -t.z) for s in "LR"} if has_arm else {}
if has_arm and "clavicle.L" not in rig.pose.bones: ax_down = {s: pick(f"upper_arm.{s}", f"hand.{s}", 60, lambda t: t.z) for s in "LR"}
ax_fwd = {s: pick(f"thigh.{s}", f"foot.{s}", 40, lambda t: -t.y) for s in "LR"}
ax_bend = {s: pick(f"shin.{s}", f"foot.{s}", 40, lambda t: t.y) for s in "LR"}   # joelho dobra levando o pé para trás
poses = {"T_rest": lambda: None}
HUMAN = "clavicle.L" in rig.pose.bones   # só humanoides/robô nascem em T-pose; bola nasce com braços para baixo
def a_pose():
    if not HUMAN: return
    for s in "LR": rot(f"upper_arm.{s}", *ax_down[s], 65)
def kick():
    a_pose(); rot("thigh.L", *ax_fwd["L"], 55); rot("shin.L", *ax_bend["L"], 35); rot("thigh.R", *ax_fwd["R"], -12)
def run():
    a_pose(); rot("thigh.L", *ax_fwd["L"], 40); rot("thigh.R", *ax_fwd["R"], -30); rot("shin.R", *ax_bend["R"], 70)
def arms_up():
    for s in "LR": rot(f"upper_arm.{s}", ax_down[s][0], (-1 if HUMAN else 1) * ax_down[s][1], 80)
if HUMAN: poses.update({"a_pose": a_pose, "kick_L": kick, "run": run, "arms_up": arms_up})
elif has_arm: poses.update({"kick_L": kick, "run": run, "arms_up": arms_up})
else: poses.update({"kick_L": kick, "run": run})
bpy.ops.object.light_add(type="SUN", location=(0, -5, 5)); l = bpy.context.active_object; l.data.energy = 3; l.rotation_euler = (math.radians(55), 0, math.radians(20))
bpy.ops.object.light_add(type="AREA", location=(0, -4, 2)); l2 = bpy.context.active_object; l2.data.energy = 300; l2.data.size = 5
sc.render.engine = "CYCLES"; sc.cycles.device = "CPU"; sc.cycles.samples = 12; sc.render.resolution_x = 420; sc.render.resolution_y = 520
sc.world = bpy.data.worlds.new("w"); sc.world.use_nodes = True; sc.world.node_tree.nodes["Background"].inputs[0].default_value = (.6, .6, .62, 1)
bpy.ops.object.empty_add(location=(0, 0, 0.95)); t = bpy.context.active_object
bpy.ops.object.camera_add(location=(2.2, -5.4, 1.4)); cam = bpy.context.active_object; cam.data.lens = 40; sc.camera = cam
c = cam.constraints.new("TRACK_TO"); c.target = t; c.track_axis = "TRACK_NEGATIVE_Z"; c.up_axis = "UP_Y"
for name, fn in poses.items():
    reset(); fn(); bpy.context.view_layer.update()
    sc.render.filepath = str(Path(p.out) / f"pose_{name}.png"); bpy.ops.render.render(write_still=True)
print("POSE_DONE", list(poses))
