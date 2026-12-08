import os
import sys
import json
import math
import bpy
from mathutils import Vector

argv = sys.argv
if "--" in argv:
    argv = argv[argv.index("--") + 1:]
else:
    argv = []

CONFIG_PATH = argv[0]
with open(CONFIG_PATH, "r", encoding="utf-8") as f:
    CFG = json.load(f)

FPS = int(CFG.get("fps", 24))
DURATION = float(CFG.get("duration", 5.0))
TOTAL_FRAMES = max(24, int(DURATION * FPS))
ACTION = CFG.get("action", "jump_wave")
SCENE_IDX = int(CFG.get("scene_idx", 1))
OUT_VIDEO = CFG["out_video"]
OUT_THUMB = CFG.get("out_thumb", "")

SHIRT_COLOR = CFG.get("shirt_color", [1.0, 0.82, 0.08, 1.0])
OVERALL_COLOR = CFG.get("overall_color", [0.12, 0.48, 0.95, 1.0])
PET_TYPE = CFG.get("pet_type", "bunny").lower()


def clear_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def make_material(name, color, roughness=0.35, specular=0.45, emission_strength=0.0):
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf:
        if "Base Color" in bsdf.inputs:
            bsdf.inputs["Base Color"].default_value = tuple(color)
        if "Roughness" in bsdf.inputs:
            bsdf.inputs["Roughness"].default_value = roughness
        if "Specular IOR Level" in bsdf.inputs:
            bsdf.inputs["Specular IOR Level"].default_value = specular
        elif "Specular" in bsdf.inputs:
            bsdf.inputs["Specular"].default_value = specular
        if emission_strength > 0:
            if "Emission Color" in bsdf.inputs:
                bsdf.inputs["Emission Color"].default_value = tuple(color)
            if "Emission Strength" in bsdf.inputs:
                bsdf.inputs["Emission Strength"].default_value = emission_strength
    return mat


def smooth_and_subsurf(obj, levels=2):
    if obj.data and hasattr(obj.data, "polygons"):
        for poly in obj.data.polygons:
            poly.use_smooth = True
    if levels > 0:
        mod = obj.modifiers.new(name="Subsurf", type="SUBSURF")
        mod.levels = levels
        mod.render_levels = levels


def create_sphere(name, loc, scale, mat, parent=None, subsurf=2):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=24, ring_count=16, location=loc)
    obj = bpy.context.active_object
    obj.name = name
    obj.scale = scale
    obj.data.materials.append(mat)
    smooth_and_subsurf(obj, subsurf)
    if parent:
        obj.parent = parent
    return obj


def create_cylinder(name, loc, scale, rot, mat, parent=None, subsurf=1):
    bpy.ops.mesh.primitive_cylinder_add(vertices=20, location=loc, rotation=rot)
    obj = bpy.context.active_object
    obj.name = name
    obj.scale = scale
    obj.data.materials.append(mat)
    smooth_and_subsurf(obj, subsurf)
    if parent:
        obj.parent = parent
    return obj


def create_cone(name, loc, scale, rot, mat, parent=None):
    bpy.ops.mesh.primitive_cone_add(vertices=20, location=loc, rotation=rot)
    obj = bpy.context.active_object
    obj.name = name
    obj.scale = scale
    obj.data.materials.append(mat)
    smooth_and_subsurf(obj, 1)
    if parent:
        obj.parent = parent
    return obj


def setup_world_and_lights():
    scene = bpy.context.scene
    world = bpy.data.worlds.new("KidsWorld")
    scene.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    if bg:
        bg.inputs["Color"].default_value = (0.42, 0.78, 1.0, 1.0)
        bg.inputs["Strength"].default_value = 1.15

    # Key Sun Light
    bpy.ops.object.light_add(type="SUN", location=(6.0, -6.0, 10.0))
    sun = bpy.context.active_object
    sun.data.energy = 3.2
    sun.data.color = (1.0, 0.97, 0.90)
    sun.rotation_euler = (math.radians(48), math.radians(15), math.radians(35))

    # Soft Fill Light
    bpy.ops.object.light_add(type="AREA", location=(-5.0, -4.0, 5.0))
    fill = bpy.context.active_object
    fill.data.energy = 180.0
    fill.data.size = 6.0
    fill.data.color = (0.85, 0.93, 1.0)
    fill.rotation_euler = (math.radians(65), 0.0, math.radians(-40))


