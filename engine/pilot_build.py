"""Motor de episódio (Blender headless): plano JSON -> cena 3D animada -> validação -> render.

blender -b -noaudio --python engine/pilot_build.py -- --plan episodes/ep001_piloto/plan.json --out out \
        [--audio out/audio/dialogue.json] [--render A-B] [--samples 24] [--scale 100] [--report-only]

Passos: 1) carrega personagens rigados (rig_v2); 2) anima corrida/chute/comemoração por osso, respeitando a
perna dominante (cadastro; override provisório declarado no plano); 3) calcula a bola por física (gravidade,
quique, atrito, rolagem) a partir da ponta do osso do pé no quadro do chute; 4) valida; 5) renderiza (Cycles).
Nada aqui espelha personagens (escala sempre positiva).
"""
import argparse, json, math, sys, time
from pathlib import Path
import bpy, bmesh
import numpy as np
from mathutils import Vector, Euler, Quaternion, Matrix

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
from guards import assert_no_mirror, require_dominant_leg  # noqa: E402

G = 9.81


def parse():
    a = sys.argv[sys.argv.index("--") + 1:]
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan", required=True); ap.add_argument("--out", required=True)
    ap.add_argument("--audio"); ap.add_argument("--render"); ap.add_argument("--samples", type=int, default=24)
    ap.add_argument("--scale", type=int, default=100); ap.add_argument("--report-only", action="store_true")
    ap.add_argument("--save-blend", action="store_true")
    return ap.parse_args(a)


sm = lambda t: (lambda x: x * x * (3 - 2 * x))(min(max(t, 0.0), 1.0))


def hermite_path(pts, t):
    """pts: [(t,x,y)...] -> posição suavizada (Catmull-Rom não uniforme) e velocidade."""
    pts = np.array(pts, float)
    t = min(max(t, pts[0, 0]), pts[-1, 0])
    i = max(0, min(len(pts) - 2, np.searchsorted(pts[:, 0], t, side="right") - 1))
    def tan(k):
        if k == 0 or k == len(pts) - 1: return np.zeros(2)
        return (pts[k + 1, 1:] - pts[k - 1, 1:]) / (pts[k + 1, 0] - pts[k - 1, 0])
    t0, t1 = pts[i, 0], pts[i + 1, 0]; h = t1 - t0; u = (t - t0) / h
    p0, p1, m0, m1 = pts[i, 1:], pts[i + 1, 1:], tan(i) * h, tan(i + 1) * h
    h00, h10, h01, h11 = 2*u**3 - 3*u**2 + 1, u**3 - 2*u**2 + u, -2*u**3 + 3*u**2, u**3 - u**2
    pos = h00 * p0 + h10 * m0 + h01 * p1 + h11 * m1
    d00, d10, d01, d11 = 6*u**2 - 6*u, 3*u**2 - 4*u + 1, -6*u**2 + 6*u, 3*u**2 - 2*u
    vel = (d00 * p0 + d10 * m0 + d01 * p1 + d11 * m1) / h
    return pos, vel


# ------------------------------------------------------------------ cena
def mat(name, color, rough=0.6, metal=0.0):
    m = bpy.data.materials.new(name); m.use_nodes = True; b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*color, 1); b.inputs["Roughness"].default_value = rough; b.inputs["Metallic"].default_value = metal
    return m


def add_box(name, loc, size, m):
    bpy.ops.mesh.primitive_cube_add(location=loc); o = bpy.context.active_object; o.name = name
    o.scale = (size[0] / 2, size[1] / 2, size[2] / 2); bpy.ops.object.transform_apply(scale=True); o.data.materials.append(m); return o


