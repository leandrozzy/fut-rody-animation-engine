"""Preparação de modelo (WP1): analisa o original Meshy e gera VERSÃO DERIVADA otimizada.

blender -b -noaudio --python engine/model_prep.py -- --char rody --src models_source/Rody.fbx \
        --out models/rody --target-tris 60000

O original NUNCA é alterado. Escala é preservada (altura real pendente com o proprietário);
apenas orientação/posição são normalizadas (pés em z=0, centro em x=y=0, Z para cima, frente -Y).
"""
import argparse, json, sys, time, zipfile, tempfile, hashlib
from pathlib import Path
import bpy, numpy as np

def args():
    a = sys.argv[sys.argv.index("--") + 1:]
    ap = argparse.ArgumentParser()
    ap.add_argument("--char", required=True); ap.add_argument("--src", required=True)
    ap.add_argument("--out", required=True); ap.add_argument("--target-tris", type=int, default=60000)
    ap.add_argument("--tex", type=int, default=1024, help="tamanho das texturas do GLB de prévia")
    return ap.parse_args(a)

def components(me):
    n = len(me.vertices); parent = np.arange(n)
    e = np.empty(len(me.edges) * 2, dtype=np.int32); me.edges.foreach_get("vertices", e); e = e.reshape(-1, 2)
    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]; x = parent[x]
        return x
    for a, b in e.tolist():
        ra, rb = find(a), find(b)
        if ra != rb: parent[ra] = rb
    roots = np.array([find(i) for i in range(n)])
    _, counts = np.unique(roots, return_counts=True)
    return sorted(counts.tolist(), reverse=True)

def signed_volume(me):
    me.calc_loop_triangles()
    v = np.empty(len(me.vertices) * 3, dtype=np.float64); me.vertices.foreach_get("co", v); v = v.reshape(-1, 3)
    t = np.empty(len(me.loop_triangles) * 3, dtype=np.int32); me.loop_triangles.foreach_get("vertices", t); t = t.reshape(-1, 3)
    a, b, c = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
    return float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6.0)

def stats(ob):
    me = ob.data; me.calc_loop_triangles()
    co = np.empty(len(me.vertices) * 3); me.vertices.foreach_get("co", co); co = co.reshape(-1, 3)
    mn, mx = co.min(0), co.max(0)
    return {"tris": len(me.loop_triangles), "verts": len(me.vertices), "bbox_min": mn.round(4).tolist(),
            "bbox_max": mx.round(4).tolist(), "size": (mx - mn).round(4).tolist(),
            "has_uv": bool(me.uv_layers), "signed_volume": round(signed_volume(me), 5)}

def main():
    a = args(); out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter(); tmp = Path(tempfile.mkdtemp())
    with zipfile.ZipFile(a.src) as z:
        z.extractall(tmp); fbx = next(p for p in tmp.rglob("*.fbx"))
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.fbx(filepath=str(fbx))
    ob = next(o for o in bpy.context.scene.objects if o.type == "MESH")
    bpy.context.view_layer.objects.active = ob; ob.select_set(True)
    rep = {"character": a.char, "source": a.src, "source_sha256": hashlib.sha256(Path(a.src).read_bytes()).hexdigest(),
           "original": stats(ob)}
    rep["original"]["connected_components"] = len(components(ob.data))
    rep["original"]["largest_components"] = components(ob.data)[:6]
    rep["original"]["negative_scale"] = any(s < 0 for s in ob.scale)
    rep["original"]["rotation_euler_deg"] = [round(np.degrees(x), 2) for x in ob.rotation_euler]
    # normalização de posição (sem alterar escala): pés em z=0, centro em XY
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    s = stats(ob); dz = -s["bbox_min"][2]; cx = -(s["bbox_min"][0] + s["bbox_max"][0]) / 2; cy = -(s["bbox_min"][1] + s["bbox_max"][1]) / 2
    ob.location = (cx, cy, dz); bpy.ops.object.transform_apply(location=True)
    # decimação (preserva UV/texturas)
    ratio = min(1.0, a.target_tris / max(rep["original"]["tris"], 1))
    m = ob.modifiers.new("dec", "DECIMATE"); m.decimate_type = "COLLAPSE"; m.ratio = ratio
    m.use_collapse_triangulate = True
    bpy.ops.object.modifier_apply(modifier="dec")
    bpy.ops.object.shade_smooth()
    rep["derived"] = stats(ob); rep["derived"]["decimate_ratio"] = round(ratio, 5)
    rep["derived"]["connected_components"] = len(components(ob.data))
    ob.name = f"{a.char}_body"
    # texturas da prévia GLB
    for im in bpy.data.images:
        if im.size[0] > a.tex: im.scale(a.tex, a.tex)
    bpy.ops.wm.save_as_mainfile(filepath=str(out / f"{a.char}_prep.blend"))
    bpy.ops.export_scene.gltf(filepath=str(out / f"{a.char}_preview.glb"), export_format="GLB",
                              export_image_format="JPEG", export_jpeg_quality=85, use_selection=True)
    rep["outputs"] = {f.name: f.stat().st_size for f in out.iterdir() if f.is_file()}
    rep["seconds"] = round(time.perf_counter() - t0, 1)
    (out / "prep_report.json").write_text(json.dumps(rep, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("PREP_DONE", json.dumps(rep, ensure_ascii=False))
main()
