import os
import sys
import json
import math
import bpy

argv = sys.argv
if "--" in argv:
    argv = argv[argv.index("--") + 1:]
else:
    argv = []

CONFIG_PATH = argv[0]
with open(CONFIG_PATH, "r", encoding="utf-8") as f:
    CFG = json.load(f)

FPS = int(CFG.get("fps", 15))
DURATION = float(CFG.get("duration", 5.0))
TOTAL_FRAMES = max(15, int(DURATION * FPS))
ACTION = CFG.get("action", "jump_wave")
SCENE_IDX = int(CFG.get("scene_idx", 1))
OUT_FRAME_PREFIX = CFG["out_frame_prefix"]
OUT_THUMB = CFG.get("out_thumb", "")

SHIRT_COLOR = CFG.get("shirt_color", [1.0, 0.78, 0.05, 1.0])
OVERALL_COLOR = CFG.get("overall_color", [0.10, 0.42, 0.92, 1.0])
PET_TYPE = CFG.get("pet_type", "bunny").lower()


def clear_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def make_material(name, color, roughness=0.42, specular=0.35, emission_strength=0.0):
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


def smooth_and_subsurf(obj, levels=1):
    if obj.data and hasattr(obj.data, "polygons"):
        for poly in obj.data.polygons:
            poly.use_smooth = True
    if levels > 0:
        mod = obj.modifiers.new(name="Subsurf", type="SUBSURF")
        mod.levels = levels
        mod.render_levels = levels


def create_sphere(name, loc, scale, mat, parent=None, subsurf=1):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=24, ring_count=16, location=loc)
    obj = bpy.context.active_object
    obj.name = name
    obj.scale = scale
    obj.data.materials.append(mat)
    smooth_and_subsurf(obj, subsurf)
    if parent:
        obj.parent = parent
    return obj


def create_cylinder(name, loc, scale, rot, mat, parent=None, subsurf=0):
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
    bpy.ops.mesh.primitive_cone_add(vertices=18, location=loc, rotation=rot)
    obj = bpy.context.active_object
    obj.name = name
    obj.scale = scale
    obj.data.materials.append(mat)
    smooth_and_subsurf(obj, 0)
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
        bg.inputs["Color"].default_value = (0.32, 0.68, 0.98, 1.0)
        bg.inputs["Strength"].default_value = 0.85

    # Balanced warm key sun light (no overexposure)
    bpy.ops.object.light_add(type="SUN", location=(6.0, -7.0, 10.0))
    sun = bpy.context.active_object
    sun.data.energy = 1.65
    sun.data.color = (1.0, 0.96, 0.88)
    sun.data.use_shadow = False
    sun.rotation_euler = (math.radians(48), math.radians(15), math.radians(35))

    # Gentle cool fill light
    bpy.ops.object.light_add(type="AREA", location=(-5.0, -5.0, 5.0))
    fill = bpy.context.active_object
    fill.data.energy = 55.0
    fill.data.size = 6.0
    fill.data.color = (0.82, 0.92, 1.0)
    fill.data.use_shadow = False
    fill.rotation_euler = (math.radians(65), 0.0, math.radians(-40))


