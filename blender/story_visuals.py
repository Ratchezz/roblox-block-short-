"""Procedural story effects and props, applied after the host's action is staged."""
from __future__ import annotations

import math
import random

import bmesh
import bpy
from mathutils import Matrix, Vector

from build_host import FPS, bm_sphere, box, coll, col, cyl, mat, mesh_obj, text, translucent, tube
from rig_util import ActionWriter

ORIGIN = (0, 0, 0)
STORY_COLLECTION = "Scene story visuals"
FART_ACTIONS = {"fart", "fart_loop"}
_crowd_rest = {}
_sun_rest = {}
_effect_world = None


def pose_point(rig, bone, offset=ORIGIN):
    pb = rig.pose.bones[bone]
    return rig.matrix_world @ pb.matrix @ (pb.bone.matrix_local.to_3x3().inverted() @ Vector(offset))


def anchor(collection, name, rig=None, bone="", offset=ORIGIN, tail=0):
    root = bpy.data.objects.new(name, None)
    collection.objects.link(root)
    root.location = offset
    if rig:
        follow = root.constraints.new("COPY_LOCATION")
        follow.target, follow.subtarget = rig, bone
        follow.head_tail = tail
        follow.use_offset = True
    return root


def sphere(name, size, position, material, collection, resolution=(12, 8)):
    return mesh_obj(name, bm_sphere(size, position, *resolution), collection, material, smooth=True)


def set_key(ob, channel, value, frame):
    setattr(ob, channel, value)
    ob.keyframe_insert(channel, frame=frame)


def fade_key(ob, alpha, frame):
    ob.color = (1, 1, 1, alpha)
    ob.keyframe_insert("color", index=3, frame=frame)


def reset(scene):
    global _effect_world
    previous = bpy.data.collections.get(STORY_COLLECTION)
    if previous:
        bpy.data.batch_remove(ids=[*previous.objects, previous])
    if _effect_world and scene.world != _effect_world:
        bpy.data.worlds.remove(_effect_world)
        _effect_world = None
    for sun, (rotation, energy) in _sun_rest.items():
        sun.animation_data_clear()
        sun.data.animation_data_clear()
        sun.rotation_euler, sun.data.energy = rotation, energy
    _sun_rest.clear()
    fade = bpy.data.materials["Earth atmosphere"].node_tree
    fade.animation_data_clear()
    fade.nodes["Atmosphere fade"].inputs[1].default_value = 0.85
    return coll(STORY_COLLECTION)


def puff_frames(action, strip_start, scale, n, fx):
    act = bpy.data.actions[action]
    offsets = act.get("fart_frames", [])
    if not offsets:
        return [max(1, round(n * 0.25))] if "fart_cloud" in fx else []
    period = int(act["length"]) if act["kind"] == "loop" else n
    return [start + round(offset * scale) for start in range(strip_start, n + 1, period) for offset in offsets
            if start + round(offset * scale) <= n]


def jolt(rig, frame):
    writer = ActionWriter(rig, "_story_puff_jolt")
    writer.act.use_fake_user = False
    for f, hip, bend, squint, smile in ((1, 0, 0, 1, 0), (4, -0.046, 8, 0.23, -0.59),
                                         (6, 0.064, 11, 0.13, -0.32), (11, 0.012, -4, 0.17, 0.86),
                                         (18, 0, 0, 1, 0)):
        writer.loc("hips", f, (0, 0, hip))
        writer.rot("chest", f, (bend, 0, 0))
        writer.loc("mouth_ctrl", f, (smile, 0, 0))
        for side in (".L", ".R"):
            writer.scale("eye" + side, f, (1, squint, 1))
    action = writer.finish()
    track = rig.animation_data.nla_tracks.new()
    track.name = "Puff reaction"
    strip = track.strips.new("puff reaction", frame - 5, action)
    strip.action_slot = action.slots[0]
    strip.extrapolation = "NOTHING"
    strip.blend_type = "COMBINE"