def build_environment():
    grass_mat = make_material("GrassMat", (0.22, 0.78, 0.28, 1.0), roughness=0.65)
    hill_mat = make_material("HillMat", (0.16, 0.68, 0.24, 1.0), roughness=0.7)
    path_mat = make_material("PathMat", (0.98, 0.88, 0.62, 1.0), roughness=0.75)
    sun_mat = make_material("SunMat", (1.0, 0.85, 0.1, 1.0), roughness=0.2, emission_strength=1.5)
    cloud_mat = make_material("CloudMat", (1.0, 1.0, 1.0, 1.0), roughness=0.5, emission_strength=0.25)
    wood_mat = make_material("WoodMat", (0.96, 0.94, 0.88, 1.0), roughness=0.45)

    # Main ground & rolling background hills
    create_sphere("Ground", (0, 0, -4.8), (18.0, 18.0, 5.0), grass_mat, subsurf=1)
    create_sphere("HillLeft", (-7.5, 9.5, -1.2), (6.5, 5.0, 3.6), hill_mat, subsurf=1)
    create_sphere("HillRight", (7.8, 10.5, -1.0), (7.0, 5.5, 4.0), hill_mat, subsurf=1)
    create_cylinder("StagePad", (0, 0, 0.03), (3.4, 2.6, 0.08), (0, 0, 0), path_mat, subsurf=1)

    # Smiling 3D Sun in the sky
    sun_root = bpy.data.objects.new("SmilingSun", None)
    bpy.context.collection.objects.link(sun_root)
    sun_root.location = (4.8, 11.5, 4.4)
    create_sphere("SunCore", (0, 0, 0), (1.05, 0.4, 1.05), sun_mat, parent=sun_root, subsurf=1)
    for r in range(8):
        ang = r * (math.pi / 4.0)
        rx = math.cos(ang) * 1.45
        rz = math.sin(ang) * 1.45
        create_cone(
            f"SunRay_{r}",
            (rx, 0, rz),
            (0.22, 0.22, 0.35),
            (0, -ang + math.pi / 2, 0),
            sun_mat,
            parent=sun_root,
        )

    # Fluffy 3D Clouds
    clouds = []
    cloud_positions = [(-4.8, 10.0, 4.2), (0.5, 11.5, 4.8), (6.2, 9.5, 3.8)]
    for idx, pos in enumerate(cloud_positions):
        c_root = bpy.data.objects.new(f"Cloud_{idx}", None)
        bpy.context.collection.objects.link(c_root)
        c_root.location = pos
        create_sphere(f"C_{idx}_1", (0, 0, 0), (1.1, 0.6, 0.7), cloud_mat, parent=c_root, subsurf=1)
        create_sphere(f"C_{idx}_2", (-0.8, 0.1, -0.1), (0.8, 0.5, 0.55), cloud_mat, parent=c_root, subsurf=1)
        create_sphere(f"C_{idx}_3", (0.85, 0.1, -0.1), (0.85, 0.5, 0.58), cloud_mat, parent=c_root, subsurf=1)
        clouds.append(c_root)

    # Colorful 3D Flowers & Mushrooms around stage
    flower_colors = [
        (1.0, 0.22, 0.45, 1.0),
        (1.0, 0.65, 0.10, 1.0),
        (0.65, 0.25, 0.98, 1.0),
        (0.15, 0.85, 0.95, 1.0),
    ]
    stem_mat = make_material("StemMat", (0.15, 0.65, 0.20, 1.0), roughness=0.5)
    center_mat = make_material("FlowerCenterMat", (1.0, 0.88, 0.12, 1.0), roughness=0.3)

    flower_spots = [(-2.9, 1.4), (-2.3, 2.3), (2.8, 1.5), (2.2, 2.5), (-3.5, -0.3), (3.4, -0.2)]
    for idx, (fx, fy) in enumerate(flower_spots):
        f_root = bpy.data.objects.new(f"Flower_{idx}", None)
        bpy.context.collection.objects.link(f_root)
        f_root.location = (fx, fy, 0.05)
        petal_mat = make_material(f"Petal_{idx}", flower_colors[idx % len(flower_colors)], roughness=0.3)
        create_cylinder(f"Stem_{idx}", (0, 0, 0.35), (0.06, 0.06, 0.35), (0, 0, 0), stem_mat, parent=f_root, subsurf=0)
        create_sphere(f"FCenter_{idx}", (0, -0.05, 0.72), (0.18, 0.12, 0.18), center_mat, parent=f_root, subsurf=1)
        for p in range(5):
            ang = p * (2 * math.pi / 5.0)
            create_sphere(
                f"Petal_{idx}_{p}",
                (math.cos(ang) * 0.24, -0.04, 0.72 + math.sin(ang) * 0.24),
                (0.15, 0.08, 0.15),
                petal_mat,
                parent=f_root,
                subsurf=1,
            )

    # White picket fence in background
    for i in range(-6, 7):
        px = i * 0.95
        create_cylinder(f"FencePost_{i}", (px, 4.8, 0.55), (0.11, 0.05, 0.55), (0, 0, 0), wood_mat, subsurf=0)
    create_cylinder("FenceRail1", (0, 4.8, 0.75), (0.06, 6.2, 0.05), (0, math.pi / 2, 0), wood_mat, subsurf=0)
    create_cylinder("FenceRail2", (0, 4.8, 0.35), (0.06, 6.2, 0.05), (0, math.pi / 2, 0), wood_mat, subsurf=0)

    return sun_root, clouds