def build_environment(plan):
    sc = bpy.context.scene
    # céu
    w = bpy.data.worlds.new("sky"); sc.world = w; w.use_nodes = True; nt = w.node_tree
    for n in list(nt.nodes):
        if n.type != "OUTPUT_WORLD": nt.nodes.remove(n)
    sky = nt.nodes.new("ShaderNodeTexSky"); sky.sky_type = "NISHITA"; sky.sun_elevation = math.radians(38); sky.sun_rotation = math.radians(40)
    sky.sun_size = math.radians(1.2); sky.altitude = 0; sky.air_density = 1.0; sky.dust_density = 0.6
    bg = nt.nodes.new("ShaderNodeBackground"); bg.inputs["Strength"].default_value = 0.45
    nt.links.new(sky.outputs["Color"], bg.inputs["Color"]); nt.links.new(bg.outputs["Background"], nt.nodes["World Output"].inputs["Surface"])
    # gramado com listras de corte
    bpy.ops.mesh.primitive_plane_add(size=1, location=(0, 0, 0)); g = bpy.context.active_object; g.name = "gramado"; g.scale = (90, 60, 1)
    bpy.ops.object.transform_apply(scale=True)
    gm = bpy.data.materials.new("grama"); gm.use_nodes = True; t = gm.node_tree; b = t.nodes["Principled BSDF"]
    tc = t.nodes.new("ShaderNodeTexCoord"); wv = t.nodes.new("ShaderNodeTexWave"); wv.wave_type = "BANDS"; wv.bands_direction = "X"
    wv.inputs["Scale"].default_value = 0.33; wv.inputs["Distortion"].default_value = 0.0
    ramp = t.nodes.new("ShaderNodeValToRGB"); ramp.color_ramp.interpolation = "CONSTANT"
    ramp.color_ramp.elements[0].color = (0.10, 0.36, 0.08, 1); ramp.color_ramp.elements[1].position = 0.5; ramp.color_ramp.elements[1].color = (0.14, 0.45, 0.10, 1)
    nz = t.nodes.new("ShaderNodeTexNoise"); nz.inputs["Scale"].default_value = 90; nz.inputs["Detail"].default_value = 6
    bump = t.nodes.new("ShaderNodeBump"); bump.inputs["Strength"].default_value = 0.25
    t.links.new(tc.outputs["Object"], wv.inputs["Vector"]); t.links.new(wv.outputs["Fac"], ramp.inputs["Fac"]); t.links.new(ramp.outputs["Color"], b.inputs["Base Color"])
    t.links.new(tc.outputs["Object"], nz.inputs["Vector"]); t.links.new(nz.outputs["Fac"], bump.inputs["Height"]); t.links.new(bump.outputs["Normal"], b.inputs["Normal"])
    b.inputs["Roughness"].default_value = 0.9; g.data.materials.append(gm)
    white = mat("linha", (0.95, 0.95, 0.95), 0.8)
    L = lambda n, loc, sz: add_box(n, (loc[0], loc[1], 0.004), (sz[0], sz[1], 0.006), white)
    gx = plan["pitch"]["goal_x"]
    L("lat1", (0, 9, 0), (30, 0.12)); L("lat2", (0, -9, 0), (30, 0.12)); L("fundo", (gx, 0, 0), (0.12, 18.1)); L("fundo2", (-14.9, 0, 0), (0.12, 18.1)); L("meio", (0, 0, 0), (0.12, 18))
    L("area_f", (gx - 4.5, 0, 0), (0.12, 10)); L("area_a", (gx - 2.25, 5, 0), (4.5, 0.12)); L("area_b", (gx - 2.25, -5, 0), (4.5, 0.12))
    bm = bmesh.new(); bmesh.ops.create_circle(bm, cap_ends=False, radius=2.5, segments=64)
    me = bpy.data.meshes.new("circ"); bm.to_mesh(me); bm.free(); co = bpy.data.objects.new("circulo", me); sc.collection.objects.link(co)
    co.modifiers.new("w", "WIREFRAME").thickness = 0.12; co.data.materials.append(white); co.location.z = 0.005
    # gol (caixa) com rede em malha real
    hw, gh, gd = plan["pitch"]["goal_width"] / 2, plan["pitch"]["goal_height"], plan["pitch"]["goal_depth"]
    metal = mat("trave", (0.96, 0.96, 0.96), 0.3, 0.2)
    def cyl(name, a, b, r=0.055):
        a, b = Vector(a), Vector(b); bpy.ops.mesh.primitive_cylinder_add(radius=r, depth=(b - a).length, location=(a + b) / 2)
        o = bpy.context.active_object; o.name = name; o.rotation_euler = (b - a).to_track_quat("Z", "Y").to_euler(); o.data.materials.append(metal); return o
    cyl("trave_e", (gx, -hw, 0), (gx, -hw, gh)); cyl("trave_d", (gx, hw, 0), (gx, hw, gh)); cyl("barra", (gx, -hw, gh), (gx, hw, gh))
    cyl("tr_e", (gx + gd, -hw, 0), (gx + gd, -hw, gh), 0.03); cyl("tr_d", (gx + gd, hw, 0), (gx + gd, hw, gh), 0.03)
    for s in (-1, 1): cyl(f"top{s}", (gx, s * hw, gh), (gx + gd, s * hw, gh), 0.03)
    cyl("top_t", (gx + gd, -hw, gh), (gx + gd, hw, gh), 0.03)
    netm = mat("rede", (0.97, 0.97, 0.97), 0.7)
    def net(name, center, size_u, size_v, rot, nu, nv):
        bm = bmesh.new(); bmesh.ops.create_grid(bm, x_segments=nu, y_segments=nv, size=0.5); me = bpy.data.meshes.new(name); bm.to_mesh(me); bm.free()
        o = bpy.data.objects.new(name, me); sc.collection.objects.link(o); o.scale = (size_u, size_v, 1); o.rotation_euler = rot; o.location = center
        bpy.context.view_layer.objects.active = o; o.select_set(True); bpy.ops.object.transform_apply(scale=True)
        wf = o.modifiers.new("w", "WIREFRAME"); wf.thickness = 0.012; o.data.materials.append(netm); return o
    net("rede_fundo", (gx + gd, 0, gh / 2), 2 * hw, gh, (0, math.pi / 2, 0), 16, 8)
    net("rede_topo", (gx + gd / 2, 0, gh), gd, 2 * hw, (0, 0, math.pi / 2), 7, 16)
    for s in (-1, 1): net(f"rede_lado{s}", (gx + gd / 2, s * hw, gh / 2), gd, gh, (math.pi / 2, 0, 0), 7, 8)
    # placas, árvores (sem marcas reais)
    cols = [(0.9, 0.2, 0.15), (0.15, 0.4, 0.85), (0.95, 0.75, 0.1), (0.2, 0.7, 0.35)]
    for i, x in enumerate(np.arange(-14, 15, 2.4)):
        for s in (-1, 1): add_box(f"placa{i}_{s}", (x, s * 10.2, 0.45), (2.3, 0.1, 0.9), mat(f"pl{i}{s}", cols[(i + (s > 0)) % 4], 0.5))
    tm, lm = mat("tronco", (0.3, 0.2, 0.1)), mat("copa", (0.08, 0.35, 0.1), 0.9)
    rng = np.random.default_rng(7)
    for i in range(26):
        x, y = rng.uniform(-30, 32), rng.choice([-1, 1]) * rng.uniform(15, 26)
        bpy.ops.mesh.primitive_cylinder_add(radius=0.3, depth=2.2, location=(x, y, 1.1)); bpy.context.active_object.data.materials.append(tm)
        bpy.ops.mesh.primitive_ico_sphere_add(radius=rng.uniform(1.8, 2.8), subdivisions=2, location=(x, y, 3.8)); bpy.context.active_object.data.materials.append(lm)
    bpy.ops.object.shade_smooth()


