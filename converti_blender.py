# Eseguito da Blender in background:
#   blender -b --factory-startup --python converti_blender.py -- <entrata.glb> <uscita> <formato> <max_texture>
# formato: glb, gltf, fbx, obj, stl, ply, usd, blend
# max_texture: 0 = lascia com'e', altrimenti lato massimo in pixel (es. 1024)
import os
import sys

import bpy

args = sys.argv[sys.argv.index("--") + 1:]
entrata, uscita, formato, max_tex = args[0], args[1], args[2].lower(), int(args[3])

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=entrata)

if max_tex > 0:
    for img in bpy.data.images:
        w, h = img.size
        if max(w, h) > max_tex:
            k = max_tex / max(w, h)
            img.scale(max(1, round(w * k)), max(1, round(h * k)))

os.makedirs(os.path.dirname(os.path.abspath(uscita)), exist_ok=True)

if formato in ("glb", "gltf"):
    bpy.ops.export_scene.gltf(
        filepath=uscita,
        export_format="GLB" if formato == "glb" else "GLTF_SEPARATE",
        export_image_format="AUTO",
    )
elif formato == "fbx":
    bpy.ops.export_scene.fbx(filepath=uscita, path_mode="COPY", embed_textures=True)
elif formato == "obj":
    # Le immagini del glb sono "dentro" il file: le scrivo accanto all'obj
    cartella = os.path.join(os.path.dirname(os.path.abspath(uscita)), "texture")
    os.makedirs(cartella, exist_ok=True)
    for i, img in enumerate(bpy.data.images):
        if img.type != "IMAGE" or not img.has_data:
            continue
        nome = bpy.path.clean_name(img.name) or "img%d" % i
        percorso = os.path.join(cartella, nome + ".png")
        img.filepath_raw = percorso
        img.file_format = "PNG"
        img.save()
        if img.packed_file:
            img.unpack(method="REMOVE")
        img.filepath = percorso
    bpy.ops.wm.obj_export(filepath=uscita, path_mode="RELATIVE", export_materials=True)
elif formato == "stl":
    bpy.ops.wm.stl_export(filepath=uscita)
elif formato == "ply":
    bpy.ops.wm.ply_export(filepath=uscita)
elif formato == "usd":
    bpy.ops.wm.usd_export(filepath=uscita)
elif formato == "blend":
    bpy.ops.file.pack_all()
    bpy.ops.wm.save_as_mainfile(filepath=uscita, compress=True)
else:
    raise SystemExit("formato sconosciuto: " + formato)

print("CONVERSIONE_OK", uscita)