def build_toddler_rig():
    skin_mat = make_material("SkinMat", (1.0, 0.80, 0.66, 1.0), roughness=0.42, specular=0.35)
    shirt_mat = make_material("ShirtMat", SHIRT_COLOR, roughness=0.45)
    overall_mat = make_material("OverallMat", OVERALL_COLOR, roughness=0.5)
    hair_mat = make_material("HairMat", (0.22, 0.12, 0.06, 1.0), roughness=0.4)
    eye_white = make_material("EyeWhite", (1.0, 1.0, 1.0, 1.0), roughness=0.12, specular=0.8)
    pupil_mat = make_material("PupilMat", (0.06, 0.07, 0.12, 1.0), roughness=0.08, specular=0.9)
    cheek_mat = make_material("CheekMat", (1.0, 0.45, 0.52, 1.0), roughness=0.5)
    mouth_mat = make_material("MouthMat", (0.88, 0.16, 0.26, 1.0), roughness=0.3)
    shoe_mat = make_material("ShoeMat", (0.95, 0.18, 0.18, 1.0), roughness=0.3)
    button_mat = make_material("ButtonMat", (1.0, 0.92, 0.2, 1.0), roughness=0.25)

    root = bpy.data.objects.new("Toddler_Root", None)
    bpy.context.collection.objects.link(root)
    root.location = (-0.65, 0.0, 0.08)

    # Torso & Overalls
    create_sphere("Torso", (0, 0, 1.15), (0.56, 0.46, 0.62), shirt_mat, parent=root, subsurf=2)
    create_sphere("Overalls", (0, 0, 0.98), (0.58, 0.48, 0.44), overall_mat, parent=root, subsurf=2)
    create_sphere("BtnL", (-0.22, -0.43, 1.24), (0.06, 0.04, 0.06), button_mat, parent=root, subsurf=1)
    create_sphere("BtnR", (0.22, -0.43, 1.24), (0.06, 0.04, 0.06), button_mat, parent=root, subsurf=1)

    # Neck & Head Pivot
    neck_pivot = bpy.data.objects.new("Neck_Pivot", None)
    bpy.context.collection.objects.link(neck_pivot)
    neck_pivot.parent = root
    neck_pivot.location = (0, 0, 1.72)

    create_sphere("Head", (0, 0, 0.52), (0.64, 0.58, 0.60), skin_mat, parent=neck_pivot, subsurf=2)
    # Cute Hair & Top Curl
    create_sphere("HairBack", (0, 0.12, 0.62), (0.65, 0.56, 0.56), hair_mat, parent=neck_pivot, subsurf=2)
    create_sphere("HairCurl", (0.05, -0.12, 1.14), (0.20, 0.18, 0.16), hair_mat, parent=neck_pivot, subsurf=2)

    # Ears
    create_sphere("EarL", (-0.62, 0.0, 0.50), (0.14, 0.10, 0.16), skin_mat, parent=neck_pivot, subsurf=1)
    create_sphere("EarR", (0.62, 0.0, 0.50), (0.14, 0.10, 0.16), skin_mat, parent=neck_pivot, subsurf=1)

    # Big Glossy Eyes & Blinking Eyelids
    eyelids = []
    for side, ex in [("L", -0.23), ("R", 0.23)]:
        create_sphere(f"EyeW_{side}", (ex, -0.50, 0.58), (0.15, 0.09, 0.17), eye_white, parent=neck_pivot, subsurf=1)
        create_sphere(f"Pupil_{side}", (ex, -0.56, 0.58), (0.09, 0.06, 0.11), pupil_mat, parent=neck_pivot, subsurf=1)
        create_sphere(f"Glint_{side}", (ex - 0.03, -0.60, 0.62), (0.03, 0.02, 0.03), eye_white, parent=neck_pivot, subsurf=0)
        lid = create_sphere(f"Eyelid_{side}", (ex, -0.52, 0.58), (0.16, 0.10, 0.01), skin_mat, parent=neck_pivot, subsurf=1)
        eyelids.append(lid)

    # Rosy Cheeks, Nose & Singing Mouth
    create_sphere("CheekL", (-0.36, -0.47, 0.42), (0.12, 0.06, 0.08), cheek_mat, parent=neck_pivot, subsurf=1)
    create_sphere("CheekR", (0.36, -0.47, 0.42), (0.12, 0.06, 0.08), cheek_mat, parent=neck_pivot, subsurf=1)
    create_sphere("Nose", (0, -0.58, 0.46), (0.07, 0.07, 0.06), skin_mat, parent=neck_pivot, subsurf=1)
    mouth = create_sphere("Mouth", (0, -0.54, 0.30), (0.15, 0.07, 0.08), mouth_mat, parent=neck_pivot, subsurf=1)

    # Left & Right Arm Pivots
    arm_l = bpy.data.objects.new("Arm_Pivot_L", None)
    bpy.context.collection.objects.link(arm_l)
    arm_l.parent = root
    arm_l.location = (-0.54, 0, 1.48)
    create_cylinder("ArmMesh_L", (-0.24, 0, -0.18), (0.13, 0.13, 0.26), (0, math.radians(48), 0), shirt_mat, parent=arm_l)
    create_sphere("Hand_L", (-0.46, 0, -0.36), (0.14, 0.13, 0.14), skin_mat, parent=arm_l)

    arm_r = bpy.data.objects.new("Arm_Pivot_R", None)
    bpy.context.collection.objects.link(arm_r)
    arm_r.parent = root
    arm_r.location = (0.54, 0, 1.48)
    create_cylinder("ArmMesh_R", (0.24, 0, -0.18), (0.13, 0.13, 0.26), (0, math.radians(-48), 0), shirt_mat, parent=arm_r)
    create_sphere("Hand_R", (0.46, 0, -0.36), (0.14, 0.13, 0.14), skin_mat, parent=arm_r)

    # Left & Right Leg Pivots
    leg_l = bpy.data.objects.new("Leg_Pivot_L", None)
    bpy.context.collection.objects.link(leg_l)
    leg_l.parent = root
    leg_l.location = (-0.24, 0, 0.65)
    create_cylinder("LegMesh_L", (0, 0, -0.26), (0.16, 0.16, 0.26), (0, 0, 0), overall_mat, parent=leg_l)
    create_sphere("Shoe_L", (0, -0.08, -0.54), (0.18, 0.26, 0.13), shoe_mat, parent=leg_l)

    leg_r = bpy.data.objects.new("Leg_Pivot_R", None)
    bpy.context.collection.objects.link(leg_r)
    leg_r.parent = root
    leg_r.location = (0.24, 0, 0.65)
    create_cylinder("LegMesh_R", (0, 0, -0.26), (0.16, 0.16, 0.26), (0, 0, 0), overall_mat, parent=leg_r)
    create_sphere("Shoe_R", (0, -0.08, -0.54), (0.18, 0.26, 0.13), shoe_mat, parent=leg_r)

    return {
        "root": root,
        "neck": neck_pivot,
        "arm_l": arm_l,
        "arm_r": arm_r,
        "leg_l": leg_l,
        "leg_r": leg_r,
        "eyelids": eyelids,
        "mouth": mouth,
    }


