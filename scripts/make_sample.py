"""Create a small, dependency-free Blender project for end-to-end testing.

Run:
  blender -b --factory-startup --python scripts/make_sample.py -- --out samples/sample_scene.blend
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import bpy


def args() -> Path:
    argv = sys.argv
    if "--" in argv:
        argv = argv[argv.index("--") + 1 :]
    if "--out" not in argv:
        raise SystemExit("Usage: --out <sample.blend>")
    index = argv.index("--out")
    return Path(argv[index + 1]).resolve()


def main() -> None:
    output = args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.name = "Renderfarm Demo"
    scene.frame_start = 1
    scene.frame_end = 3
    scene.render.fps = 24
    scene.render.engine = "CYCLES"
    scene.cycles.samples = 8
    scene.cycles.use_denoising = True
    scene.render.resolution_x = 320
    scene.render.resolution_y = 180
    scene.render.resolution_percentage = 100

    world = bpy.data.worlds.new("Studio World")
    world.use_nodes = True
    world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.018, 0.025, 0.05, 1)
    world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.35
    scene.world = world

    # Camera
    camera_data = bpy.data.cameras.new("Camera")
    camera = bpy.data.objects.new("Camera", camera_data)
    scene.collection.objects.link(camera)
    camera.location = (4.3, -5.2, 3.4)
    camera.rotation_euler = (math.radians(63), 0, math.radians(40))
    camera_data.lens = 50
    scene.camera = camera

    # Ground
    bpy.ops.mesh.primitive_plane_add(size=14, location=(0, 0, 0))
    ground = bpy.context.object
    ground.name = "Ground"
    mat = bpy.data.materials.new("Graphite")
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (0.035, 0.045, 0.055, 1)
    bsdf.inputs["Roughness"].default_value = 0.38
    bsdf.inputs["Metallic"].default_value = 0.1
    ground.data.materials.append(mat)

    # Hero object
    bpy.ops.mesh.primitive_cube_add(size=1.6, location=(0, 0, 1.0))
    cube = bpy.context.object
    cube.name = "Render Cube"
    bevel = cube.modifiers.new("Bevel", "BEVEL")
    bevel.width = 0.08
    bevel.segments = 3
    mat = bpy.data.materials.new("Blender Orange")
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (0.95, 0.28, 0.045, 1)
    bsdf.inputs["Roughness"].default_value = 0.22
    bsdf.inputs["Metallic"].default_value = 0.15
    cube.data.materials.append(mat)
    cube.rotation_euler = (0, 0, math.radians(-18))

    for frame, angle in ((1, -18), (2, 0), (3, 18)):
        cube.rotation_euler[2] = math.radians(angle)
        cube.keyframe_insert(data_path="rotation_euler", frame=frame)

    # Emissive ring accent
    bpy.ops.mesh.primitive_torus_add(
        major_radius=1.55,
        minor_radius=0.035,
        major_segments=96,
        minor_segments=12,
        location=(0, 0, 0.035),
    )
    ring = bpy.context.object
    ring.name = "Signal Ring"
    mat = bpy.data.materials.new("Signal")
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    nodes.clear()
    out = nodes.new("ShaderNodeOutputMaterial")
    emission = nodes.new("ShaderNodeEmission")
    emission.inputs["Color"].default_value = (0.4, 0.9, 1.0, 1)
    emission.inputs["Strength"].default_value = 4.0
    mat.node_tree.links.new(emission.outputs["Emission"], out.inputs["Surface"])
    ring.data.materials.append(mat)

    # Key light
    light_data = bpy.data.lights.new("Key", "AREA")
    light_data.energy = 900
    light_data.shape = "DISK"
    light_data.size = 5
    light_data.color = (1.0, 0.72, 0.48)
    light = bpy.data.objects.new("Key", light_data)
    scene.collection.objects.link(light)
    light.location = (3.5, -3.0, 6.0)
    light.rotation_euler = (math.radians(25), 0, math.radians(45))

    # Rim light
    rim_data = bpy.data.lights.new("Rim", "AREA")
    rim_data.energy = 650
    rim_data.size = 4
    rim_data.color = (0.35, 0.65, 1.0)
    rim = bpy.data.objects.new("Rim", rim_data)
    scene.collection.objects.link(rim)
    rim.location = (-4.0, 2.5, 3.5)
    rim.rotation_euler = (math.radians(65), 0, math.radians(-135))

    scene.view_settings.look = "AgX - Medium High Contrast"

    output.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(output))
    print(f"SAMPLE_SAVED {output}")


if __name__ == "__main__":
    main()
