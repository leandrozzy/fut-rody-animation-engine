"""Pose de teste: aplica poses extremas ao rig e renderiza para inspeção visual da deformação.
blender -b -noaudio --python engine/pose_test.py -- --blend models/rody/rody_rigged.blend --out DIR --type humanoid"""
import argparse, math, sys
from pathlib import Path
import bpy
a = sys.argv[sys.argv.index("--") + 1:]
ap = argparse.ArgumentParser(); ap.add_argument("--blend"); ap.add_argument("--out"); ap.add_argument("--type"); p = ap.parse_args(a)
bpy.ops.wm.open_mainfile(filepath=p.blend)
rig = next(o for o in bpy.data.objects if o.type == "ARMATURE"); sc = bpy.context.scene
for b in rig.pose.bones: b.rotation_mode = "XYZ"
def R(name, x=0, y=0, z=0):
    b = rig.pose.bones[name]; b.rotation_euler = (math.radians(x), math.radians(y), math.radians(z))
bpy.ops.object.light_add(type="SUN", location=(0, -5, 5)); l = bpy.context.active_object; l.data.energy = 3; l.rotation_euler = (math.radians(55), 0, math.radians(20))
bpy.ops.object.light_add(type="AREA", location=(0, -4, 2)); l2 = bpy.context.active_object; l2.data.energy = 300; l2.data.size = 5
sc.render.engine = "CYCLES"; sc.cycles.device = "CPU"; sc.cycles.samples = 24; sc.render.resolution_x = 520; sc.render.resolution_y = 800
sc.world = bpy.data.worlds.new("w"); sc.world.use_nodes = True; sc.world.node_tree.nodes["Background"].inputs[0].default_value = (.6, .6, .62, 1)
bpy.ops.object.empty_add(location=(0, 0, 0.95)); t = bpy.context.active_object
bpy.ops.object.camera_add(location=(2.5, -5.0, 1.2)); cam = bpy.context.active_object; cam.data.lens = 55; sc.camera = cam
c = cam.constraints.new("TRACK_TO"); c.target = t; c.track_axis = "TRACK_NEGATIVE_Z"; c.up_axis = "UP_Y"
poses = {
 "rest": {},
 "kick_L": {"thigh.L": (-55, 0, 0), "shin.L": (60, 0, 0), "thigh.R": (10, 0, 0)},
 "run_swing": {"upper_arm.L": (-40, 0, 0), "upper_arm.R": (40, 0, 0), "forearm.L": (-35, 0, 0), "forearm.R": (-35, 0, 0), "thigh.L": (-35, 0, 0), "thigh.R": (30, 0, 0)},
 "arms_out_40": {"upper_arm.L": (0, 0, -40), "upper_arm.R": (0, 0, 40)},
 "arms_up": {"upper_arm.L": (0, 0, -140), "upper_arm.R": (0, 0, 140), "forearm.L": (0, 0, -20), "forearm.R": (0, 0, 20)},
}
for name, d in poses.items():
    for b in rig.pose.bones: b.rotation_euler = (0, 0, 0)
    for k, v in d.items(): R(k, *v)
    bpy.context.view_layer.update(); sc.render.filepath = str(Path(p.out) / f"pose_{name}.png"); bpy.ops.render.render(write_still=True)
print("POSE_DONE")