def build_environment():
    grass_mat = make_material("GrassMat", (0.16, 0.66, 0.22, 1.0), roughness=0.72)
    hill_mat = make_material("HillMat", (0.11, 0.56, 0.18, 1.0), roughness=0.75)
    path_mat = make_material("PathMat", (0.94, 0.80, 0.48, 1.0), roughness=0.78)
    sun_mat = make_material("SunMat", (1.0, 0.82, 0.08, 1.0), roughness=0.25, emission_strength=1.1)
    cloud_mat = make_material("CloudMat", (0.98, 0.99, 1.0, 1.0), roughness=0.55, emission_strength=0.12)
    wood_mat = make_material("WoodMat", (0.90, 0.87, 0.80, 1.0), roughness=0.55)

    create_sphere("Ground", (0, 0, -4.8), (20.0, 20.0, 5.0), grass_mat, subsurf=0)
    create_sphere("HillLeft", (-8.5, 11.0, -1.0), (7.5, 5.5, 4.0), hill_mat, subsurf=0)
    create_sphere("HillRight", (8.8, 12.0, -0.8), (8.0, 6.0, 4.4), hill_mat, subsurf=0)
    create_cylinder("StagePad", (0, 0, 0.02), (3.8, 2.8, 0.06), (0, 0, 0), path_mat, subsurf=0)

    # Smiling 3D Sun positioned cleanly inside top-right sky
    sun_root = bpy.data.objects.new("SmilingSun", None)
    bpy.context.collection.objects.link(sun_root)
    sun_root.location = (4.2, 10.5, 3.85)
    create_sphere("SunCore", (0, 0, 0), (0.85, 0.35, 0.85), sun_mat, parent=sun_root, subsurf=0)
    for r in range(8):
        ang = r * (math.pi / 4.0)
        rx = math.cos(ang) * 1.18
        rz = math.sin(ang) * 1.18
        create_cone(
            f"SunRay_{r}",
            (rx, 0, rz),
            (0.18, 0.18, 0.28),
            (0, -ang + math.pi / 2, 0),
            sun_mat,
            parent=sun_root,
        )

    clouds = []
    cloud_positions = [(-4.8, 10.5, 3.6), (-0.4, 11.5, 4.1), (6.4, 10.0, 3.4)]
    for idx, pos in enumerate(cloud_positions):
        c_root = bpy.data.objects.new(f"Cloud_{idx}", None)
        bpy.context.collection.objects.link(c_root)
        c_root.location = pos
        create_sphere(f"C_{idx}_1", (0, 0, 0), (1.0, 0.55, 0.62), cloud_mat, parent=c_root, subsurf=0)
        create_sphere(f"C_{idx}_2", (-0.72, 0.1, -0.08), (0.72, 0.45, 0.48), cloud_mat, parent=c_root, subsurf=0)
        create_sphere(f"C_{idx}_3", (0.76, 0.1, -0.08), (0.76, 0.45, 0.50), cloud_mat, parent=c_root, subsurf=0)
        clouds.append(c_root)

    flower_colors = [
        (0.96, 0.18, 0.42, 1.0),
        (0.98, 0.56, 0.06, 1.0),
        (0.58, 0.20, 0.94, 1.0),
        (0.10, 0.78, 0.90, 1.0),
    ]
    stem_mat = make_material("StemMat", (0.12, 0.56, 0.16, 1.0), roughness=0.55)
    center_mat = make_material("FlowerCenterMat", (1.0, 0.84, 0.08, 1.0), roughness=0.35)

    flower_spots = [(-3.2, 1.4), (-2.5, 2.5), (3.1, 1.5), (2.4, 2.6), (-3.8, -0.2), (3.7, -0.2)]
    for idx, (fx, fy) in enumerate(flower_spots):
        f_root = bpy.data.objects.new(f"Flower_{idx}", None)
        bpy.context.collection.objects.link(f_root)
        f_root.location = (fx, fy, 0.04)
        petal_mat = make_material(f"Petal_{idx}", flower_colors[idx % len(flower_colors)], roughness=0.35)
        create_cylinder(f"Stem_{idx}", (0, 0, 0.32), (0.05, 0.05, 0.32), (0, 0, 0), stem_mat, parent=f_root, subsurf=0)
        create_sphere(f"FCenter_{idx}", (0, -0.05, 0.66), (0.16, 0.10, 0.16), center_mat, parent=f_root, subsurf=0)
        for p in range(5):
            ang = p * (2 * math.pi / 5.0)
            create_sphere(
                f"Petal_{idx}_{p}",
                (math.cos(ang) * 0.22, -0.04, 0.66 + math.sin(ang) * 0.22),
                (0.14, 0.07, 0.14),
                petal_mat,
                parent=f_root,
                subsurf=0,
            )

    for i in range(-7, 8):
        px = i * 0.95
        create_cylinder(f"FencePost_{i}", (px, 5.2, 0.50), (0.10, 0.05, 0.50), (0, 0, 0), wood_mat, subsurf=0)
    create_cylinder("FenceRail1", (0, 5.2, 0.70), (0.05, 7.0, 0.04), (0, math.pi / 2, 0), wood_mat, subsurf=0)
    create_cylinder("FenceRail2", (0, 5.2, 0.32), (0.05, 7.0, 0.04), (0, math.pi / 2, 0), wood_mat, subsurf=0)

    return sun_root, clouds