def build_pet_rig():
    if "puppy" in PET_TYPE or "dog" in PET_TYPE:
        fur_col = (0.86, 0.62, 0.34, 1.0)
        ear_col = (0.45, 0.26, 0.12, 1.0)
    elif "kitten" in PET_TYPE or "cat" in PET_TYPE:
        fur_col = (1.0, 0.72, 0.38, 1.0)
        ear_col = (1.0, 0.55, 0.62, 1.0)
    elif "duck" in PET_TYPE or "bird" in PET_TYPE:
        fur_col = (1.0, 0.90, 0.15, 1.0)
        ear_col = (1.0, 0.52, 0.08, 1.0)
    else:
        fur_col = (0.98, 0.94, 1.0, 1.0)
        ear_col = (1.0, 0.65, 0.80, 1.0)

    fur_mat = make_material("PetFur", fur_col, roughness=0.45)
    ear_mat = make_material("PetEar", ear_col, roughness=0.4)
    pupil_mat = make_material("PetPupil", (0.05, 0.05, 0.08, 1.0), roughness=0.1)
    eye_white = make_material("PetEyeW", (1.0, 1.0, 1.0, 1.0), roughness=0.1)

    pet_root = bpy.data.objects.new("Pet_Root", None)
    bpy.context.collection.objects.link(pet_root)
    pet_root.location = (1.15, 0.25, 0.08)
    pet_root.rotation_euler = (0, 0, math.radians(-18))

    create_sphere("PetBody", (0, 0, 0.45), (0.36, 0.42, 0.38), fur_mat, parent=pet_root)
    create_sphere("PetHead", (0, -0.18, 0.92), (0.38, 0.36, 0.35), fur_mat, parent=pet_root)
    create_sphere("PetSnout", (0, -0.48, 0.86), (0.16, 0.14, 0.12), ear_mat, parent=pet_root)

    for side, ex in [("L", -0.15), ("R", 0.15)]:
        create_sphere(f"PetEyeW_{side}", (ex, -0.46, 0.98), (0.09, 0.06, 0.10), eye_white, parent=pet_root, subsurf=1)
        create_sphere(f"PetPupil_{side}", (ex, -0.50, 0.98), (0.05, 0.04, 0.06), pupil_mat, parent=pet_root, subsurf=1)

    ear_l = bpy.data.objects.new("PetEar_L", None)
    bpy.context.collection.objects.link(ear_l)
    ear_l.parent = pet_root
    ear_l.location = (-0.18, -0.15, 1.22)
    create_sphere("PetEarMesh_L", (0, 0, 0.26), (0.10, 0.07, 0.28), ear_mat, parent=ear_l)

    ear_r = bpy.data.objects.new("PetEar_R", None)
    bpy.context.collection.objects.link(ear_r)
    ear_r.parent = pet_root
    ear_r.location = (0.18, -0.15, 1.22)
    create_sphere("PetEarMesh_R", (0, 0, 0.26), (0.10, 0.07, 0.28), ear_mat, parent=ear_r)

    tail = create_sphere("PetTail", (0, 0.42, 0.48), (0.13, 0.13, 0.13), ear_mat, parent=pet_root, subsurf=1)

    return {"root": pet_root, "ear_l": ear_l, "ear_r": ear_r, "tail": tail}