def build_ball(r):
    bm = bmesh.new(); bmesh.ops.create_icosphere(bm, subdivisions=2, radius=r)
    phi = (1 + 5 ** 0.5) / 2
    V = np.array([(0, 1, phi), (0, -1, phi), (0, 1, -phi), (0, -1, -phi), (1, phi, 0), (-1, phi, 0), (1, -phi, 0), (-1, -phi, 0), (phi, 0, 1), (-phi, 0, 1), (phi, 0, -1), (-phi, 0, -1)], float)
    V /= np.linalg.norm(V, axis=1)[:, None]
    for f in bm.faces:
        c = np.array(f.calc_center_median()); c /= np.linalg.norm(c); f.material_index = 1 if (V @ c).max() > 0.885 else 0
    me = bpy.data.meshes.new("bola"); bm.to_mesh(me); bm.free(); o = bpy.data.objects.new("bola", me); bpy.context.scene.collection.objects.link(o)
    o.data.materials.append(mat("bola_branca", (0.93, 0.93, 0.93), 0.35)); o.data.materials.append(mat("bola_preta", (0.02, 0.02, 0.02), 0.35))
    for p in o.data.polygons: p.use_smooth = True
    o.rotation_mode = "QUATERNION"; return o


# ------------------------------------------------------------------ personagens
class Actor:
    def __init__(self, cid, spec, leg):
        self.id, self.spec, self.leg = cid, spec, leg
        with bpy.data.libraries.load(str(ROOT / spec["model"]), link=False) as (src, dst):
            dst.objects = list(src.objects)
        for o in dst.objects: bpy.context.scene.collection.objects.link(o)
        self.rig = next(o for o in dst.objects if o.type == "ARMATURE"); self.mesh = next(o for o in dst.objects if o.type == "MESH")
        self.rig.name = f"{cid}_rig"; self.mesh.name = f"{cid}_body"
        H = max(v.co.z for v in self.mesh.data.vertices); self.k = spec["height_m"] / H
        self.rig.scale = (self.k, self.k, self.k); self.rig.rotation_mode = "XYZ"
        assert_no_mirror([self.rig, self.mesh])
        self.human = "clavicle.L" in self.rig.pose.bones
        for b in self.rig.pose.bones: b.rotation_mode = "XYZ"; b.rotation_euler = (0, 0, 0)
        self.amap = {}; self.calibrate()

    def head(self, name):
        dg = bpy.context.evaluated_depsgraph_get(); r = self.rig.evaluated_get(dg)
        return r.matrix_world @ r.pose.bones[name].head
    def surface_gap(self, name, center, radius):
        """Distância real da SUPERFÍCIE da bola ao segmento do osso do pé (m); 0 = tocando."""
        a, b, c = np.array(self.head(name)), np.array(self.tail(name)), np.array(center); ab = b - a
        t = float(np.clip(np.dot(c - a, ab) / max(np.dot(ab, ab), 1e-9), 0, 1)); return max(0.0, float(np.linalg.norm(c - (a + t * ab))) - radius)
    def tail(self, name):
        dg = bpy.context.evaluated_depsgraph_get(); r = self.rig.evaluated_get(dg)
        return r.matrix_world @ r.pose.bones[name].tail

    def apply(self, rots):
        for b in self.rig.pose.bones: b.rotation_euler = rots.get(b.name, (0, 0, 0))
        bpy.context.view_layer.update()

    def probe(self, bone, probe, score, base, deg=35):
        best = None
        for ax in range(3):
            for sg in (1, -1):
                r = dict(base); e = list(r.get(bone, (0, 0, 0))); e[ax] += math.radians(deg * sg); r[bone] = tuple(e)
                self.apply(r); s = score(self.tail(probe))
                if best is None or s > best[0]: best = (s, ax, sg)
        return best[1], best[2]

    def calibrate(self):
        fwd, up = (lambda t: -t.y), (lambda t: t.z)
        m = self.amap
        for s in "LR":
            if self.human:
                m[f"arm_down.{s}"] = self.probe(f"upper_arm.{s}", f"hand.{s}", lambda t: -t.z, {}, 60)
            else:
                m[f"arm_up.{s}"] = self.probe(f"upper_arm.{s}", f"hand.{s}", up, {}, 40)
        self.base = {}
        if self.human:
            for s in "LR":
                ax, sg = m[f"arm_down.{s}"]; e = [0, 0, 0]; e[ax] = math.radians(68 * sg); self.base[f"upper_arm.{s}"] = tuple(e)
        for s in "LR":
            m[f"thigh.{s}"] = self.probe(f"thigh.{s}", f"foot.{s}", fwd, {}, 35)
            m[f"shin.{s}"] = self.probe(f"shin.{s}", f"foot.{s}", lambda t: t.y, {}, 35)
            m[f"arm.{s}"] = self.probe(f"upper_arm.{s}", f"hand.{s}", fwd, self.base, 35)
            if self.human:
                m[f"fore.{s}"] = self.probe(f"forearm.{s}", f"hand.{s}", fwd, self.base, 35)
                m[f"arm_up.{s}"] = self.probe(f"upper_arm.{s}", f"hand.{s}", up, self.base, 35)
        lean_bone = "spine" if self.human else "body"
        m["lean"] = self.probe(lean_bone, "head" if self.human else "body", fwd, {}, 12); self.lean_bone = lean_bone
        if self.human: m["nod"] = self.probe("head", "head", fwd, {}, 10)
        self.apply({})

    # --- composição de rotações
    def rot(self, d, bone, key, ang):
        ax, sg = self.amap[key]; e = list(d.get(bone, self.base.get(bone, (0, 0, 0)))); e[ax] += math.radians(ang) * sg; d[bone] = tuple(e)

    def pose(self, st):
        d = {k: v for k, v in self.base.items()}
        amp, ph = st["amp"], st["phase"]
        kick = st.get("kick")  # (u_seconds, leg 'L'/'R') ou None
        for s, off in (("L", 0.0), ("R", math.pi)):
            sw = math.sin(ph + off); th = 38 * amp * sw; bend = 62 * amp * max(0.0, math.cos(ph + off))
            if kick and kick[1] == s:
                th, bend = kick_leg(kick[0], th, bend)
            elif kick:
                w = kick_w(kick[0]); th = th * (1 - w) + 8 * w; bend = bend * (1 - w) + 14 * w
            self.rot(d, f"thigh.{s}", f"thigh.{s}", th); self.rot(d, f"shin.{s}", f"shin.{s}", bend)
            a = -30 * amp * sw
            if kick and kick[1] != s: a += 28 * kick_w(kick[0]) * 0
            if self.human: self.rot(d, f"forearm.{s}", f"fore.{s}", 18 + 20 * amp)
            c = st.get("cel", 0.0)
            if c > 0:
                if self.human:
                    ax, sg = self.amap[f"arm_up.{s}"]; e = list(self.base[f"upper_arm.{s}"]); e[ax] += math.radians(150 * c * (1 + 0.08 * math.sin(st["t"] * 14))) * sg; d[f"upper_arm.{s}"] = tuple(e)
                else:
                    self.rot(d, f"upper_arm.{s}", f"arm_up.{s}", 55 * c * (1 + 0.1 * math.sin(st["t"] * 14)))
            else:
                self.rot(d, f"upper_arm.{s}", f"arm.{s}", a)
        self.rot(d, self.lean_bone, "lean", 9 * amp)
        if self.human and st.get("talk", 0) > 0: self.rot(d, "head", "nod", 7 * st["talk"])
        return d