def build_toddler_rig():
    skin_mat = make_material("SkinMat", (0.98, 0.74, 0.58, 1.0), roughness=0.48, specular=0.25)
    shirt_mat = make_material("ShirtMat", SHIRT_COLOR, roughness=0.5)
    overall_mat = make_material("OverallMat", OVERALL_COLOR, roughness=0.55)
    hair_mat = make_material("HairMat", (0.18, 0.10, 0.05, 1.0), roughness=0.45)
    eye_white = make_material("EyeWhite", (1.0, 1.0, 1.0, 1.0), roughness=0.15, specular=0.7)
    pupil_mat = make_material("PupilMat", (0.05, 0.06, 0.10, 1.0), roughness=0.1, specular=0.8)
    cheek_mat = make_material("CheekMat", (0.96, 0.42, 0.48, 1.0), roughness=0.55)
    mouth_mat = make_material("MouthMat", (0.85, 0.18, 0.25, 1.0), roughness=0.35)
    shoe_mat = make_material("ShoeMat", (0.92, 0.15, 0.15, 1.0), roughness=0.35)
    sole_mat = make_material("SoleMat", (0.96, 0.96, 0.96, 1.0), roughness=0.45)
    button_mat = make_material("ButtonMat", (1.0, 0.88, 0.12, 1.0), roughness=0.3)

    root = bpy.data.objects.new("Toddler_Root", None)
    bpy.context.collection.objects.link(root)
    root.location = (-0.80, 0.0, 0.06)

    # Torso & Overalls
    create_sphere("Torso", (0, 0, 1.15), (0.54, 0.44, 0.58), shirt_mat, parent=root, subsurf=1)
    create_sphere("Overalls", (0, 0, 0.96), (0.56, 0.46, 0.42), overall_mat, parent=root, subsurf=1)
    create_sphere("BtnL", (-0.21, -0.42, 1.22), (0.055, 0.035, 0.055), button_mat, parent=root, subsurf=0)
    create_sphere("BtnR", (0.21, -0.42, 1.22), (0.055, 0.035, 0.055), button_mat, parent=root, subsurf=0)

    # Neck & Head Pivot
    neck_pivot = bpy.data.objects.new("Neck_Pivot", None)
    bpy.context.collection.objects.link(neck_pivot)
    neck_pivot.parent = root
    neck_pivot.location = (0, 0, 1.68)

    create_sphere("Head", (0, 0, 0.52), (0.62, 0.56, 0.58), skin_mat, parent=neck_pivot, subsurf=1)
    # Cute Hair Cap, Front Bangs & Top Curl
    create_sphere("HairBack", (0, 0.10, 0.64), (0.64, 0.55, 0.54), hair_mat, parent=neck_pivot, subsurf=1)
    create_sphere("HairBangL", (-0.22, -0.38, 0.92), (0.24, 0.18, 0.14), hair_mat, parent=neck_pivot, subsurf=1)
    create_sphere("HairBangR", (0.20, -0.39, 0.93), (0.26, 0.18, 0.14), hair_mat, parent=neck_pivot, subsurf=1)
    create_sphere("HairCurl", (0.04, -0.10, 1.14), (0.18, 0.16, 0.15), hair_mat, parent=neck_pivot, subsurf=1)

    # Ears
    create_sphere("EarL", (-0.60, 0.0, 0.50), (0.13, 0.09, 0.15), skin_mat, parent=neck_pivot, subsurf=0)
    create_sphere("EarR", (0.60, 0.0, 0.50), (0.13, 0.09, 0.15), skin_mat, parent=neck_pivot, subsurf=0)

    # Eyes, Eyebrows & Blinking Eyelids
    eyelids = []
    for side, ex in [("L", -0.22), ("R", 0.22)]:
        create_sphere(f"EyeW_{side}", (ex, -0.49, 0.58), (0.14, 0.08, 0.16), eye_white, parent=neck_pivot, subsurf=0)
        create_sphere(f"Pupil_{side}", (ex, -0.54, 0.58), (0.085, 0.055, 0.10), pupil_mat, parent=neck_pivot, subsurf=0)
        create_sphere(f"Glint_{side}", (ex - 0.025, -0.58, 0.62), (0.028, 0.02, 0.028), eye_white, parent=neck_pivot, subsurf=0)
        create_sphere(f"Brow_{side}", (ex, -0.51, 0.77), (0.11, 0.04, 0.028), hair_mat, parent=neck_pivot, subsurf=0)
        lid = create_sphere(f"Eyelid_{side}", (ex, -0.51, 0.58), (0.15, 0.09, 0.01), skin_mat, parent=neck_pivot, subsurf=0)
        eyelids.append(lid)

    # Cheeks, Cute Small Nose & Lower Smiling Mouth
    create_sphere("CheekL", (-0.34, -0.45, 0.41), (0.11, 0.05, 0.07), cheek_mat, parent=neck_pivot, subsurf=0)
    create_sphere("CheekR", (0.34, -0.45, 0.41), (0.11, 0.05, 0.07), cheek_mat, parent=neck_pivot, subsurf=0)
    create_sphere("Nose", (0, -0.56, 0.46), (0.055, 0.055, 0.045), skin_mat, parent=neck_pivot, subsurf=0)
    mouth = create_sphere("Mouth", (0, -0.52, 0.27), (0.10, 0.05, 0.045), mouth_mat, parent=neck_pivot, subsurf=0)

    # Left & Right Arms (angled slightly forward so hands never clip torso)
    arm_l = bpy.data.objects.new("Arm_Pivot_L", None)
    bpy.context.collection.objects.link(arm_l)
    arm_l.parent = root
    arm_l.location = (-0.54, -0.05, 1.46)
    create_cylinder("ArmMesh_L", (-0.22, -0.06, -0.18), (0.13, 0.13, 0.25), (math.radians(15), math.radians(46), 0), shirt_mat, parent=arm_l)
    create_sphere("Hand_L", (-0.43, -0.12, -0.36), (0.13, 0.12, 0.13), skin_mat, parent=arm_l, subsurf=1)

    arm_r = bpy.data.objects.new("Arm_Pivot_R", None)
    bpy.context.collection.objects.link(arm_r)
    arm_r.parent = root
    arm_r.location = (0.54, -0.05, 1.46)
    create_cylinder("ArmMesh_R", (0.22, -0.06, -0.18), (0.13, 0.13, 0.25), (math.radians(15), math.radians(-46), 0), shirt_mat, parent=arm_r)
    create_sphere("Hand_R", (0.43, -0.12, -0.36), (0.13, 0.12, 0.13), skin_mat, parent=arm_r, subsurf=1)

    # Left & Right Legs + Red Sneakers with White Soles
    leg_l = bpy.data.objects.new("Leg_Pivot_L", None)
    bpy.context.collection.objects.link(leg_l)
    leg_l.parent = root
    leg_l.location = (-0.23, 0, 0.65)
    create_cylinder("LegMesh_L", (0, 0, -0.25), (0.16, 0.16, 0.25), (0, 0, 0), overall_mat, parent=leg_l)
    create_sphere("Shoe_L", (0, -0.08, -0.52), (0.18, 0.26, 0.12), shoe_mat, parent=leg_l, subsurf=1)
    create_sphere("Sole_L", (0, -0.08, -0.60), (0.185, 0.265, 0.045), sole_mat, parent=leg_l, subsurf=0)

    leg_r = bpy.data.objects.new("Leg_Pivot_R", None)
    bpy.context.collection.objects.link(leg_r)
    leg_r.parent = root
    leg_r.location = (0.23, 0, 0.65)
    create_cylinder("LegMesh_R", (0, 0, -0.25), (0.16, 0.16, 0.25), (0, 0, 0), overall_mat, parent=leg_r)
    create_sphere("Shoe_R", (0, -0.08, -0.52), (0.18, 0.26, 0.12), shoe_mat, parent=leg_r, subsurf=1)
    create_sphere("Sole_R", (0, -0.08, -0.60), (0.185, 0.265, 0.045), sole_mat, parent=leg_r, subsurf=0)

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
        fur_col = (0.84, 0.58, 0.30, 1.0)
        ear_col = (0.42, 0.24, 0.10, 1.0)
    elif "kitten" in PET_TYPE or "cat" in PET_TYPE:
        fur_col = (0.98, 0.68, 0.32, 1.0)
        ear_col = (0.98, 0.52, 0.60, 1.0)
    elif "duck" in PET_TYPE or "bird" in PET_TYPE:
        fur_col = (0.98, 0.86, 0.12, 1.0)
        ear_col = (0.98, 0.48, 0.06, 1.0)
    else:
        fur_col = (0.96, 0.92, 0.98, 1.0)
        ear_col = (0.98, 0.60, 0.76, 1.0)

    fur_mat = make_material("PetFur", fur_col, roughness=0.48)
    ear_mat = make_material("PetEar", ear_col, roughness=0.42)
    nose_mat = make_material("PetNose", (0.95, 0.40, 0.52, 1.0), roughness=0.35)
    pupil_mat = make_material("PetPupil", (0.05, 0.05, 0.08, 1.0), roughness=0.1)
    eye_white = make_material("PetEyeW", (1.0, 1.0, 1.0, 1.0), roughness=0.12)

    pet_root = bpy.data.objects.new("Pet_Root", None)
    bpy.context.collection.objects.link(pet_root)
    pet_root.location = (1.15, 0.20, 0.06)
    pet_root.rotation_euler = (0, 0, math.radians(-16))

    create_sphere("PetBody", (0, 0, 0.46), (0.36, 0.40, 0.38), fur_mat, parent=pet_root, subsurf=1)
    create_sphere("PetBelly", (0, -0.24, 0.44), (0.24, 0.20, 0.26), ear_mat, parent=pet_root, subsurf=0)
    create_sphere("PetHead", (0, -0.16, 0.92), (0.38, 0.35, 0.34), fur_mat, parent=pet_root, subsurf=1)
    create_sphere("PetNose", (0, -0.49, 0.88), (0.07, 0.05, 0.05), nose_mat, parent=pet_root, subsurf=0)

    # Cute Bunny Feet
    create_sphere("PetFootL", (-0.18, -0.18, 0.08), (0.12, 0.18, 0.08), fur_mat, parent=pet_root, subsurf=0)
    create_sphere("PetFootR", (0.18, -0.18, 0.08), (0.12, 0.18, 0.08), fur_mat, parent=pet_root, subsurf=0)

    for side, ex in [("L", -0.15), ("R", 0.15)]:
        create_sphere(f"PetEyeW_{side}", (ex, -0.45, 0.98), (0.09, 0.06, 0.10), eye_white, parent=pet_root, subsurf=0)
        create_sphere(f"PetPupil_{side}", (ex, -0.49, 0.98), (0.055, 0.04, 0.065), pupil_mat, parent=pet_root, subsurf=0)

    ear_l = bpy.data.objects.new("PetEar_L", None)
    bpy.context.collection.objects.link(ear_l)
    ear_l.parent = pet_root
    ear_l.location = (-0.17, -0.14, 1.20)
    create_sphere("PetEarMesh_L", (0, 0, 0.26), (0.10, 0.07, 0.28), fur_mat, parent=ear_l, subsurf=1)
    create_sphere("PetEarInner_L", (0, -0.04, 0.26), (0.055, 0.04, 0.20), ear_mat, parent=ear_l, subsurf=0)

    ear_r = bpy.data.objects.new("PetEar_R", None)
    bpy.context.collection.objects.link(ear_r)
    ear_r.parent = pet_root
    ear_r.location = (0.17, -0.14, 1.20)
    create_sphere("PetEarMesh_R", (0, 0, 0.26), (0.10, 0.07, 0.28), fur_mat, parent=ear_r, subsurf=1)
    create_sphere("PetEarInner_R", (0, -0.04, 0.26), (0.055, 0.04, 0.20), ear_mat, parent=ear_r, subsurf=0)

    tail = create_sphere("PetTail", (0, 0.40, 0.46), (0.13, 0.13, 0.13), ear_mat, parent=pet_root, subsurf=0)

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

        bounce = abs(math.sin(beat)) * 0.22
        side_sway = math.sin(beat * 0.5) * 0.16
        root.location = (-0.80 + side_sway, 0.0, 0.06 + bounce)
        root.rotation_euler = (0.0, math.sin(beat * 0.5) * 0.06, math.sin(beat * 0.5) * 0.18)
        root.keyframe_insert(data_path="location", frame=f)
        root.keyframe_insert(data_path="rotation_euler", frame=f)

        neck.rotation_euler = (math.sin(beat) * 0.10, math.cos(beat * 0.5) * 0.12, 0.0)
        neck.keyframe_insert(data_path="rotation_euler", frame=f)

        mouth_open = 0.035 + abs(math.sin(beat * 1.5)) * 0.055
        mouth.scale = (0.10, 0.05, mouth_open)
        mouth.keyframe_insert(data_path="scale", frame=f)

        cycle_pos = t % 2.6
        lid_z = 0.16 if cycle_pos < 0.16 else 0.01
        for lid in eyelids:
            lid.scale = (0.15, 0.09, lid_z)
            lid.keyframe_insert(data_path="scale", frame=f)

        # Clean forward-angled arm movements (zero torso clipping)
        if ACTION == "clap_bounce":
            arm_l.rotation_euler = (math.radians(-55), math.radians(-18 + math.sin(beat * 2) * 18), math.radians(28))
            arm_r.rotation_euler = (math.radians(-55), math.radians(18 - math.sin(beat * 2) * 18), math.radians(-28))
        elif ACTION == "dance_spin":
            arm_l.rotation_euler = (math.radians(-20), math.radians(-48 + math.sin(beat) * 28), math.radians(15))
            arm_r.rotation_euler = (math.radians(-20), math.radians(48 + math.sin(beat) * 28), math.radians(-15))
        else:
            arm_l.rotation_euler = (math.radians(-25), math.radians(-58 + math.sin(beat) * 26), 0.0)
            arm_r.rotation_euler = (math.radians(-15), math.radians(28 + math.cos(beat) * 20), 0.0)
        arm_l.keyframe_insert(data_path="rotation_euler", frame=f)
        arm_r.keyframe_insert(data_path="rotation_euler", frame=f)

        leg_l.rotation_euler = (math.sin(beat) * 0.34, 0.0, 0.0)
        leg_r.rotation_euler = (-math.sin(beat) * 0.34, 0.0, 0.0)
        leg_l.keyframe_insert(data_path="rotation_euler", frame=f)
        leg_r.keyframe_insert(data_path="rotation_euler", frame=f)

        pet_hop = abs(math.cos(beat)) * 0.26
        pet_root.location = (1.15, 0.20, 0.06 + pet_hop)
        pet_root.rotation_euler = (0.0, 0.0, math.radians(-16) + math.sin(beat * 0.5) * 0.18)
        pet_root.keyframe_insert(data_path="location", frame=f)
        pet_root.keyframe_insert(data_path="rotation_euler", frame=f)

        ear_l.rotation_euler = (math.sin(beat * 1.5) * 0.22, 0.0, 0.0)
        ear_r.rotation_euler = (-math.sin(beat * 1.5) * 0.22, 0.0, 0.0)
        ear_l.keyframe_insert(data_path="rotation_euler", frame=f)
        ear_r.keyframe_insert(data_path="rotation_euler", frame=f)

        tail.location = (math.sin(beat * 3) * 0.07, 0.40, 0.46)
        tail.keyframe_insert(data_path="location", frame=f)

        sun_root.rotation_euler = (0.0, t * 0.35, 0.0)
        sun_root.keyframe_insert(data_path="rotation_euler", frame=f)
        for c in clouds:
            cx, cy, cz = c.location
            c.location = (cx + 0.014, cy, cz)
            c.keyframe_insert(data_path="location", frame=f)