def fart_cloud(scene, rig, collection, frames, seed):
    rng = random.Random(seed)
    gas = translucent("Host puff", "#9BD96A", 0.72, rough=0.84, emit=0.26)
    paths = ((-0.81, 0.59, 0.33), (0.79, 0.58, 0.31), (-0.56, 0.82, 0.73), (0.60, 0.88, 0.69),
             (-0.22, 1.07, 0.56), (0.18, 1.16, 0.47), (0.09, 1.04, -0.05), (-0.18, 0.92, 0.08))
    for frame in frames:
        scene.frame_set(frame)
        rear = pose_point(rig, "hips", (0, 0.27, 0.055))
        facing = rig.pose.bones["root"].matrix @ rig.data.bones["root"].matrix_local.inverted()
        for i, route in enumerate(paths):
            size = rng.uniform(0.19, 0.30)
            ob = sphere("Gas puff", (size, size * 1.14, size * 0.91), ORIGIN, gas, collection)
            drift = facing.to_3x3() @ Vector(route)
            lag = i % 3
            for elapsed, travel, lift, scale, alpha in ((-1, 0, 0, 0.001, 0), (0, 0.03, 0, 0.07, 0.86),
                                                        (0.12, 0.36, 0.018, 0.67, 1),
                                                        (0.25, 0.59, 0.10, 1.0, 1),
                                                        (0.56, 1.0, 0.18, 1.34, 0.83),
                                                        (1.14, 1.37, 0.50, 1.56, 0.45),
                                                        (1.98, 1.63, 0.85, 1.94, 0)):
                f = frame + lag + (round(elapsed * FPS) if elapsed >= 0 else -1)
                set_key(ob, "location", rear + drift * travel + Vector((0, 0, lift)), f)
                set_key(ob, "scale", (scale,) * 3, f)
                fade_key(ob, alpha, f)


def crowd_wave(collection, action, frames, n):
    people = bpy.data.collections["Crowd people"].objects
    gas_mesh = None
    if frames:
        bm = bmesh.new()
        for x, y, z, r in ((0, 0.01, 0, 0.27), (-0.27, 0.12, 0.15, 0.27),
                           (0.23, 0.15, 0.13, 0.30), (0.08, 0.33, 0.29, 0.27)):
            bmesh.ops.create_icosphere(bm, subdivisions=1, radius=r, matrix=Matrix.Translation((x, y, z)))
        sample = mesh_obj("Crowd gas 0", bm, collection, translucent("Crowd gas", "#B3EB7D", 0.73, emit=0.36), True)
        gas_mesh = sample.data
        bpy.data.objects.remove(sample, do_unlink=True)

    for clone in people:
        if clone.name not in _crowd_rest:
            _crowd_rest[clone.name] = (clone.location.copy(), clone.rotation_euler.z)
        at, turn = _crowd_rest[clone.name]
        clone.animation_data_clear()
        clone.location, clone.rotation_euler = at, (0, 0, turn)
        delay = round(clone["wave_delay"] * FPS)
        if gas_mesh:
            cloud = bpy.data.objects.new("Crowd puff", gas_mesh)
            collection.objects.link(cloud)
            wave = ((-8, 3, 0), (-3, 15, 0), (0, 29, 0.075), (5, -9, 0.14), (11, 0, 0))
            life = min(22, round(0.72 * FPS)) if len(frames) > 1 else round(1.8 * FPS)
            for pulse in frames:
                f = pulse + delay
                for dt, pitch, hop in wave:
                    set_key(clone, "rotation_euler", (math.radians(pitch), 0, turn), f + dt)
                    set_key(clone, "location", at + Vector((0, 0, hop)), f + dt)
                set_key(cloud, "hide_render", True, f - 1)
                set_key(cloud, "hide_render", False, f)
                set_key(cloud, "hide_render", True, f + life)
                for dt, back, up, scale, alpha in ((-1, 0.35, 0.78, 0.001, 0), (0, 0.40, 0.78, 0.16, 0.9),
                                                   (6, 0.80, 1.12, 0.95, 1.0),
                                                   (round(life * 0.67), 1.07, 1.43, 1.32, 0.65),
                                                   (life, 1.28, 1.65, 1.45, 0)):
                    set_key(cloud, "location", at + Vector((-back * math.sin(turn), back * math.cos(turn), up)), f + dt)
                    set_key(cloud, "scale", (scale,) * 3, f + dt)
                    fade_key(cloud, alpha, f + dt)
        else:
            # Crowd silhouettes echo the host with inexpensive whole-body gesture and locomotion.
            moves = {"faint": ((0, 0, 0), (0, 32, 0.10), (0, 89, 0.43), (0, 89, 0.43)),
                     "jump": ((0, 0, 0), (-9, 0, 0.45), (9, 0, 0.20), (0, 0, 0)),
                     "float": ((-8, -11, 0.16), (5, 15, 0.44), (-8, -11, 0.16), (0, 0, 0)),
                     "sniff": ((0, 0, 0), (17, 2, 0), (-13, -8, 0), (0, 0, 0)),
                     "walk": ((8, -6, 0), (-4, 6, 0.10), (8, -6, 0), (-4, 6, 0.10)),
                     "run": ((17, -8, 0), (14, 8, 0.19), (17, -8, 0), (14, 8, 0.19))}
            if action == "idle":
                continue
            for k, (pitch, roll, height) in enumerate(moves.get(action, ((0, 0, 0), (6, -8, 0.03),
                                                                          (-5, 7, 0.03), (0, 0, 0)))):
                f = 1 + delay + round(k * min(n - 1, 54) / 3)
                set_key(clone, "rotation_euler", (math.radians(pitch), math.radians(roll), turn), f)
                set_key(clone, "location", at + Vector((0, 0, height)), f)


