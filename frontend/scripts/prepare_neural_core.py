"""Build the browser-ready NeuroRoute core from the credited source GLB.

Run with Blender 4: blender --background --python frontend/scripts/prepare_neural_core.py
"""

from pathlib import Path

import bpy
from mathutils import Vector


ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "frontend/media/neural-network-core-source.glb"
DESTINATION = ROOT / "frontend/public/media/neural-core.glb"
MOBILE_DESTINATION = ROOT / "frontend/public/media/neural-core-mobile.glb"
PREVIEW = ROOT / "tmp/media-review/neural-core-preview.png"


def material(name, color, emission_color, emission_strength, metallic, roughness):
    result = bpy.data.materials.new(name)
    result.use_nodes = True
    shader = result.node_tree.nodes.get("Principled BSDF")
    shader.inputs["Base Color"].default_value = (*color, 1)
    shader.inputs["Metallic"].default_value = metallic
    shader.inputs["Roughness"].default_value = roughness
    shader.inputs["Emission Color"].default_value = (*emission_color, 1)
    shader.inputs["Emission Strength"].default_value = emission_strength
    return result


bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=str(SOURCE))

for obj in list(bpy.data.objects):
    if obj.type != "MESH" or max(obj.dimensions) > 3000:
        bpy.data.objects.remove(obj, do_unlink=True)

meshes = [obj for obj in bpy.data.objects if obj.type == "MESH"]
if len(meshes) != 6:
    raise RuntimeError(f"Expected six neural meshes, found {len(meshes)}")

points = [obj.matrix_world @ Vector(corner) for obj in meshes for corner in obj.bound_box]
minimum = Vector(tuple(min(point[axis] for point in points) for axis in range(3)))
maximum = Vector(tuple(max(point[axis] for point in points) for axis in range(3)))
center = (minimum + maximum) / 2
scale = 2.4 / max(maximum - minimum)

materials = {
    "body": material("Iridescent violet neural tissue", (0.075, 0.035, 0.16), (0.12, 0.025, 0.32), 0.18, 0.28, 0.32),
    "filaments": material("Electric cyan filaments", (0.02, 0.18, 0.24), (0.025, 0.66, 0.85), 0.65, 0.18, 0.26),
    "pulse": material("Magenta signal paths", (0.22, 0.035, 0.31), (0.65, 0.08, 0.85), 0.5, 0.16, 0.34),
    "center": material("Luminous center", (0.32, 0.22, 0.58), (0.42, 0.32, 0.92), 0.5, 0.42, 0.2),
}

for obj in meshes:
    # Apply world transforms and normalize around the origin for predictable orbit/scroll controls.
    obj.data.transform(obj.matrix_world)
    obj.matrix_world.identity()
    for vertex in obj.data.vertices:
        vertex.co = (vertex.co - center) * scale
    obj.data.update()

    if len(obj.data.polygons) > 10000:
        modifier = obj.modifiers.new("Mobile-conscious triangle reduction", "DECIMATE")
        modifier.ratio = 0.55
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.modifier_apply(modifier=modifier.name)

    if "red" in obj.name:
        selected = materials["pulse"]
    elif "02" in obj.name:
        selected = materials["filaments"]
    elif "Default" in obj.name:
        selected = materials["center"]
    else:
        selected = materials["body"]
    obj.data.materials.clear()
    obj.data.materials.append(selected)
    print("Prepared", obj.name, "triangles", len(obj.data.polygons))

DESTINATION.parent.mkdir(parents=True, exist_ok=True)
bpy.ops.export_scene.gltf(filepath=str(DESTINATION), export_format="GLB", export_apply=False)
print("Exported", DESTINATION, DESTINATION.stat().st_size, "bytes")

# The preview is a build check, not a frontend dependency.
bpy.ops.object.camera_add(location=(2.2, -3.2, 1.4))
camera = bpy.context.object
camera.rotation_euler = (-camera.location).to_track_quat("-Z", "Y").to_euler()
camera.data.lens = 45
bpy.context.scene.camera = camera
for location, energy, color in [((2, -2, 3), 160, (0.3, 0.8, 1)), ((-2, 1, 1), 260, (0.65, 0.28, 1))]:
    bpy.ops.object.light_add(type="AREA", location=location)
    light = bpy.context.object
    light.data.energy = energy
    light.data.color = color
    light.data.size = 3
    light.rotation_euler = (-light.location).to_track_quat("-Z", "Y").to_euler()
world = bpy.data.worlds.new("NeuroRoute dark stage")
world.use_nodes = True
world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.018, 0.012, 0.045, 1)
world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.45
bpy.context.scene.world = world
bpy.context.scene.render.engine = "BLENDER_EEVEE"
bpy.context.scene.render.resolution_x = 900
bpy.context.scene.render.resolution_y = 900
bpy.context.scene.render.resolution_percentage = 100
bpy.context.scene.render.film_transparent = True
bpy.context.scene.render.image_settings.file_format = "PNG"
PREVIEW.parent.mkdir(parents=True, exist_ok=True)
bpy.context.scene.render.filepath = str(PREVIEW)
bpy.ops.render.render(write_still=True)
print("Preview", PREVIEW)

# A smaller geometry variant lets the application keep orbit interaction on phones.
for obj in meshes:
    if len(obj.data.polygons) > 10000:
        modifier = obj.modifiers.new("Phone triangle reduction", "DECIMATE")
        modifier.ratio = 0.48
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.modifier_apply(modifier=modifier.name)
for obj in list(bpy.data.objects):
    if obj.type != "MESH":
        bpy.data.objects.remove(obj, do_unlink=True)
bpy.ops.export_scene.gltf(filepath=str(MOBILE_DESTINATION), export_format="GLB", export_apply=False)
print("Exported", MOBILE_DESTINATION, MOBILE_DESTINATION.stat().st_size, "bytes")