def setup_camera_and_render():
    scene = bpy.context.scene
    scene.frame_start = 1
    scene.frame_end = TOTAL_FRAMES
    scene.render.fps = FPS
    scene.render.resolution_x = 854
    scene.render.resolution_y = 480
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
        scene.eevee.taa_render_samples = 2
        if hasattr(scene.eevee, "use_raytracing"):
            scene.eevee.use_raytracing = False

    if hasattr(scene, "view_settings"):
        scene.view_settings.view_transform = "Standard"

    # Full-body wide camera framing (head-to-toe + bunny + sun clearly visible)
    bpy.ops.object.camera_add(location=(0.0, -8.5, 1.85), rotation=(math.radians(87), 0.0, 0.0))
    cam = bpy.context.active_object
    cam.data.lens = 32.0
    scene.camera = cam

    for f in [1, TOTAL_FRAMES]:
        prog = (f - 1) / max(1, TOTAL_FRAMES - 1)
        if SCENE_IDX % 2 == 1:
            cam.location = (-0.30 + prog * 0.60, -8.6 + prog * 0.65, 1.85 + prog * 0.10)
            cam.rotation_euler = (math.radians(87), 0.0, math.radians(-2.5 + prog * 5.0))
        else:
            cam.location = (0.30 - prog * 0.60, -8.0 - prog * 0.60, 1.92 - prog * 0.08)
            cam.rotation_euler = (math.radians(87), 0.0, math.radians(2.5 - prog * 5.0))
        cam.keyframe_insert(data_path="location", frame=f)
        cam.keyframe_insert(data_path="rotation_euler", frame=f)

    if OUT_THUMB:
        scene.frame_set(max(1, TOTAL_FRAMES // 3))
        scene.render.image_settings.file_format = "PNG"
        scene.render.use_file_extension = False
        scene.render.filepath = OUT_THUMB
        bpy.ops.render.render(write_still=True)

    os.makedirs(os.path.dirname(OUT_FRAME_PREFIX), exist_ok=True)
    scene.render.image_settings.file_format = "JPEG"
    scene.render.image_settings.quality = 90
    scene.render.use_file_extension = True
    scene.render.filepath = OUT_FRAME_PREFIX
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