def kick_w(u): return sm((u + 0.45) / 0.3) * (1 - sm((u - 0.35) / 0.3))


def kick_leg(u, th, bend):
    w = kick_w(u)
    if u < -0.30: t, b = th, bend
    elif u < -0.08: k = sm((u + 0.30) / 0.22); t, b = -38 * k, 72 * k
    elif u < 0.0: k = sm((u + 0.08) / 0.08); t, b = -38 + 103 * k, 72 - 62 * k
    elif u < 0.25: k = sm(u / 0.25); t, b = 65 + 22 * k, 10 + 10 * k
    else: k = sm((u - 0.25) / 0.35); t, b = (87 + (th - 87) * k, 20 + (bend - 20) * k)
    return t * w + th * (1 - w) if u < -0.30 or u > 0.55 else t, b if not (u < -0.30 or u > 0.55) else bend


# ------------------------------------------------------------------ bola
class BallSim:
    def __init__(self, r, fps): self.r, self.fps = r, fps

    def roll_quat(self, q, v, dt):
        sp = np.hypot(v[0], v[1])
        if sp < 1e-6: return q
        axis = Vector((-v[1], v[0], 0)).normalized(); return Quaternion(axis, sp * dt / self.r) @ q

    def flight(self, p, v, q, T, frames, net=None, decel=1.2, gx=None):
        """integra por T segundos; devolve lista (pos,q) em cada quadro de 1/fps e estado final."""
        dt, out, t = 1 / 240.0, [], 0.0; every = 240 // self.fps; steps = frames * every
        p, v = np.array(p, float), np.array(v, float)
        for s in range(steps):
            v[2] -= G * dt; p += v * dt
            grounded = False
            if p[2] <= self.r:
                p[2] = self.r
                if v[2] < -0.5: v[2] = -v[2] * 0.52; v[:2] *= 0.93
                else: v[2] = 0.0; grounded = True
            if grounded:
                sp = np.hypot(v[0], v[1]); nsp = max(0.0, sp - decel * dt); v[:2] = v[:2] * (nsp / sp) if sp > 1e-9 else 0
            if net:  # dentro da rede: arrasto forte e parede de fundo
                if p[0] > net["x0"]: v *= (1 - 5.0 * dt);
                if p[0] > net["x1"] - self.r: p[0] = net["x1"] - self.r; v[0] = -abs(v[0]) * 0.15
                if abs(p[1]) > net["hw"] - self.r and p[0] > net["x0"]: p[1] = np.sign(p[1]) * (net["hw"] - self.r); v[1] *= -0.15
            q = self.roll_quat(q, v, dt) if grounded else Quaternion((Vector((-v[1], v[0], 0.001)).normalized()), np.hypot(v[0], v[1]) * dt / self.r * 0.5) @ q
            if (s + 1) % every == 0: out.append((p.copy(), q.copy()))
        return out, p, v, q