def bean_can(collection, rig, eat):
    root = anchor(collection, "Bean can grip", rig, "hand.L", (0.031, -0.115, 0.075), 0.42)
    parts = [cyl("Bean can label", 0.153, 0.275, ORIGIN, "#F79237", collection, 30, rough=0.37),
             cyl("Can bottom rim", 0.161, 0.024, (0, 0, -0.144), "#D6E6E8", collection, 30, rough=0.29),
             cyl("Can upper rim", 0.163, 0.027, (0, 0, 0.136), "#E7ECED", collection, 30, rough=0.29),
             cyl("Beans in tin", 0.141, 0.014, (0, 0, 0.153), "#924731", collection, 24),
             box("Beans label panel", (0.215, 0.019, 0.107), (0, -0.156, 0.009), "#A73C22", collection, 0.013),
             text("Beans label title", "BEANS", 0.065, (0, -0.170, 0.009), "#FFF4CB", collection, 0.003, emit=0.20)]
    bean_mat = mat("Baked beans", "#CF7543", rough=0.42)
    for x, y in ((0.03, 0.07), (-0.052, 0.06), (-0.016, -0.045), (0.066, -0.028), (-0.074, -0.041)):
        parts.append(sphere("Bean", (0.035, 0.025, 0.016), (x, y, 0.167), bean_mat, collection))
    for ob in parts:
        ob.parent = root
    if eat:
        grip = anchor(collection, "Spoon grip", rig, "hand.R", (0.021, -0.045, 0.049), 0.46)
        stem = box("Spoon handle", (0.176, 0.030, 0.026), (0.068, -0.022, 0.022), "#CAE2EC", collection, 0.011)
        spoon = sphere("Spoon bowl", (0.073, 0.048, 0.017), (0.19, -0.023, 0.026),
                       mat("Spoon steel", "#E3F1FA", rough=0.22, metal=0.44), collection)
        bite = sphere("Spoon beans", (0.049, 0.032, 0.019), (0.19, -0.025, 0.049), bean_mat, collection)
        for part in (stem, spoon, bite):
            part.parent = grip


def gas_bag(scene, rig, collection, frames, n, camera):
    x, y = (-1.47, -0.15) if camera == "three_quarter" else (-0.96, 0.12)
    z = 1.55
    cyl("Sample stand base", 0.26, 0.07, (x, y, 0.04), "#546F8A", collection, 24)
    cyl("Sample stand pole", 0.032, 1.63, (x - 0.23, y + 0.16, 0.89), "#7B9AAA", collection, 12)
    box("Sample stand clamp", (0.52, 0.09, 0.085), (x - 0.075, y + 0.08, z + 0.1), "#46657E", collection)
    box("Bag closure", (0.45, 0.05, 0.051), (x, y, z), "#7CE0CF", collection, 0.024)
    bag = anchor(collection, "Gas bag inflation", offset=(x, y, z))
    film = translucent("Bag film", "#B5F0D2", 0.33, rough=0.2, emit=0.08)
    skin = sphere("Inflatable bag", (0.319, 0.22, 0.39), (0, 0, -0.37), film, collection, (24, 17))
    skin.parent = bag
    seam = [(0.319 * math.sin(i * math.tau / 18), -0.015,
             -0.37 + 0.39 * math.cos(i * math.tau / 18)) for i in range(18)]
    rim = tube("Bag sealed seam", seam, 0.011, mat("Plastic seam", "#79CFAD", rough=0.30, emit=0.12), collection)
    rim.data.splines[0].use_cyclic_u = True
    rim.parent = bag
    ticks = mat("Graduation markings", "#368B88", emit=0.12)
    for i in range(4):
        mark = tube("Bag graduation", [(-0.14, -0.192, -0.28 - i * 0.086),
                                       (-0.02 if i % 2 == 0 else -0.065, -0.211, -0.28 - i * 0.086)],
                    0.008, ticks, collection)
        mark.parent = bag
    motion = [(1, 0), (n, 0.41 if frames else 0.26)]
    for i, f in enumerate(frames, 1):
        previous = 0.12 + (i - 1) * 0.56 / len(frames)
        motion.extend(((max(1, f - 1), previous), (min(n, f + 6), previous + 0.50 / len(frames)),
                       (min(n, f + 12), previous + 0.40 / len(frames))))
    if frames:
        motion[1] = (n, 0.78)
    for f, amount in sorted(dict(motion).items()):
        set_key(bag, "scale", (0.70 + amount * 0.42, 0.40 + amount * 0.92, 0.62 + amount * 0.49), f)
    pipe = tube("Gas collection tube", [(0, 0, 0), (-0.53, 0.52, 0.85), (x + 0.31, y - 0.08, 0.98),
                                        (x + 0.26, y + 0.04, z + 0.09), (x + 0.12, y, z)],
                0.027, mat("Flexible tube", "#46AEA7", rough=0.31, coat=0.22), collection)
    start, second = pipe.data.splines[0].bezier_points[:2]
    for frame in sorted({1, n, *range(1, n + 1, 5), *frames}):
        scene.frame_set(frame)
        back = pose_point(rig, "hips", (0, 0.256, 0.08))
        set_key(start, "co", back, frame)
        set_key(second, "co", back + Vector((x * 0.57, 0.12, -0.055)), frame)