def animate_characters(toddler, pet, sun_root, clouds):
    root = toddler["root"]
    neck = toddler["neck"]
    arm_l = toddler["arm_l"]
    arm_r = toddler["arm_r"]
    leg_l = toddler["leg_l"]
    leg_r = toddler["leg_r"]
    mouth = toddler["mouth"]
    eyelids = toddler["eyelids"]

    pet_root = pet["root"]
    ear_l = pet["ear_l"]
    ear_r = pet["ear_r"]
    tail = pet["tail"]

    step = 2
    for f in range(1, TOTAL_FRAMES + 2, step):
        t = (f - 1) / FPS
        beat = t * 2.0 * math.pi * 1.6

        # 1. Toddler bounce / jump
        bounce = abs(math.sin(beat)) * 0.24
        side_sway = math.sin(beat * 0.5) * 0.18
        root.location = (-0.65 + side_sway, 0.0, 0.08 + bounce)
        root.rotation_euler = (0.0, math.sin(beat * 0.5) * 0.08, math.sin(beat * 0.5) * 0.22)
        root.keyframe_insert(data_path="location", frame=f)
        root.keyframe_insert(data_path="rotation_euler", frame=f)

        # 2. Head nod & tilt
        neck.rotation_euler = (math.sin(beat) * 0.12, math.cos(beat * 0.5) * 0.14, 0.0)
        neck.keyframe_insert(data_path="rotation_euler", frame=f)

        # 3. Singing mouth open/close
        mouth_open = 0.05 + abs(math.sin(beat * 1.5)) * 0.09
        mouth.scale = (0.15, 0.07, mouth_open)
        mouth.keyframe_insert(data_path="scale", frame=f)

        # 4. Blinking every ~2.5 seconds
        cycle_pos = t % 2.6
        lid_z = 0.17 if cycle_pos < 0.16 else 0.01
        for lid in eyelids:
            lid.scale = (0.16, 0.10, lid_z)
            lid.keyframe_insert(data_path="scale", frame=f)

        # 5. Arms choreography
        if ACTION == "clap_bounce":
            arm_l.rotation_euler = (math.radians(-45), math.radians(-25 + math.sin(beat * 2) * 28), math.radians(35))
            arm_r.rotation_euler = (math.radians(-45), math.radians(25 - math.sin(beat * 2) * 28), math.radians(-35))
        elif ACTION == "dance_spin":
            arm_l.rotation_euler = (0.0, math.radians(-55 + math.sin(beat) * 35), math.radians(20))
            arm_r.rotation_euler = (0.0, math.radians(55 + math.sin(beat) * 35), math.radians(-20))
        else:
            arm_l.rotation_euler = (0.0, math.radians(-65 + math.sin(beat) * 32), 0.0)
            arm_r.rotation_euler = (0.0, math.radians(35 + math.cos(beat) * 25), 0.0)
        arm_l.keyframe_insert(data_path="rotation_euler", frame=f)
        arm_r.keyframe_insert(data_path="rotation_euler", frame=f)

        # 6. Legs marching / jumping kick
        leg_l.rotation_euler = (math.sin(beat) * 0.38, 0.0, 0.0)
        leg_r.rotation_euler = (-math.sin(beat) * 0.38, 0.0, 0.0)
        leg_l.keyframe_insert(data_path="rotation_euler", frame=f)
        leg_r.keyframe_insert(data_path="rotation_euler", frame=f)

        # 7. Pet hopping & ear flopping
        pet_hop = abs(math.cos(beat)) * 0.28
        pet_root.location = (1.15, 0.25, 0.08 + pet_hop)
        pet_root.rotation_euler = (0.0, 0.0, math.radians(-18) + math.sin(beat * 0.5) * 0.20)
        pet_root.keyframe_insert(data_path="location", frame=f)
        pet_root.keyframe_insert(data_path="rotation_euler", frame=f)

        ear_l.rotation_euler = (math.sin(beat * 1.5) * 0.25, 0.0, 0.0)
        ear_r.rotation_euler = (-math.sin(beat * 1.5) * 0.25, 0.0, 0.0)
        ear_l.keyframe_insert(data_path="rotation_euler", frame=f)
        ear_r.keyframe_insert(data_path="rotation_euler", frame=f)

        tail.location = (math.sin(beat * 3) * 0.08, 0.42, 0.48)
        tail.keyframe_insert(data_path="location", frame=f)

        # 8. Sun spin & clouds drift
        sun_root.rotation_euler = (0.0, t * 0.35, 0.0)
        sun_root.keyframe_insert(data_path="rotation_euler", frame=f)
        for idx, c in enumerate(clouds):
            cx, cy, cz = c.location
            c.location = (cx + 0.012, cy, cz)
            c.keyframe_insert(data_path="location", frame=f)