# ------------------------------------------------------------------ principal
def main():
    a = parse(); plan = json.loads(Path(a.plan).read_text(encoding="utf-8")); out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    fmt = plan["format"]; fps = fmt["fps"]; N = int(round(fmt["duration_s"] * fps)); sc = bpy.context.scene
    reg = json.loads((ROOT / "characters" / "characters.json").read_text(encoding="utf-8"))
    bpy.ops.wm.read_factory_settings(use_empty=True); sc = bpy.context.scene
    sc.render.fps = fps; sc.frame_start, sc.frame_end = 1, N
    build_environment(plan)
    r = plan["ball"]["radius_m"]; ball = build_ball(r)
    actors = {}
    for cid, spec in plan["characters"].items():
        leg = spec["dominant_leg"]
        if leg == "registry": leg = require_dominant_leg(reg, cid)
        else: print(f"AVISO: perna dominante de {cid} = {leg} (override do plano: {spec.get('dominant_leg_status')})")
        actors[cid] = Actor(cid, spec, "L" if leg == "left" else "R")
    t0 = time.perf_counter()
    path = plan["paths"]; frame_t = lambda f: (f - 1) / fps

    # --- estado cinemático por quadro
    state = {c: [] for c in actors}; phase = {c: 0.0 for c in actors}; yaw = {c: 0.0 for c in actors}
    kicks = [s for s in plan["ball_timeline"] if s["type"] in ("pass", "shot")]
    cel = {c["actor"]: (c["t0"], c["t1"]) for c in plan.get("celebrate", [])}
    lines = plan["dialogue"]; env = {}
    if a.audio and Path(a.audio).exists():
        for ln in json.loads(Path(a.audio).read_text())["lines"]: env[(ln["actor"], round(ln["t"], 3))] = (ln["env"], ln["duration"])
    for f in range(1, N + 1):
        t = frame_t(f)
        for c, ac in actors.items():
            pos, vel = hermite_path(path[c], t); sp = float(np.hypot(*vel))
            # direção alvo: movimento; parado -> olha para a bola/alvo
            if t >= cel.get(c, (1e9, 1e9))[0]: want = 0.0 if c == "rody" or True else 0.0   # comemoração: de frente para a câmera (-Y)
            elif sp > 0.35: want = math.atan2(vel[0], -vel[1])
            else: want = yaw[c]
            fw = next((w for w in plan.get("face", []) if w["actor"] == c and w["t0"] <= t < w["t1"]), None)
            if fw and t < cel.get(c, (1e9, 1e9))[0]:
                tp, _ = hermite_path(path[fw["target"]], t); want = math.atan2(tp[0] - pos[0], -(tp[1] - pos[1]))
            kk = next((k for k in kicks if k["actor"] == c and abs(t - k["t_kick"]) < 0.5), None)
            if kk and not fw and not (t >= cel.get(c, (1e9, 1e9))[0]): want = yaw[c]
            d = (want - yaw[c] + math.pi) % (2 * math.pi) - math.pi; yaw[c] += d * min(1.0, 0.25 if sp > 0.35 else 0.12)
            amp = min(sp / 2.2, 1.0)
            phase[c] += (sp / (1.9 * ac.k / 0.684)) * 2 * math.pi / fps if sp > 0.2 else 0.0   # ciclo ~1,9 m
            st = {"amp": amp, "phase": phase[c], "t": t, "pos": pos.copy(), "yaw": yaw[c], "sp": sp, "z": 0.0}
            k = next((k for k in kicks if k["actor"] == c and -0.5 < t - k["t_kick"] < 0.7), None)
            if k: st["kick"] = (t - k["t_kick"], ac.leg); st["amp"] *= 1 - kick_w(t - k["t_kick"]) * 0.9
            if c in cel and cel[c][0] <= t <= cel[c][1]:
                w = sm((t - cel[c][0]) / 0.3) * (1 - sm((t - cel[c][1] + 0.3) / 0.3)); st["cel"] = w; st["z"] = 0.28 * ac.k / 0.684 * max(0, math.sin(2 * math.pi * (t - cel[c][0]) * 1.3)) * w
            for ln in lines:
                if ln["actor"] == c:
                    e = env.get((c, round(ln["t"], 3)))
                    if e:
                        i = int((t - ln["t"]) * fps)
                        if 0 <= i < len(e[0]): st["talk"] = e[0][i]
                    elif ln["t"] <= t <= ln["t"] + 1.2: st["talk"] = 0.5 + 0.5 * math.sin(t * 22)
            state[c].append(st)
    # --- keyframes dos personagens
    for c, ac in actors.items():
        for f, st in enumerate(state[c], 1):
            sc.frame_set(f); ac.rig.location = (st["pos"][0], st["pos"][1], st["z"] + 0.012 * ac.k / 0.684 * abs(math.sin(st["phase"])) * st["amp"] * (3 if not ac.human else 1))
            ac.rig.rotation_euler = (0, 0, st["yaw"]); ac.rig.keyframe_insert("location", frame=f); ac.rig.keyframe_insert("rotation_euler", frame=f)
            d = ac.pose(st)
            for pb in ac.rig.pose.bones:
                pb.rotation_euler = d.get(pb.name, (0, 0, 0)); pb.keyframe_insert("rotation_euler", frame=f)
            if not ac.human and st.get("talk"):
                bs = ac.rig.pose.bones["body"]; s = 1 + 0.035 * st["talk"]; bs.scale = (s, s, s); bs.keyframe_insert("scale", frame=f)
            elif not ac.human:
                bs = ac.rig.pose.bones["body"]; bs.scale = (1, 1, 1); bs.keyframe_insert("scale", frame=f)
    # --- bola
    sim = BallSim(r, fps); P = np.zeros((N + 1, 3)); Q = [Quaternion()] * (N + 1); events = []; checks = {"kicks": [], "carry_min_dist": []}
    P[0] = (*plan["ball"]["start"], r)
    pos_p, vel_p, q = np.array(P[0]), np.zeros(3), Quaternion(); f = 1
    fwd_of = lambda c, fr: Vector((math.sin(state[c][fr - 1]["yaw"]), -math.cos(state[c][fr - 1]["yaw"]), 0))
    g = plan["pitch"]; net = {"x0": g["goal_x"], "x1": g["goal_x"] + g["goal_depth"], "hw": g["goal_width"] / 2}
    cur = np.array(P[0]); curq = Quaternion(); ball_track = {}
    segs = plan["ball_timeline"]; goal_frame = None
    def carry_pos(c, fr, lead_blend=1.0):
        st = state[c][fr - 1]; fw = fwd_of(c, fr); lead = (0.50 + 0.14 * math.sin(2 * st["phase"])) * actors[c].k / 0.684 ** 0.5
        p = np.array([st["pos"][0] + fw.x * lead, st["pos"][1] + fw.y * lead, r]); return p
    last_end = 1; prev = None
    for s in segs:
        fa = int(round(s.get("t0", s.get("t_kick", 0)) * fps)) + 1; fb = int(round(s.get("t1", s.get("t_arrive", 0)) * fps)) + 1
        if s["type"] == "carry":
            for fr in range(max(last_end, fa), min(fb, N) + 1):
                tgt = carry_pos(s["actor"], fr); blend = sm((fr - fa) / 8.0) if fr - fa < 8 and prev is not None else 1.0
                p = (prev * (1 - blend) + tgt * blend) if prev is not None and blend < 1.0 else tgt
                if fr > 1:
                    dpos = p - P[fr - 1]; curq = sim.roll_quat(curq, dpos / (1 / fps), 1 / fps) if prev is None or blend >= 1.0 else sim.roll_quat(curq, dpos * fps, 1 / fps)
                P[fr] = p; Q[fr] = curq.copy(); prev = p
                if fr % 3 == 0:
                    ac = actors[s["actor"]]; sc.frame_set(fr); d = min((ac.tail(f"foot.{x}") - Vector(p)).xy.length for x in "LR"); checks["carry_min_dist"].append(round(d, 3))
            last_end = min(fb, N) + 1
        else:
            ac = actors[s["actor"]]; fk = int(round(s["t_kick"] * fps)) + 1
            # congela a bola no pé até o quadro do chute: segue o pé (contato real no osso)
            sc.frame_set(fk); toe = ac.tail(f"foot.{ac.leg}")
            aim = carry_pos(s["to_actor"], min(int(round(s["t_arrive"] * fps)) + 1, N)) if s["type"] == "pass" else np.array(s["target"], float)
            dh = np.array([aim[0] - toe.x, aim[1] - toe.y]); dh = dh / max(np.linalg.norm(dh), 1e-6)
            start = np.array([toe.x + dh[0] * (r + 0.01), toe.y + dh[1] * (r + 0.01), r])      # bola À FRENTE do bico do pé, na direção do chute
            for fr in range(max(last_end, fk - 8), fk):
                tgt = carry_pos(s["actor"], fr) if fr < fk - 0 else start; w = sm((fr - (fk - 8)) / 8.0)
                prevp = P[fr - 1] if fr > 1 else start; p = tgt * (1 - w) + start * w
                P[fr] = p; Q[fr] = curq.copy()
            dist_prev = float(np.linalg.norm(P[fk - 1] - start)) if fk > 1 else 0.0
            T = s["t_arrive"] - s["t_kick"]
            if s["type"] == "pass":
                fr_arr = int(round(s["t_arrive"] * fps)) + 1; tc = s["to_actor"]; tgt = carry_pos(tc, min(fr_arr, N)); d = np.hypot(*(tgt[:2] - start[:2]))
                dirv = (tgt[:2] - start[:2]) / max(d, 1e-6); v0 = d / T + 0.5 * 1.2 * T; v = np.array([dirv[0] * v0, dirv[1] * v0, 0.0]); start[2] = r
            else:
                tg = np.array(s["target"], float); dv = tg - start; v = np.array([dv[0] / T, dv[1] / T, dv[2] / T + 0.5 * G * T])
            nsteps_frames = int(round(T * fps))
            traj, p_end, v_end, q_end = sim.flight(start, v, curq, T, nsteps_frames, net=net if s["type"] == "shot" else None)
            P[fk] = start; Q[fk] = curq.copy()
            for i, (pp, qq) in enumerate(traj[:nsteps_frames]):
                fr = fk + 1 + i
                if fr <= N: P[fr] = pp; Q[fr] = qq
            fe = min(fk + nsteps_frames, N); prev = P[fe].copy(); curq = Q[fe].copy(); last_end = fe + 1
            checks["kicks"].append({"actor": s["actor"], "type": s["type"], "t": s["t_kick"], "frame": fk, "foot_bone": f"foot.{ac.leg}", "dominant_leg": ac.leg,
                                    "foot_ball_distance_m": round(ac.surface_gap(f"foot.{ac.leg}", P[fk], r), 3),
                                    "ball_prev_frame_distance_m": round(dist_prev, 3)})
            events.append({"t": s["t_kick"], "type": "kick" if s["type"] == "pass" else "shot", "actor": s["actor"]})
            if s["type"] == "shot":  # a bola continua na rede após a chegada
                state_p, state_v, state_q = p_end, v_end, q_end; extra = N - fe
                if extra > 0:
                    tr2, *_ = sim.flight(state_p, state_v, state_q, extra / fps, extra, net=net)
                    for i, (pp, qq) in enumerate(tr2[:extra]): P[fe + 1 + i] = pp; Q[fe + 1 + i] = qq
                last_end = N + 1
    for fr in range(1, N + 1):
        if goal_frame is None and P[fr][0] > g["goal_x"] and abs(P[fr][1]) < g["goal_width"] / 2 and P[fr][2] < g["goal_height"]: goal_frame = fr
    for fr in range(1, N + 1):
        ball.location = Vector(P[fr]); ball.rotation_quaternion = Q[fr]; ball.keyframe_insert("location", frame=fr); ball.keyframe_insert("rotation_quaternion", frame=fr)
    if goal_frame: events.append({"t": round((goal_frame - 1) / fps, 3), "type": "goal"})

    # --- câmera (cortes secos; um objeto de câmera com chave em todo quadro)
    cam_d = bpy.data.cameras.new("cam"); cam = bpy.data.objects.new("camera", cam_d); sc.collection.objects.link(cam); sc.camera = cam
    cam_d.sensor_fit = "AUTO"; cam_d.clip_end = 400
    smooth_t = {}; shots = plan["shots"]
    def shot_params(sh, f):
        t = frame_t(f); b = Vector(P[f]); order = list(actors); H = lambda c: plan["characters"][c].get("height_m", 1.2)
        ap = lambda c, z=0.8: Vector((*state[c][f - 1]["pos"], H(c) * z)); ro = ap(order[0]); bo = ap(order[-1]); k = sh["kind"]
        tg = [c for c in str(sh.get("target", "")).split(",") if c in actors]
        if k == "close" and tg:       # close para expressão/fala: câmera à frente do rosto
            c = tg[0]; yw = state[c][f - 1]["yaw"]; fw = Vector((math.sin(yw), -math.cos(yw), 0)); sd = Vector((-fw.y, fw.x, 0)); h = H(c) * 0.86
            return Vector((*state[c][f - 1]["pos"], 0)) + fw * (1.35 + 0.5 * H(c)) + sd * 0.35 + Vector((0, 0, h)), Vector((*state[c][f - 1]["pos"], h * 0.98)), 50
        if k == "two_shot":           # plano médio de diálogo entre dois
            a_, b_ = (tg + order)[:2]; pa, pb = ap(a_, 0.7), ap(b_, 0.7); ctr = (pa + pb) / 2; d = (pb - pa); n = Vector((-d.y, d.x, 0)); n = n.normalized() if n.length > 1e-3 else Vector((0, -1, 0))
            if n.y > 0: n = -n
            return ctr + n * (max(2.6, d.length * 1.15 + 1.6)) + Vector((0, 0, 0.35)), ctr + Vector((0, 0, 0.1)), 40
        if k == "follow_ball":        # acompanha a bola de perto, pouco abaixo da altura do peito
            fwd = (ro - bo); cx = min(b.x - 2.2, g["goal_x"] - 3.2); return Vector((cx, b.y - 3.0, 0.9)), Vector((min(b.x + 0.9, g["goal_x"] - 0.8), b.y + 0.3, 0.55)), 32   # nunca atrás/dentro da rede
        if k == "side_wide": tgt = (ro + bo + b) / 3; return Vector((tgt.x + 0.5, -11.5, 2.3)), Vector((tgt.x, 0.3, 0.9)), 16
        if k == "low_medium": return Vector((b.x - 2.6, b.y - 3.6, 0.75)), Vector((b.x + 0.8, b.y + 0.2, 0.8)), 20
        if k == "behind_shooter": return Vector((ro.x - 3.4, ro.y - 1.2, 1.35)), Vector((g["goal_x"] - 0.5, 0.4, 0.75)), 19
        if k == "goal_net": return Vector((g["goal_x"] + g["goal_depth"] + 2.1, 2.4, 1.05)), Vector((g["goal_x"] - 1.0, -0.2, 0.9)), 20
        ctr = (ro * 0.55 + bo * 0.45); return Vector((ctr.x + 0.4, ctr.y - 3.4, 1.15)), Vector((ctr.x, ctr.y, 1.0)), 32
    prevp = None
    for f in range(1, N + 1):
        t = frame_t(f); sh = next((s for s in shots if s["t0"] <= t < s["t1"]), shots[-1])
        cp, lk, lens = shot_params(sh, f)
        key = id(sh)
        if key not in smooth_t: smooth_t[key] = (cp.copy(), lk.copy())
        pc, pl = smooth_t[key]; al = 0.2 if sh["kind"] in ("side_wide", "low_medium", "behind_shooter", "follow_ball") else 0.35
        pc = pc + (cp - pc) * al; pl = pl + (lk - pl) * 0.3; smooth_t[key] = (pc, pl)
        sway = Vector((0.04 * math.sin(t * 0.8), 0.04 * math.cos(t * 0.6), 0.02 * math.sin(t * 1.1)))
        cam.location = pc + sway; cam.rotation_euler = (pl - (pc + sway)).to_track_quat("-Z", "Y").to_euler(); cam_d.lens = lens
        cam.keyframe_insert("location", frame=f); cam.keyframe_insert("rotation_euler", frame=f); cam_d.keyframe_insert("lens", frame=f)

    # --- relatório de validação
    sp = np.linalg.norm(np.diff(P[1:], axis=0), axis=1) * fps; mx = float(sp.max())
    jumps = int((np.abs(np.diff(P[1:], axis=0)).max(axis=1) > 0.9).sum())
    ok_legs = all(k["foot_bone"].endswith(k["dominant_leg"]) for k in checks["kicks"])
    ok_contact = all(k["foot_ball_distance_m"] <= plan["validation"]["kick_contact_max_m"] for k in checks["kicks"])
    inside = 0
    for c, ac in actors.items():
        for fr in range(1, N + 1):
            if np.hypot(*(P[fr][:2] - state[c][fr - 1]["pos"])) < 0.2: inside += 1
    rep = {"episode": plan["episode"]["id"], "frames": N, "fps": fps, "ball_objects": 1, "ball_max_speed_mps": round(mx, 2), "ball_max_speed_ok": mx <= plan["validation"]["max_ball_speed_mps"],
           "ball_teleports_gt_0.9m_per_frame": jumps, "ball_min_z": round(float(P[1:, 2].min()), 4), "ball_below_floor": bool(P[1:, 2].min() < r - 0.003),
           "frames_ball_within_0.2m_of_actor_axis": inside, "kicks": checks["kicks"], "kick_foot_is_dominant_leg": ok_legs, "kick_contact_ok": ok_contact,
           "carry_foot_ball_distance_m": {"mean": round(float(np.mean(checks["carry_min_dist"])), 3), "max": round(float(np.max(checks["carry_min_dist"])), 3)} if checks["carry_min_dist"] else None,
           "goal_frame": goal_frame, "goal_time_s": round((goal_frame - 1) / fps, 3) if goal_frame else None, "events": events,
           "dominant_legs": {c: ac.leg for c, ac in actors.items()}, "heights_m": {c: p["height_m"] for c, p in plan["characters"].items()},
           "lip_sync": "amplitude (cabeça/corpo); lábios não articulam: malha Meshy sem boca separada", "build_seconds": round(time.perf_counter() - t0, 1)}
    (out / "ball_track.json").write_text(json.dumps([[round(float(x), 4) for x in P[fr]] for fr in range(1, N + 1)]) + "\n")
    (out / "build_report.json").write_text(json.dumps(rep, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("BUILD_REPORT", json.dumps(rep, ensure_ascii=False))
    if a.save_blend: bpy.ops.wm.save_as_mainfile(filepath=str(out / "episode.blend"), compress=True)
    if a.report_only: return
    # --- render
    sc.render.engine = "CYCLES"; sc.cycles.device = "CPU"; sc.cycles.samples = a.samples; sc.cycles.use_adaptive_sampling = True
    sc.cycles.use_denoising = True; sc.cycles.denoiser = "OPENIMAGEDENOISE"; sc.cycles.max_bounces = 4; sc.cycles.diffuse_bounces = 2; sc.cycles.glossy_bounces = 2
    sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage = fmt["width"], fmt["height"], a.scale
    sc.view_settings.view_transform = "AgX"; sc.view_settings.look = "AgX - Punchy"; sc.view_settings.exposure = -0.4; sc.render.image_settings.file_format = "PNG"; sc.render.use_motion_blur = True; sc.cycles.motion_blur_position = "CENTER"
    sc.render.motion_blur_shutter = 0.4
    A, B = (int(x) for x in a.render.split("-")) if a.render else (1, N)
    (out / "frames").mkdir(exist_ok=True); sc.render.filepath = str(out / "frames" / "f_"); sc.frame_start, sc.frame_end = A, B
    t1 = time.perf_counter(); bpy.ops.render.render(animation=True)
    (out / f"render_{A}-{B}.json").write_text(json.dumps({"frames": [A, B], "seconds": round(time.perf_counter() - t1, 1), "samples": a.samples, "scale": a.scale}) + "\n")
    print("RENDER_DONE", A, B)


main()