def stink_lines(collection, n, seed, low=False):
    rng = random.Random(seed)
    green = translucent("Stink traces", "#8CCF54", 0.82, rough=0.75, emit=0.45)
    for i, x in enumerate((-0.76, 0.71, -0.49, 0.84, 0.48)):
        curve = tube("Rising smell", [(0.082 * math.sin(j * 1.38 + i), 0, j * 0.084) for j in range(8)],
                     0.019 if i < 3 else 0.012, green, collection)
        cycle = round(1.23 * FPS)
        for start in range(1 - round(i * cycle / 5), n + 1, cycle):
            base = 0.36 if low else 0.84
            for offset, dz, opacity in ((0, 0.0, 0.0), (cycle // 4, 0.20, 0.95),
                                        (cycle * 3 // 4, 0.74, 0.77), (cycle - 1, 1.02, 0.0)):
                set_key(curve, "location", (x + 0.12 * dz, 0.24 + i * 0.05, base + dz), start + offset)
                fade_key(curve, opacity, start + offset)
        curve.rotation_euler.y = rng.uniform(-0.16, 0.16)


def dizzy_stars(collection, rig, n):
    follow = anchor(collection, "Dizzy orbit", rig, "head", (0, 0, 0.42), 0.55)
    yellow = mat("Golden stars", "#FFD44B", rough=0.47, emit=0.76)
    for i in range(5):
        bm = bmesh.new()
        rings = []
        for y in (-0.026, 0.026):
            points = []
            for k in range(10):
                a = math.tau * k / 10
                rad = 0.114 if k % 2 == 0 else 0.057
                points.append(bm.verts.new((rad * math.sin(a), y, rad * math.cos(a))))
            rings.append(points)
        front, back = rings
        bm.faces.new(front[::-1])
        bm.faces.new(back)
        for k in range(10):
            j = (k + 1) % 10
            bm.faces.new((front[k], front[j], back[j], back[k]))
        bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
        star = mesh_obj("Dizzy star", bm, collection, yellow)
        star.parent = follow
        for f in range(1, n + 5, 4):
            a = math.tau * (i / 5 + f / (FPS * 1.3))
            set_key(star, "location", (0.47 * math.cos(a), 0.32 * math.sin(a), 0.08 * math.sin(a)), f)
            set_key(star, "rotation_euler", (0.18 * math.cos(a), 0.50 * math.sin(a), 0.31 * math.cos(a)), f)


def molecules(collection, n, seed):
    rng = random.Random(seed)
    layout = [(-0.73, 0.08, 2.09), (0.69, 0.18, 2.13), (-0.83, 0.29, 1.71), (0.80, 0.26, 1.66),
              (-0.81, 0.30, 1.35), (0.75, 0.34, 1.27), (-0.28, 0.69, 2.25), (0.44, 0.70, 2.33),
              (-0.97, 0.90, 1.90), (0.98, 1.01, 1.87), (-0.56, 0.49, 1.02), (0.48, 0.64, 1.03)]
    for i, p in enumerate(layout):
        oxygen = i in (4, 9)
        shade = "#F25B50" if oxygen else "#40A8F4"
        group = anchor(collection, "O₂" if oxygen else "N₂")
        material = mat("Oxygen" if oxygen else "Nitrogen", shade, rough=0.31, coat=0.30, emit=0.19)
        for x in (-0.102, 0.102):
            sphere("Atom", (0.074,) * 3, (x, 0, 0), material, collection).parent = group
        for z in ((-0.022, 0.022) if oxygen else (-0.037, 0, 0.037)):
            cyl("Molecular bond", 0.010, 0.136, (0, 0, z), shade, collection, 8,
                rot=(0, 90, 0), emit=0.20).parent = group
        phase, tilt = rng.uniform(0, math.tau), rng.uniform(-0.45, 0.45)
        for f in range(1, n + 10, 9):
            a = phase + f / FPS * 1.45
            set_key(group, "location", Vector(p) + Vector((0.11 * math.sin(a), 0.15 * math.cos(a), 0.14 * math.sin(a + 1))), f)
            set_key(group, "rotation_euler", (0.50 * math.cos(a), tilt + 0.7 * a, 0.34 * math.sin(a)), f)


def atmosphere_fade(n):
    factor = bpy.data.materials["Earth atmosphere"].node_tree.nodes["Atmosphere fade"].inputs[1]
    set_key(factor, "default_value", 0.85, 1)
    set_key(factor, "default_value", 0.0, n)


def time_lapse(scene, collection, set_name, n):
    global _effect_world
    _effect_world = scene.world.copy()
    _effect_world.use_fake_user = False
    scene.world = _effect_world
    nodes = _effect_world.node_tree.nodes
    links = _effect_world.node_tree.links
    bg = next(node for node in nodes if node.type == "BACKGROUND")
    original = bg.inputs["Color"]
    mix = nodes.new("ShaderNodeMixRGB")
    mix.inputs[1].default_value = original.default_value
    if original.is_linked:
        links.new(original.links[0].from_socket, mix.inputs[1])
    mix.inputs[2].default_value = col("#182C5E")
    links.new(mix.outputs[0], original)

    sun = next((ob for ob in bpy.data.collections[f"SET_{set_name}"].objects
                if ob.type == "LIGHT" and ob.data.type == "SUN"), None)
    if sun:
        _sun_rest[sun] = (sun.rotation_euler.copy(), sun.data.energy)
    for i in range(17):
        frame = 1 + round(i * (n - 1) / 16)
        cycle = math.tau * i / 8
        night = (1 - math.cos(cycle)) / 2
        set_key(mix.inputs[0], "default_value", night, frame)
        if sun:
            rot, energy = _sun_rest[sun]
            set_key(sun, "rotation_euler", (rot.x + 0.58 * math.sin(cycle), rot.y + 0.3 * math.sin(cycle), rot.z), frame)
            set_key(sun.data, "energy", energy * (1 - 0.90 * night), frame)

    for name, pigment, phase in (("Sun disc", "#FFE288", 0), ("Moon disc", "#C7E5FF", 0.5)):
        disc = sphere(name, (0.69, 0.18, 0.69), ORIGIN, mat(name, pigment, emit=2.0), collection)
        for i in range(33):
            progress = i / 16
            frame = 1 + round(progress * (n - 1) / 2)
            a = math.tau * (progress + phase)
            set_key(disc, "location", (8 * math.sin(a) - 4, 19, 1.6 + 4.8 * math.cos(a)), frame)


def apply(scene, rig, action, set_name, camera, fx, props, frames, n, sid):
    collection = reset(scene)
    if frames:
        if action not in FART_ACTIONS:
            jolt(rig, frames[0])
        fart_cloud(scene, rig, collection, frames, sid)
    if set_name == "crowd_field":
        crowd_wave(collection, action, frames, n)
    if "bean_can" in props:
        bean_can(collection, rig, action == "eat")
    if "gas_bag" in props:
        gas_bag(scene, rig, collection, frames, n, camera)
    if "stink_lines" in fx:
        stink_lines(collection, n, sid, low=action == "faint")
    if "dizzy_stars" in fx:
        dizzy_stars(collection, rig, n)
    if "n2_molecules" in fx:
        molecules(collection, n, sid)
    if "atmosphere_fade" in fx and set_name == "space":
        atmosphere_fade(n)
    if "time_lapse" in fx:
        time_lapse(scene, collection, set_name, n)
    events = [{"t": (frame - 1) / FPS, "kind": "fart"} for frame in frames]
    if frames and set_name == "crowd_field":
        events.append({"t": (frames[0] - 1) / FPS, "kind": "fart_crowd"})
    return events