def setup_camera_and_render():
    scene = bpy.context.scene
    scene.frame_start = 1
    scene.frame_end = TOTAL_FRAMES
    scene.render.fps = FPS
    scene.render.resolution_x = 1280
    scene.render.resolution_y = 720
    scene.render.resolution_percentage = 100

    available_engines = [
        e.identifier for e in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items
    ]
    if "BLENDER_EEVEE_NEXT" in available_engines:
        scene.render.engine = "BLENDER_EEVEE_NEXT"
    elif "BLENDER_EEVEE" in available_engines:
        scene.render.engine = "BLENDER_EEVEE"
    else:
        scene.render.engine = "CYCLES"

    if hasattr(scene, "eevee"):
        scene.eevee.taa_render_samples = 8

    # Camera with smooth 3D dolly/arc
    bpy.ops.object.camera_add(location=(0.0, -5.8, 1.85), rotation=(math.radians(82), 0.0, 0.0))
    cam = bpy.context.active_object
    cam.data.lens = 35.0
    scene.camera = cam

    for f in [1, TOTAL_FRAMES]:
        prog = (f - 1) / max(1, TOTAL_FRAMES - 1)
        if SCENE_IDX % 2 == 1:
            cam.location = (-0.35 + prog * 0.70, -5.9 + prog * 0.75, 1.82 + prog * 0.15)
            cam.rotation_euler = (math.radians(82), 0.0, math.radians(-3.5 + prog * 7.0))
        else:
            cam.location = (0.35 - prog * 0.70, -5.2 - prog * 0.65, 1.95 - prog * 0.12)
            cam.rotation_euler = (math.radians(82), 0.0, math.radians(3.5 - prog * 7.0))
        cam.keyframe_insert(data_path="location", frame=f)
        cam.keyframe_insert(data_path="rotation_euler", frame=f)

    # Save thumbnail frame first
    if OUT_THUMB:
        scene.frame_set(max(1, TOTAL_FRAMES // 3))
        scene.render.image_settings.file_format = "PNG"
        scene.render.filepath = OUT_THUMB
        bpy.ops.render.render(write_still=True)

    # Render animated MP4 directly
    scene.render.image_settings.file_format = "FFMPEG"
    scene.render.ffmpeg.format = "MPEG4"
    scene.render.ffmpeg.codec = "H264"
    scene.render.ffmpeg.constant_rate_factor = "MEDIUM"
    scene.render.ffmpeg.ffmpeg_preset = "REALTIME"
    scene.render.filepath = OUT_VIDEO
    bpy.ops.render.render(animation=True)


def main():
    clear_scene()
    setup_world_and_lights()
    sun_root, clouds = build_environment()
    toddler = build_toddler_rig()
    pet = build_pet_rig()
    animate_characters(toddler, pet, sun_root, clouds)
    setup_camera_and_render()


if __name__ == "__main__":
    main()
