"""Build blender/host.blend — the channel host, its rig + actions, 4 sets, 4 cameras.

    blender -b --factory-startup -P blender/build_host.py

Everything is procedural (no downloads): an original blocky toy-style host whose colors
come from config/channel.json, 16 actions named like config/scene_kit.json, sets named
like the kit's sets, and 9:16 cameras framed so the face sits between the top overlays
(hook / big number) and the caption band (see pipeline/s04_captions.py).
"""
from __future__ import annotations

import json
import math
import random
import sys
from pathlib import Path

import bmesh
import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Euler, Quaternion, Vector

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import rig_util as ru  # noqa: E402

CFG = json.loads((ROOT / "config" / "channel.json").read_text(encoding="utf-8"))
KIT = json.loads((ROOT / "config" / "scene_kit.json").read_text(encoding="utf-8"))
OUT = HERE / "host.blend"
FPS = CFG["video"]["fps"]
RNG = random.Random(7)


# ------------------------------------------------------------------ basics
def lin(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def col(hexstr: str, a: float = 1.0):
    h = hexstr.lstrip("#")
    return (lin(int(h[0:2], 16) / 255), lin(int(h[2:4], 16) / 255), lin(int(h[4:6], 16) / 255), a)


_MATS: dict[str, bpy.types.Material] = {}


def mat(name: str, color: str, rough: float = 0.5, coat: float = 0.0, emit: float = 0.0, metal: float = 0.0):
    key = f"{name}|{color}|{rough}|{coat}|{emit}"
    if key in _MATS:
        return _MATS[key]
    m = bpy.data.materials.new(name)
    if m.node_tree is None:
        m.use_nodes = True
    bsdf = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    c = col(color)
    bsdf.inputs["Base Color"].default_value = c
    bsdf.inputs["Roughness"].default_value = rough
    bsdf.inputs["Metallic"].default_value = metal
    if coat:
        bsdf.inputs["Coat Weight"].default_value = coat
        bsdf.inputs["Coat Roughness"].default_value = 0.15
    if emit:
        bsdf.inputs["Emission Color"].default_value = c
        bsdf.inputs["Emission Strength"].default_value = emit
    m.diffuse_color = c
    _MATS[key] = m
    return m


def coll(name: str) -> bpy.types.Collection:
    c = bpy.data.collections.new(name)
    bpy.context.scene.collection.children.link(c)
    return c


def bm_box(size, center=(0, 0, 0), bevel=0.0, segments=2, rot=None):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    for v in bm.verts:
        v.co = Vector((v.co.x * size[0], v.co.y * size[1], v.co.z * size[2]))
    if bevel > 0:
        bmesh.ops.bevel(bm, geom=list(bm.edges), offset=bevel, segments=segments,
                        profile=0.5, affect="EDGES", clamp_overlap=True)
    if rot:
        bmesh.ops.rotate(bm, verts=bm.verts, cent=(0, 0, 0),
                         matrix=Euler([math.radians(a) for a in rot], "XYZ").to_matrix())
    bmesh.ops.translate(bm, verts=bm.verts, vec=Vector(center))
    return bm


def bm_cyl(r, h, center=(0, 0, 0), seg=24, rot=None, r2=None):
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=seg, radius1=r,
                          radius2=r if r2 is None else r2, depth=h)
    if rot:
        bmesh.ops.rotate(bm, verts=bm.verts, cent=(0, 0, 0),
                         matrix=Euler([math.radians(a) for a in rot], "XYZ").to_matrix())
    bmesh.ops.translate(bm, verts=bm.verts, vec=Vector(center))
    return bm


def bm_sphere(scale, center, u=12, v=8):
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=u, v_segments=v, radius=1.0)
    for vt in bm.verts:
        vt.co = Vector((vt.co.x * scale[0], vt.co.y * scale[1], vt.co.z * scale[2])) + Vector(center)
    return bm


def mesh_obj(name, bm, collection, material, smooth=False):
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    me.materials.append(material)
    for p in me.polygons:
        p.use_smooth = smooth
    ob = bpy.data.objects.new(name, me)
    collection.objects.link(ob)
    return ob


def box(name, size, center, color, collection, bevel=0.02, rot=None, rough=0.55, emit=0.0, coat=0.0):
    return mesh_obj(name, bm_box(size, center, bevel, 1 if bevel < 0.05 else 2, rot), collection,
                    mat(name.split("_")[0], color, rough, coat, emit))


def cyl(name, r, h, center, color, collection, seg=24, rot=None, rough=0.55, emit=0.0, r2=None):
    return mesh_obj(name, bm_cyl(r, h, center, seg, rot, r2), collection, mat(name.split("_")[0], color, rough, 0, emit))


def text(name, body, size, loc, color, collection, extrude=0.05, rot=(90, 0, 0), rough=0.4, emit=0.0):
    cu = bpy.data.curves.new(name, "FONT")
    cu.body = body
    cu.size = size
    cu.extrude = extrude
    cu.bevel_depth = min(0.02, extrude * 0.3)
    cu.bevel_resolution = 1
    cu.align_x = "CENTER"
    cu.align_y = "CENTER"
    cu.materials.append(mat(name.split("_")[0], color, rough, 0.2, emit))
    ob = bpy.data.objects.new(name, cu)
    ob.location = loc
    ob.rotation_euler = [math.radians(a) for a in rot]
    collection.objects.link(ob)
    return ob


def text_to_mesh(ob):
    """Bake a text object into a mesh in world space (needed for armature deform)."""
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    me = bpy.data.meshes.new_from_object(ob.evaluated_get(dg))
    me.transform(ob.matrix_world)
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)
    bm.to_mesh(me)
    bm.free()
    mats = list(ob.data.materials)
    new = bpy.data.objects.new(ob.name + "_mesh", me)
    for c in ob.users_collection:
        c.objects.link(new)
    bpy.data.objects.remove(ob)
    me.materials.clear()
    for m in mats:
        me.materials.append(m)
    return new


def stud_field(name, x0, x1, y0, y1, z_top, color, collection, spacing=0.5, r=0.14, h=0.06, rough=0.45):
    nx, ny = int((x1 - x0) / spacing), int((y1 - y0) / spacing)
    st = cyl(name, r, h, (x0 + spacing / 2, y0 + spacing / 2, z_top + h / 2 - 0.005), color, collection,
             seg=12, rough=rough)
    for axis, n in ((0, nx), (1, ny)):
        m = st.modifiers.new(f"Array{axis}", "ARRAY")
        m.count = n
        m.use_relative_offset = False
        m.use_constant_offset = True
        off = [0.0, 0.0, 0.0]
        off[axis] = spacing
        m.constant_offset_displace = off
    return st


def aim(ob, target):
    d = Vector(target) - ob.location
    ob.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()


def light(name, kind, loc, target, energy, color="#FFFFFF", size=1.0, collection=None, angle=0.0, shadow=None):
    """Only the key light and the sun cast shadows (jittered = clean soft shadows at 8 samples)."""
    ld = bpy.data.lights.new(name, kind)
    ld.energy = energy
    ld.use_shadow = (kind == "SUN") if shadow is None else shadow
    if ld.use_shadow:
        safe_set(ld, "use_shadow_jitter", True)
    ld.color = col(color)[:3]
    if kind == "AREA":
        ld.shape = "DISK"
        ld.size = size
    elif kind == "SUN":
        ld.angle = math.radians(angle)
    elif kind in {"POINT", "SPOT"}:
        ld.shadow_soft_size = size
    ob = bpy.data.objects.new(name, ld)
    ob.location = loc
    aim(ob, target)
    collection.objects.link(ob)
    return ob


def world(name, horizon, top=None, ambient=None, strength=1.0):
    w = bpy.data.worlds.new(name)
    w.use_fake_user = True  # only one world is assigned at a time; keep the others in the file
    if w.node_tree is None:
        w.use_nodes = True
    nt = w.node_tree
    bg = next(n for n in nt.nodes if n.type == "BACKGROUND")
    bg.inputs["Strength"].default_value = strength
    amb = col(ambient or horizon)
    if top is None:
        bg.inputs["Color"].default_value = amb
        return w
    tc = nt.nodes.new("ShaderNodeTexCoord")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    lp = nt.nodes.new("ShaderNodeLightPath")
    mix = nt.nodes.new("ShaderNodeMix")
    mix.data_type = "RGBA"
    ramp.color_ramp.elements[0].position = 0.25
    ramp.color_ramp.elements[0].color = col(horizon)
    ramp.color_ramp.elements[1].position = 1.0
    ramp.color_ramp.elements[1].color = col(top)
    nt.links.new(tc.outputs["Window"], sep.inputs[0])
    nt.links.new(sep.outputs["Y"], ramp.inputs["Fac"])
    mix.inputs["A"].default_value = amb
    nt.links.new(lp.outputs["Is Camera Ray"], mix.inputs["Factor"])
    nt.links.new(ramp.outputs["Color"], mix.inputs["B"])
    nt.links.new(mix.outputs["Result"], bg.inputs["Color"])
    return w


def safe_set(obj, attr, value):
    try:
        setattr(obj, attr, value)
    except (AttributeError, TypeError) as exc:
        print(f"  (skip {attr}: {exc})")


# ------------------------------------------------------------------ character
HC = CFG["host"]
SKIN, SHIRT, PANTS, CAP = HC["skin"], HC["shirt"], HC["pants"], HC.get("hair_color", "#E94F37")

BONES = [
    # name, head, tail, parent, connect, deform
    ("root", (0, 0, 0), (0, 0, 0.25), None, False, False),
    ("hips", (0, 0, 0.88), (0, 0, 1.0), "root", False, True),
    ("chest", (0, 0, 1.0), (0, 0, 1.42), "hips", True, True),
    ("head", (0, 0, 1.50), (0, 0, 1.95), "chest", False, True),
    ("upper_arm.L", (0.60, 0, 1.38), (0.60, 0, 1.12), "chest", False, True),
    ("forearm.L", (0.60, 0, 1.12), (0.60, 0, 0.84), "upper_arm.L", True, True),
    ("hand.L", (0.60, 0, 0.84), (0.60, 0, 0.70), "forearm.L", True, True),
    ("thigh.L", (0.20, 0, 0.84), (0.20, 0, 0.46), "hips", False, True),
    ("shin.L", (0.20, 0, 0.46), (0.20, 0, 0.11), "thigh.L", True, True),
    ("foot.L", (0.20, 0, 0.11), (0.20, -0.18, 0.11), "shin.L", True, True),
    ("eye.L", (0.13, -0.282, 1.79), (0.13, -0.282, 1.87), "head", False, True),
    ("brow.L", (0.13, -0.298, 1.915), (0.13, -0.298, 1.99), "head", False, True),
    ("mouth_ctrl", (0, -0.45, 1.66), (0, -0.45, 1.72), "head", False, False),
]
for _n, _h, _t, _p, _c, _d in list(BONES):
    if _n.endswith(".L"):
        BONES.append((_n[:-2] + ".R", (-_h[0], _h[1], _h[2]), (-_t[0], _t[1], _t[2]),
                      _p[:-2] + ".R" if _p and _p.endswith(".L") else _p, _c, _d))


def build_rig(collection):
    arm = bpy.data.armatures.new("HostRig")
    rig = bpy.data.objects.new("HostRig", arm)
    collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    rig.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    for name, head, tail, parent, connect, deform in BONES:
        b = arm.edit_bones.new(name)
        b.head, b.tail, b.roll = head, tail, 0.0
        if parent:
            b.parent = arm.edit_bones[parent]
        b.use_connect = connect
        b.use_deform = deform
    bpy.ops.object.mode_set(mode="OBJECT")
    for pb in rig.pose.bones:
        pb.rotation_mode = "QUATERNION"
    arm.display_type = "STICK"
    return rig


def part(name, bm, bone, material, rig, collection, smooth=True):
    ob = mesh_obj(name, bm, collection, material, smooth)
    vg = ob.vertex_groups.new(name=bone)
    vg.add(list(range(len(ob.data.vertices))), 1.0, "REPLACE")
    mod = ob.modifiers.new("Armature", "ARMATURE")
    mod.object = rig
    if smooth:
        wn = ob.modifiers.new("WeightedNormal", "WEIGHTED_NORMAL")
        wn.keep_sharp = True
        wn.weight = 100
    ob.parent = rig
    return ob


def build_character(collection):
    rig = build_rig(collection)
    m_skin = mat("Skin", SKIN, 0.38, 0.25)
    m_shirt = mat("Shirt", SHIRT, 0.45, 0.15)
    m_pants = mat("Pants", PANTS, 0.5, 0.1)
    m_cap = mat("Cap", CAP, 0.35, 0.3)
    m_eye = mat("Eye", "#14141E", 0.12, 0.6)
    m_hi = mat("EyeHi", "#FFFFFF", 0.3, 0.0, 1.5)
    m_brow = mat("Brow", "#3A2A22", 0.6)
    m_mouth = mat("Mouth", "#4A1426", 0.6)
    m_logo = mat("Logo", SKIN, 0.35, 0.3)
    p = lambda *a, **k: part(*a, rig=rig, collection=collection, **k)  # noqa: E731

    p("Host_Head", bm_box((0.64, 0.58, 0.56), (0, 0, 1.76), 0.06, 3), "head", m_skin)
    p("Host_Neck", bm_box((0.24, 0.24, 0.08), (0, 0, 1.475), 0.02, 1), "chest", mat("Neck", "#B8922A", 0.6))
    p("Host_Chest", bm_box((0.84, 0.42, 0.50), (0, 0, 1.21), 0.05, 2), "chest", m_shirt)
    p("Host_Hips", bm_box((0.80, 0.40, 0.14), (0, 0, 0.90), 0.03, 2), "hips", m_pants)
    p("Host_CapCrown", bm_box((0.68, 0.62, 0.15), (0, 0, 2.03), 0.04, 2), "head", m_cap)
    p("Host_CapBrim", bm_box((0.62, 0.36, 0.03), (0, -0.41, 1.978), 0.012, 1, rot=(-6, 0, 0)), "head", m_cap)
    p("Host_CapButton", bm_cyl(0.05, 0.03, (0, 0, 2.115), 12), "head", m_cap)
    for s, side in ((1, "L"), (-1, "R")):
        x = 0.60 * s
        p(f"Host_UpperArm.{side}", bm_box((0.34, 0.38, 0.34), (x, 0, 1.29), 0.04, 2), f"upper_arm.{side}", m_shirt)
        p(f"Host_Forearm.{side}", bm_box((0.31, 0.35, 0.30), (x, 0, 0.98), 0.035, 2), f"forearm.{side}", m_skin)
        p(f"Host_Hand.{side}", bm_box((0.32, 0.36, 0.14), (x, 0, 0.77), 0.04, 2), f"hand.{side}", m_skin)
        lx = 0.20 * s
        p(f"Host_Thigh.{side}", bm_box((0.38, 0.40, 0.38), (lx, 0, 0.645), 0.035, 2), f"thigh.{side}", m_pants)
        p(f"Host_Shin.{side}", bm_box((0.36, 0.38, 0.35), (lx, 0, 0.285), 0.035, 2), f"shin.{side}", m_pants)
        p(f"Host_Foot.{side}", bm_box((0.38, 0.50, 0.12), (lx, -0.06, 0.06), 0.035, 2), f"foot.{side}", m_cap)
        ex = 0.13 * s
        p(f"Host_Eye.{side}", bm_sphere((0.055, 0.028, 0.085), (ex, -0.282, 1.79)), f"eye.{side}", m_eye)
        p(f"Host_EyeHi.{side}", bm_sphere((0.017, 0.008, 0.017), (ex - 0.016, -0.303, 1.822), 8, 6),
          f"eye.{side}", m_hi)
        p(f"Host_Brow.{side}", bm_box((0.12, 0.025, 0.028), (ex, -0.2985, 1.915), 0.008, 1), f"brow.{side}",
          m_brow)

    # logo "?" on the cap front
    t = text("Logo_tmp", "?", 0.13, (0, -0.318, 2.03), SKIN, collection, extrude=0.006, rough=0.35)
    t.data.materials.clear()
    t.data.materials.append(m_logo)
    logo = text_to_mesh(t)
    logo.name = "Host_Logo"
    vg = logo.vertex_groups.new(name="head")
    vg.add(list(range(len(logo.data.vertices))), 1.0, "REPLACE")
    logo.modifiers.new("Armature", "ARMATURE").object = rig
    logo.parent = rig

    build_mouth(rig, collection, m_mouth)
    return rig


def build_mouth(rig, collection, material):
    """Flat mouth decal on the face with shape keys: open (lip-sync), smile (±), O."""
    hw, n, y, zc = 0.10, 8, -0.2945, 1.66
    bm = bmesh.new()
    top, bot = [], []
    for i in range(n + 1):
        x = -hw + 2 * hw * i / n
        u = x / hw
        thick = 0.013 * (1 - 0.55 * u * u)
        curve = 0.010 * u * u
        top.append(bm.verts.new((x, y, zc + curve + thick)))
        bot.append(bm.verts.new((x, y, zc + curve - thick)))
    for i in range(n):
        bm.faces.new((top[i], bot[i], bot[i + 1], top[i + 1]))
    ob = part("Host_Mouth", bm, "head", material, rig, collection, smooth=False)
    ob.modifiers.remove(ob.modifiers["Armature"])
    ob.shape_key_add(name="Basis", from_mix=False)
    verts = ob.data.vertices

    def key(name, fn):
        kb = ob.shape_key_add(name=name, from_mix=False)
        for i, v in enumerate(verts):
            row_top = i % 2 == 0
            kb.data[i].co = fn(Vector(v.co), row_top)
        return kb

    def k_open(co, row_top):
        u = co.x / hw
        bulge = math.sqrt(max(0.0, 1 - u * u))
        co.z += 0.012 * bulge if row_top else -0.075 * bulge
        return co

    def k_smile(co, row_top):
        u = co.x / hw
        co.z += 0.03 * u * u - 0.008
        co.x *= 1.08
        return co

    def k_o(co, row_top):
        u = co.x / hw
        bulge = math.sqrt(max(0.0, 1 - u * u))
        co.x *= 0.5
        co.z += 0.022 * bulge if row_top else -0.045 * bulge
        co.z -= 0.010 * u * u
        return co

    key("open", k_open)
    for name, fn, ch in (("smile", k_smile, "LOC_X"), ("O", k_o, "LOC_Z")):
        kb = key(name, fn)
        kb.slider_min = -1.0
        fc = kb.driver_add("value")
        d = fc.driver
        d.type = "AVERAGE"
        v = d.variables.new()
        v.type = "TRANSFORMS"
        tg = v.targets[0]
        tg.id = rig
        tg.bone_target = "mouth_ctrl"
        tg.transform_type = ch
        tg.transform_space = "LOCAL_SPACE"
    # armature modifier after the shape keys so the mouth follows the head
    ob.modifiers.new("Armature", "ARMATURE").object = rig
    return ob


# ------------------------------------------------------------------ actions
NEUTRAL_R = {"upper_arm.L": (0, -5, 0), "upper_arm.R": (0, 5, 0), "forearm.L": (-10, 0, 0), "forearm.R": (-10, 0, 0)}


def neutral(bone, kind):
    if kind == "r":
        return NEUTRAL_R.get(bone, (0, 0, 0))
    return (1, 1, 1) if kind == "s" else (0, 0, 0)


def _name(b: str) -> str:
    return b[:-2] + "." + b[-1] if b.endswith(("_L", "_R")) else b


def R(**kw):
    return {_name(b): {"r": v} for b, v in kw.items()}


def L(**kw):
    return {_name(b): {"l": v} for b, v in kw.items()}


def S(**kw):
    return {_name(b): {"s": v} for b, v in kw.items()}


def both(bone, rot_l, kind="r"):
    x, y, z = rot_l
    if kind == "r":
        return {f"{bone}.L": {"r": (x, y, z)}, f"{bone}.R": {"r": (x, -y, -z)}}
    return {f"{bone}.L": {kind: (x, y, z)}, f"{bone}.R": {kind: (-x if kind == "l" else x, y, z)}}


def face(smile=0.0, o=0.0, brows=None, eyes=None):
    d = {"mouth_ctrl": {"l": (smile, 0, o)}}
    if brows is not None:  # (lift, tilt) tilt>0 = angry (inner ends down)
        lift, tilt = brows
        d["brow.L"] = {"l": (0, 0, lift), "r": (0, -tilt, 0)}
        d["brow.R"] = {"l": (0, 0, lift), "r": (0, tilt, 0)}
    if eyes is not None:
        d["eye.L"] = {"s": eyes}
        d["eye.R"] = {"s": eyes}
    return d


def M(*dicts):
    out: dict = {}
    for d in dicts:
        for b, ch in d.items():
            if b == "_neutral":
                out[b] = ch
                continue
            out.setdefault(b, {}).update(ch)
    return out


NEU = {"_neutral": True}

PARENT = {b[0]: b[3] for b in BONES}
REST_DIR = {b[0]: (Vector(b[2]) - Vector(b[1])).normalized() for b in BONES}
LIMB_BASE = {"root", "hips", "chest", "head"}
UPPER_LEN, LOWER_LEN = 0.26, 0.35  # shoulder→elbow, elbow→hand centre
HEAD_PIVOT = Vector((0, 0, 1.50))


def depth(b: str) -> int:
    n, p = 0, PARENT.get(b)
    while p:
        n, p = n + 1, PARENT.get(p)
    return n


def aim3(side, d_up, d_fore=None):
    """Point upper arm / forearm+hand along chest-frame directions given for the LEFT arm (mirrored for R)."""
    s = 1 if side == "L" else -1
    m = lambda v: (v[0] * s, v[1], v[2])  # noqa: E731
    d_fore = d_fore or d_up
    return {f"upper_arm.{side}": {"a": m(d_up)}, f"forearm.{side}": {"a": m(d_fore)},
            f"hand.{side}": {"a": m(d_fore)}}


def head_point(p, head_deg):
    """Where a point on the head ends up (chest frame) for a head rotation."""
    q = Euler([math.radians(a) for a in head_deg], "XYZ").to_matrix()
    return HEAD_PIVOT + q @ (Vector(p) - HEAD_PIVOT)


def head_normal(head_deg):
    return Euler([math.radians(a) for a in head_deg], "XYZ").to_matrix() @ Vector((0, -1, 0))


def reach(side, target, pole=(0.7, 0.25, -0.65), shoulder=(0, 0, 0)):
    """Two-bone IK in the chest frame: put the hand centre on `target` (elbow toward `pole`, given for L).
    `shoulder` (given for L) slides the shoulder joint, e.g. inward/forward to reach the face."""
    s = 1 if side == "L" else -1
    off = Vector((shoulder[0] * s, shoulder[1], shoulder[2]))
    sh = Vector((0.60 * s, 0, 1.38)) + off
    d = Vector(target) - sh
    dist = min(d.length, UPPER_LEN + LOWER_LEN - 0.005)
    dirn = d.normalized()
    x = (UPPER_LEN ** 2 - LOWER_LEN ** 2 + dist ** 2) / (2 * dist)
    h = math.sqrt(max(0.0, UPPER_LEN ** 2 - x * x))
    pv = Vector((pole[0] * s, pole[1], pole[2]))
    perp = (pv - dirn * pv.dot(dirn)).normalized()
    elbow = sh + dirn * x + perp * h
    hand = sh + dirn * dist
    a1, a2 = (elbow - sh).normalized(), (hand - elbow).normalized()
    return {f"upper_arm.{side}": {"a": tuple(a1), "l": tuple(off)}, f"forearm.{side}": {"a": tuple(a2)},
            f"hand.{side}": {"a": tuple(a2)}}


def blink_keys(frames):
    keys = []
    for b in frames:
        keys += [(b - 3, S(eye_L=(1, 1, 1), eye_R=(1, 1, 1))), (b, S(eye_L=(1, 0.1, 1), eye_R=(1, 0.1, 1))),
                 (b + 3, S(eye_L=(1, 1, 1), eye_R=(1, 1, 1)))]
    return keys


def actions_spec():
    A = {}
    A["idle"] = dict(kind="loop", length=96, keys=[
        (1, M(R(chest=(0, 0, 0), head=(0, 0, 0)), L(hips=(0, 0, 0)), both("upper_arm", (0, -5, 0)),
              S(eye_L=(1, 1, 1), eye_R=(1, 1, 1)))),
        (25, M(R(chest=(-1.5, 0, 1), head=(1, 0, -2)), both("upper_arm", (0, -7, 0)), L(hips=(0, 0, 0.006)))),
        (49, M(R(chest=(0, 0, 0), head=(0, 1.5, 1)), both("upper_arm", (0, -5, 0)), L(hips=(0, 0, 0)))),
        (73, M(R(chest=(-1.5, 0, -1), head=(1, 0, 2)), both("upper_arm", (0, -6, 0)), L(hips=(0, 0, 0.006)))),
    ] + blink_keys([60]))
    A["talk"] = dict(kind="loop", length=96, keys=[
        (1, M(R(head=(0, 0, 0), chest=(0, 0, 0), hand_L=(0, 0, 0), hand_R=(0, 0, 0)), both("forearm", (-25, 0, 0)),
              both("upper_arm", (-4, -6, 0)), L(hips=(0, 0, 0)), S(eye_L=(1, 1, 1), eye_R=(1, 1, 1)))),
        (13, M(R(head=(-4, 2, 3), chest=(0, 0, 3), upper_arm_R=(-14, 10, 0), forearm_R=(-50, 0, 8), hand_R=(0, 0, -15)))),
        (25, M(R(head=(3, -1, 0), upper_arm_R=(-6, 6, 0), forearm_R=(-30, 0, 0), hand_R=(0, 0, 0)), L(hips=(0, 0, 0.008)))),
        (37, M(R(head=(-2, -3, -3), chest=(0, 0, -3), upper_arm_L=(-14, -10, 0), forearm_L=(-52, 0, -8),
                 hand_L=(0, 0, 15)), L(hips=(0, 0, 0)))),
        (49, M(R(head=(4, 1, 1), upper_arm_L=(-6, -6, 0), forearm_L=(-28, 0, 0), hand_L=(0, 0, 0)), L(hips=(0, 0, 0.008)))),
        (61, M(R(head=(-3, 2, 4), chest=(-1, 0, 2), upper_arm_R=(-16, 12, 0), forearm_R=(-60, 0, 10),
                 upper_arm_L=(-12, -10, 0), forearm_L=(-44, 0, -10)), L(hips=(0, 0, 0)))),
        (75, M(R(head=(2, -2, -2), chest=(0, 0, -1), upper_arm_R=(-4, 6, 0), forearm_R=(-28, 0, 0),
                 upper_arm_L=(-4, -6, 0), forearm_L=(-26, 0, 0)), L(hips=(0, 0, 0.006)))),
    ] + blink_keys([42, 86]))

    # ---- poses (held while the scene talks on; the talk loop keeps moving every bone they don't key)
    A["point_at_camera"] = dict(kind="pose", hold=10, keys=[
        (1, M(R(upper_arm_R=(0, 5, 0), forearm_R=(-10, 0, 0), hand_R=(0, 0, 0), chest=(0, 0, 0)), face())),
        (6, M(aim3("R", (-0.42, -0.84, 0.34)), R(chest=(0, 0, 12)), face(0.5, 0, (0.015, 0)))),
        (10, M(aim3("R", (-0.42, -0.88, 0.22)), R(chest=(0, 0, 10)))),
        (30, M(aim3("R", (-0.40, -0.89, 0.20)), R(chest=(0, 0, 11)), face(0.45, 0, (0.012, 0)))),
        (44, M(aim3("R", (-0.43, -0.88, 0.23)), R(chest=(0, 0, 10)), face(0.5, 0, (0.015, 0)))),
    ])
    A["point_side"] = dict(kind="pose", hold=10, keys=[
        (1, M(R(upper_arm_L=(0, -5, 0), forearm_L=(-10, 0, 0), head=(0, 0, 0), chest=(0, 0, 0)), face())),
        (7, M(R(upper_arm_L=(-25, -132, 0), forearm_L=(0, 0, 0), head=(-6, 0, 30), chest=(0, 0, -8)),
              face(0.3, 0, (0.02, 0)))),
        (10, M(R(upper_arm_L=(-22, -124, 0), head=(-8, 0, 32)))),
        (26, M(R(head=(-3, 0, 26)))),
        (38, M(R(upper_arm_L=(-20, -122, 0), head=(0, 4, 8)), face(0.4, 0, (0.015, 0)))),
        (50, M(R(upper_arm_L=(-22, -124, 0), head=(1, 3, 6)))),
    ])
    A["shocked"] = dict(kind="pose", hold=6, keys=[
        (1, M(R(chest=(0, 0, 0), head=(0, 0, 0)), both("upper_arm", (0, -5, 0)), both("forearm", (-10, 0, 0)),
              L(hips=(0, 0, 0)), face())),
        (5, M(R(chest=(-9, 0, 0), head=(-5, 0, 0)), both("upper_arm", (-35, -62, 0)), both("forearm", (-105, 0, 0)),
              L(hips=(0, 0.06, -0.02)), face(-0.2, 1.0, (0.045, 0), (1.18, 1.32, 1.18)))),
        (9, M(R(chest=(-7, 0, 0), head=(-3, 0, 0)), both("upper_arm", (-32, -58, 0)), L(hips=(0, 0.05, -0.01)))),
        (13, M(R(head=(-4, 0, 3)))),
        (17, M(R(head=(-3, 0, -3)))),
        (24, M(R(chest=(-6, 0, 0), head=(-3, 0, 0)), both("upper_arm", (-30, -56, 0)),
               face(-0.15, 0.9, (0.04, 0), (1.15, 1.28, 1.15)))),
    ])
    A["thinking"] = dict(kind="pose", hold=12, keys=[
        (1, M(R(upper_arm_R=(0, 5, 0), forearm_R=(-10, 0, 0), hand_R=(0, 0, 0), upper_arm_L=(0, -5, 0),
                forearm_L=(-10, 0, 0), head=(0, 0, 0)), face())),
        (12, M(reach("R", head_point((-0.05, -0.30, 1.47), (-6, -8, 6)) + Vector((0, -0.10, -0.09)),
                     shoulder=(-0.09, -0.10, 0.03)),
               reach("L", (0.28, -0.36, 1.04)), R(head=(-6, -8, 6)),
               {"brow.L": {"l": (0, 0, 0.032), "r": (0, 6, 0)}, "brow.R": {"l": (0, 0, -0.004), "r": (0, 8, 0)},
                "mouth_ctrl": {"l": (-0.25, 0, 0.3)}})),
        (30, M(R(head=(-7, -9, 7)))),
        (48, M(R(head=(-5, -7, 5)))),
    ])
    fp_head = (17, 0, -22)
    fp_hand = head_point((-0.04, -0.29, 1.80), fp_head) + head_normal(fp_head) * 0.09
    A["facepalm"] = dict(kind="pose", hold=10, max_hold=66, keys=[  # hides the face: keep it short
        (1, M(R(upper_arm_R=(0, 5, 0), forearm_R=(-10, 0, 0), hand_R=(0, 0, 0), head=(0, 0, 0), chest=(0, 0, 0)),
              face())),
        (6, M(reach("R", fp_hand + Vector((0, -0.06, 0.04)), shoulder=(-0.06, -0.08, 0.02)),
              R(head=(10, 0, -12), chest=(4, 0, 6)),
              face(-0.5, 0, (-0.01, 10)))),
        (9, M(reach("R", fp_hand, shoulder=(-0.06, -0.08, 0.02)), R(head=fp_head, chest=(9, 0, 10)))),
        (24, M(R(head=(18, 0, -19)))),
        (36, M(R(head=(16, 0, -24)))),
        (48, M(R(head=fp_head))),
    ])
    A["serious_stare"] = dict(kind="pose", hold=12, keys=[
        (1, M(R(head=(0, 0, 0), chest=(0, 0, 0)), both("upper_arm", (0, -5, 0)), both("forearm", (-10, 0, 0)),
              face(0, 0, (0, 0), (1, 1, 1)))),
        (12, M(R(head=(6, 0, 0), chest=(1, 0, 0)), both("upper_arm", (0, -3, 0)), both("forearm", (-4, 0, 0)),
               face(-0.25, 0, (-0.012, 15), (1, 0.82, 1)))),
        (40, M(R(head=(7, 0, 0)))),
    ])

    # ---- one-shot motions (start and end neutral)
    A["shrug"] = dict(kind="motion", keys=[
        (1, M(R(head=(0, 0, 0)), both("upper_arm", (0, -5, 0)), both("forearm", (-10, 0, 0)),
              both("upper_arm", (0, 0, 0), "l"), face())),
        (9, M(R(head=(0, 12, 0)), aim3("L", (0.45, -0.15, -0.88), (0.80, -0.55, 0.22)),
              aim3("R", (0.45, -0.15, -0.88), (0.80, -0.55, 0.22)),
              both("upper_arm", (0, 0, 0.05), "l"), face(-0.45, 0.1, (0.03, -6)))),
        (28, M(R(head=(0, 10, 2)), aim3("L", (0.42, -0.15, -0.89), (0.78, -0.58, 0.20)),
               aim3("R", (0.42, -0.15, -0.89), (0.78, -0.58, 0.20)), both("upper_arm", (0, 0, 0.045), "l"))),
        (40, NEU),
    ])
    laugh = [(1, M(R(chest=(0, 0, 0), head=(0, 0, 0)), both("upper_arm", (0, -5, 0)), both("forearm", (-10, 0, 0)),
                   R(hand_L=(0, 0, 0), hand_R=(0, 0, 0)), face(0, 0, None, (1, 1, 1))))]
    for i, f in enumerate(range(6, 46, 4)):
        lean = -14 if i % 2 == 0 else -7
        laugh.append((f, M(R(chest=(lean, 0, 0), head=(lean * 1.2, 0, 0)))))
    laugh[1] = (6, M(laugh[1][1], reach("L", (0.24, -0.32, 1.06)), reach("R", (-0.24, -0.32, 1.06)),
                     face(1.0, 0.2, (0.02, -4), (1, 0.35, 1))))
    laugh += [(46, M(reach("L", (0.26, -0.32, 1.05)), reach("R", (-0.26, -0.32, 1.05)),
                     face(0.9, 0.1, (0.02, -4), (1, 0.4, 1)))), (56, NEU)]
    A["laugh"] = dict(kind="motion", keys=laugh)
    A["nod"] = dict(kind="motion", keys=[
        (1, M(R(head=(0, 0, 0)), face())),
        (6, M(R(head=(15, 0, 0)), face(0.35, 0, (0.012, 0)))),
        (11, M(R(head=(-3, 0, 0)))),
        (16, M(R(head=(12, 0, 0)))),
        (21, M(R(head=(-1, 0, 0)))),
        (28, NEU),
    ])
    A["shake_head"] = dict(kind="motion", keys=[
        (1, M(R(head=(0, 0, 0)), face())),
        (5, M(R(head=(2, 0, 18)), face(-0.5, 0, (-0.008, 12)))),
        (10, M(R(head=(2, 0, -18)))),
        (15, M(R(head=(2, 0, 16)))),
        (20, M(R(head=(2, 0, -14)))),
        (25, M(R(head=(1, 0, 5)))),
        (32, NEU),
    ])
    A["look_around"] = dict(kind="motion", keys=[
        (1, M(R(head=(0, 0, 0), chest=(0, 0, 0)), face())),
        (10, M(R(head=(-4, 0, 42), chest=(0, 0, 12)), face(0, 0.35, (0.025, 0)))),
        (22, M(R(head=(-4, 0, 44), chest=(0, 0, 13)))),
        (33, M(R(head=(-4, 0, -42), chest=(0, 0, -12)))),
        (45, M(R(head=(-4, 0, -44), chest=(0, 0, -13)))),
        (54, M(R(head=(0, 0, 0), chest=(0, 0, 0)), face(0.2, 0, (0.015, 0)))),
        (60, NEU),
    ])
    A["jump"] = dict(kind="motion", keys=[
        (1, M(L(root=(0, 0, 0), hips=(0, 0, 0)), R(chest=(0, 0, 0), head=(0, 0, 0)), both("thigh", (0, 0, 0)),
              both("shin", (0, 0, 0)), both("foot", (0, 0, 0)), both("upper_arm", (0, -5, 0)),
              both("forearm", (-10, 0, 0)), face())),
        (8, M(L(hips=(0, 0, -0.17)), R(chest=(20, 0, 0), head=(-14, 0, 0)), both("thigh", (-40, 0, 0)),
              both("shin", (80, 0, 0)), both("foot", (-40, 0, 0)), both("upper_arm", (38, -10, 0)),
              both("forearm", (-20, 0, 0)), face(0.3, 0.2, (0.01, 0)))),
        (12, M(L(root=(0, 0, 0.25), hips=(0, 0, 0)), R(chest=(-6, 0, 0), head=(0, 0, 0)), both("thigh", (-4, 0, 0)),
               both("shin", (4, 0, 0)), both("foot", (18, 0, 0)), both("upper_arm", (-160, -14, 0)),
               both("forearm", (-8, 0, 0)), face(0.9, 0.4, (0.035, 0), (1.1, 1.15, 1.1)))),
        (18, M(L(root=(0, 0, 0.62)), both("thigh", (-38, 0, 0)), both("shin", (62, 0, 0)), both("foot", (-20, 0, 0)),
               both("upper_arm", (-168, -26, 0)))),
        (24, M(L(root=(0, 0, 0.18)), both("thigh", (-10, 0, 0)), both("shin", (12, 0, 0)), both("foot", (0, 0, 0)))),
        (27, M(L(root=(0, 0, 0), hips=(0, 0, -0.12)), R(chest=(12, 0, 0), head=(-8, 0, 0)), both("thigh", (-30, 0, 0)),
               both("shin", (60, 0, 0)), both("foot", (-30, 0, 0)), both("upper_arm", (-40, -22, 0)),
               face(0.8, 0.1, (0.02, 0), (1, 1, 1)))),
        (34, M(L(hips=(0, 0, 0)), R(chest=(0, 0, 0), head=(0, 0, 0)), both("thigh", (0, 0, 0)), both("shin", (0, 0, 0)),
               both("foot", (0, 0, 0)), both("upper_arm", (0, -5, 0)), face(0.4, 0, (0.01, 0)))),
        (42, NEU),
    ])

    # ---- locomotion loops (render_scenes moves the root; these stay in place)
    walk = []
    for f, sgn, passing in ((1, 1, False), (9, 1, True), (17, -1, False), (25, -1, True)):
        if passing:
            fwd = "R" if sgn > 0 else "L"   # the leg swinging through
            walk.append((f, M({f"thigh.{fwd}": {"r": (-6, 0, 0)}, f"shin.{fwd}": {"r": (42, 0, 0)},
                               f"thigh.{'L' if fwd == 'R' else 'R'}": {"r": (4, 0, 0)},
                               f"shin.{'L' if fwd == 'R' else 'R'}": {"r": (6, 0, 0)}},
                              L(hips=(0, 0, 0.015)), both("upper_arm", (0, -5, 0)))))
        else:
            walk.append((f, M(R(thigh_L=(-26 * sgn, 0, 0), thigh_R=(26 * sgn, 0, 0), shin_L=(6, 0, 0),
                                shin_R=(14, 0, 0), upper_arm_L=(24 * sgn, -6, 0), upper_arm_R=(-24 * sgn, 6, 0),
                                chest=(3, 0, 5 * sgn), head=(-3, 0, -4 * sgn)),
                              both("forearm", (-24, 0, 0)), L(hips=(0, 0, -0.03)))))
    A["walk"] = dict(kind="loop", length=32, keys=walk)
    run = []
    for f, sgn, flight in ((1, 1, False), (6, 1, True), (11, -1, False), (16, -1, True)):
        if flight:
            rec = "R" if sgn > 0 else "L"
            oth = "L" if rec == "R" else "R"
            run.append((f, M({f"thigh.{rec}": {"r": (-25, 0, 0)}, f"shin.{rec}": {"r": (105, 0, 0)},
                              f"thigh.{oth}": {"r": (10, 0, 0)}, f"shin.{oth}": {"r": (30, 0, 0)}},
                             L(hips=(0, 0, 0.06)), both("upper_arm", (0, -8, 0)))))
        else:
            run.append((f, M(R(thigh_L=(-52 * sgn, 0, 0), thigh_R=(38 * sgn, 0, 0),
                               shin_L=(20 if sgn > 0 else 70, 0, 0), shin_R=(70 if sgn > 0 else 20, 0, 0),
                               upper_arm_L=(45 * sgn, -8, 0), upper_arm_R=(-50 * sgn, 8, 0),
                               chest=(14, 0, 7 * sgn), head=(-10, 0, -5 * sgn)),
                             both("forearm", (-88, 0, 0)), L(hips=(0, 0, -0.02)))))
    A["run"] = dict(kind="loop", length=20, keys=run)
    missing = set(KIT["actions"]) - set(A)
    assert not missing, f"actions missing from build_host.py: {missing}"
    return A


def _norm_keys(d: dict) -> dict:
    """'a' (aim direction) and 'r' (euler) both drive the rotation channel: store as r=(mode, value)."""
    out: dict = {}
    for b, cd in d.items():
        if b == "_neutral":
            out[b] = cd
            continue
        ch = {}
        for k, v in cd.items():
            if k == "a":
                ch["r"] = ("a", tuple(v))
            elif k == "r":
                ch["r"] = ("e", tuple(v))
            else:
                ch[k] = tuple(v)
        out[b] = ch
    return out


def _neutral_ch(b, k):
    return ("e", neutral(b, k)) if k == "r" else neutral(b, k)


def write_action(rig, name, spec):
    keys: dict[int, dict] = {}
    for f, d in spec["keys"]:
        keys[f] = M(keys.get(f, {}), d)
    keys = {f: _norm_keys(d) for f, d in keys.items()}
    frames = sorted(keys)
    chans = sorted({(b, k) for d in keys.values() for b, cd in d.items() if b != "_neutral" for k in cd})
    loop = spec["kind"] == "loop"
    if loop:
        frames.append(spec["length"] + 1)
    w = ru.ActionWriter(rig, name)
    cur: dict = {}
    cur_q: dict = {}
    first_vals: dict = {}
    for i, f in enumerate(frames):
        d = keys.get(f, {})
        is_first, is_last = i == 0, i == len(frames) - 1
        todo = {}
        if loop and is_last:
            todo = dict(first_vals)
        elif is_first or d.get("_neutral"):
            todo = {c: d.get(c[0], {}).get(c[1], _neutral_ch(*c)) for c in chans}
        elif is_last:
            todo = {c: d.get(c[0], {}).get(c[1], cur.get(c, _neutral_ch(*c))) for c in chans}
        else:
            todo = {(b, k): v for b, cd in d.items() if b != "_neutral" for k, v in cd.items()}
        # parents first, so an aimed forearm knows how its upper arm is posed at this frame
        for (b, k), v in sorted(todo.items(), key=lambda kv: (depth(kv[0][0]), kv[0])):
            if k == "r":
                mode, val = v
                if mode == "e":
                    q = Euler([math.radians(a) for a in val], "XYZ").to_quaternion()
                else:
                    chain, p = [], PARENT.get(b)
                    while p and p not in LIMB_BASE:
                        chain.insert(0, p)
                        p = PARENT.get(p)
                    acc = Quaternion()
                    for c in chain:
                        acc = acc @ cur_q.get(c, Quaternion())
                    q = REST_DIR[b].rotation_difference(acc.inverted() @ Vector(val).normalized())
                w.rotq(b, f, q)
                cur_q[b] = q
            elif k == "l":
                w.loc(b, f, v)
            else:
                w.scale(b, f, v)
            cur[(b, k)] = v
            if is_first:
                first_vals[(b, k)] = v
    act = w.finish()
    act["kind"] = spec["kind"]
    act["length"] = int(frames[-1] - (1 if loop else 0)) if loop else int(frames[-1])
    act["hold"] = int(spec.get("hold", frames[-1]))
    act["max_hold"] = int(spec.get("max_hold", 0))
    if spec["kind"] == "pose":  # moving hold: tiny noise on body rotations so held poses never freeze
        rnd = random.Random(name)
        for fc in w.cb.fcurves:
            if "rotation_quaternion" in fc.data_path and fc.array_index > 0 and not any(
                    s in fc.data_path for s in ("eye", "brow", "mouth")):
                m = fc.modifiers.new("NOISE")
                m.scale = 28
                m.strength = 0.018
                m.phase = rnd.uniform(0, 100)
    return act


# ------------------------------------------------------------------ sets
def char_lights(c, key=500, fill=180, rim=450, key_col="#FFF4E6", rim_col="#FFFFFF"):
    light("KeyLight", "AREA", (-2.6, -3.6, 3.0), (0, 0, 1.5), key, key_col, 1.5, c, shadow=True)
    light("FillLight", "AREA", (3.2, -2.8, 2.2), (0, 0, 1.3), fill, "#E6F0FF", 3.0, c)
    light("RimLight", "AREA", (1.2, 2.6, 3.6), (0, 0, 1.6), rim, rim_col, 2.0, c)


def voxel_tree(name, x, y, h, c, s=1.0):
    box(f"Trunk_{name}", (0.45 * s, 0.45 * s, h), (x, y, h / 2), "#8B5A2B", c, 0.03)
    greens = ["#3FA34D", "#57C26A", "#2E8B3E"]
    box(f"Leaves_{name}a", (1.9 * s, 1.9 * s, 1.3 * s), (x, y, h + 0.5 * s), greens[0], c, 0.06)
    box(f"Leaves_{name}b", (1.3 * s, 1.3 * s, 0.9 * s), (x + 0.15 * s, y - 0.1 * s, h + 1.5 * s), greens[1], c, 0.06)
    box(f"Leaves_{name}c", (0.7 * s, 0.7 * s, 0.5 * s), (x - 0.1 * s, y, h + 2.2 * s), greens[2], c, 0.05)


def build_studio():
    c = coll("SET_studio")
    box("Floor_studio", (40, 40, 0.4), (0, 0, -0.32), "#A3ACD9", c, 0.0)
    stud_field("Studs_studio", -7, 7, -4, 4, -0.12, "#A3ACD9", c, 0.5)
    cyl("Podium_top", 1.05, 0.12, (0, 0, -0.06), "#D9DCEA", c, 40)
    cyl("Podium_ring", 1.12, 0.06, (0, 0, -0.09), "#F5C542", c, 40)
    box("Wall_studio", (18, 0.3, 10), (0, 4.0, 4.6), "#5B5FEF", c, 0.0, rough=0.7)
    for i, x in enumerate((-5.2, -3.1, 3.1, 5.2)):
        box(f"Stripe_{i}", (0.5, 0.1, 10), (x, 3.82, 4.6), "#6E72FF", c, 0.0, rough=0.7)
    text("QBig_y", "?", 2.6, (-1.9, 3.6, 3.3), "#F5C542", c, 0.18, (90, 0, 14))
    text("QBig_r", "?", 1.6, (2.1, 3.6, 1.6), "#E94F37", c, 0.14, (90, 0, -16))
    text("QBig_t", "?", 1.1, (3.6, 3.6, 3.4), "#2EC4B6", c, 0.12, (90, 0, 8))
    text("QBig_w", "?", 0.9, (-3.6, 3.6, 1.2), "#FFFFFF", c, 0.1, (90, 0, -10))
    for i, (x, y, z, s, hexc) in enumerate(((-2.6, 1.6, 0.25, 0.5, "#E94F37"), (-2.1, 2.0, 0.25, 0.5, "#F5C542"),
                                            (-2.35, 1.8, 0.75, 0.5, "#2EC4B6"), (2.5, 1.8, 0.3, 0.6, "#F5C542"),
                                            (3.0, 2.3, 0.3, 0.6, "#FF8C42"), (2.7, 2.0, 0.9, 0.6, "#E94F37"))):
        box(f"Brick_{i}", (s, s, s), (x, y, z - 0.12), hexc, c, 0.03, rot=(0, 0, 10 * i), coat=0.2)
        cyl(f"BrickStud_{i}", s * 0.18, 0.06, (x, y, z - 0.12 + s / 2 + 0.03), hexc, c, 12)
    char_lights(c, 380, 140, 450, rim_col="#FFD27A")
    light("WallWash", "AREA", (0, 0.5, 6.5), (0, 4.0, 3.0), 450, "#C9CBFF", 5.0, c)
    return c, world("W_studio", "#3A3C8C", strength=0.6)


def building(i, x, y, w, d, h, hexc, c):
    box(f"Bldg_{i}", (w, d, h), (x, y, h / 2 - 0.12), hexc, c, 0.05)
    box(f"Roof_{i}", (w + 0.2, d + 0.2, 0.3), (x, y, h - 0.12 + 0.15), "#FFFFFF", c, 0.04)
    nx, nz = max(1, int((w - 0.8) / 1.1)), max(1, int((h - 1.6) / 1.5))
    win = box(f"Win_{i}", (0.6, 0.08, 0.8),
              (x - (nx - 1) * 1.1 / 2, y - d / 2 - 0.02, 1.4), "#CFEFFF", c, 0.0, emit=0.25)
    for axis, n, step in ((0, nx, 1.1), (2, nz, 1.5)):
        m = win.modifiers.new(f"Arr{axis}", "ARRAY")
        m.count = n
        m.use_relative_offset = False
        m.use_constant_offset = True
        off = [0.0, 0.0, 0.0]
        off[axis] = step
        m.constant_offset_displace = off


def car(i, x, y, heading, hexc, c):
    rot = (0, 0, heading)
    hr = math.radians(heading)
    fx, fy = math.cos(hr), math.sin(hr)
    sx, sy = -fy, fx
    box(f"CarBody_{i}", (1.9, 0.95, 0.45), (x, y, -0.12 + 0.42), hexc, c, 0.06, rot=rot, coat=0.4)
    box(f"CarCab_{i}", (1.0, 0.85, 0.42), (x - 0.1 * fx, y - 0.1 * fy, -0.12 + 0.85), "#DDF3FF", c, 0.06, rot=rot)
    for j, (a, b) in enumerate(((0.6, 0.5), (0.6, -0.5), (-0.6, 0.5), (-0.6, -0.5))):
        cyl(f"Wheel_{i}{j}", 0.22, 0.16, (x + a * fx + b * sx, y + a * fy + b * sy, -0.12 + 0.22), "#1E1E24", c, 16,
            rot=(90, 0, heading))


def build_city():
    c = coll("SET_city_roundabout")
    box("Asphalt_city", (80, 80, 0.2), (0, 0, -0.22), "#4A4E5A", c, 0.0, rough=0.85)
    box("Sidewalk_city", (18, 7.0, 0.4), (0, -1.9, -0.2), "#9AA2B2", c, 0.0)
    stud_field("Studs_city", -8, 8, -5, 1.5, 0.0, "#9AA2B2", c, 0.5)
    box("Curb_city", (18, 0.25, 0.44), (0, 1.58, -0.2), "#F2F2F2", c, 0.02)
    C = Vector((1.5, 9.5, 0))
    cyl("Island_city", 3.2, 0.3, (C.x, C.y, -0.15), "#5BC25B", c, 40)
    cyl("IslandCurb_city", 3.35, 0.26, (C.x, C.y, -0.17), "#F2F2F2", c, 40)
    for k in range(28):
        a = 2 * math.pi * k / 28
        r = 4.9
        box(f"Dash_{k}", (0.18, 0.7, 0.03), (C.x + r * math.cos(a), C.y + r * math.sin(a), -0.115), "#FFFFFF", c,
            0.0, rot=(0, 0, math.degrees(a)), rough=0.6)
    box("Pedestal_city", (1.4, 1.4, 0.9), (C.x, C.y, 0.45), "#F2F2F2", c, 0.05)
    text("Monument_city", "?", 3.0, (C.x, C.y, 1.9), "#F5C542", c, 0.3, (90, 0, 0), emit=0.0)
    voxel_tree("isl1", C.x - 2.0, C.y + 0.8, 1.2, c, 0.7)
    voxel_tree("isl2", C.x + 2.1, C.y + 1.0, 1.2, c, 0.6)
    for k, ang in enumerate((235, 300, 150)):
        a = math.radians(ang)
        car(k, C.x + 5.7 * math.cos(a), C.y + 5.7 * math.sin(a), ang + 90,
            ["#E94F37", "#2EC4B6", "#F5C542"][k], c)
    for i, b in enumerate(((-9, 15, 5, 5, 10, "#FF8C42"), (-3.5, 18, 5, 5, 14, "#5B5FEF"),
                           (2.8, 19, 5, 4, 9, "#2EC4B6"), (8.5, 16, 5, 5, 12, "#E94F37"),
                           (14, 10, 5, 6, 8, "#F5C542"), (-14, 9.5, 5, 6, 9, "#8FD694"),
                           (-11.5, 3.5, 4, 5, 6, "#FFB4A2"), (12.5, 3.5, 4, 5, 7, "#B8C0FF"))):
        building(i, *b, c)
    for k, x in enumerate((-2.8, 3.0)):
        cyl(f"Pole_{k}", 0.06, 3.4, (x, 1.1, 1.7), "#3B3F4A", c, 10)
        box(f"Lamp_{k}", (0.5, 0.3, 0.2), (x, 1.0, 3.45), "#FFE9A8", c, 0.03, emit=1.5)
    sun = light("Sun_city", "SUN", (0, 0, 10), (0.9, 1.2, 8.6), 2.8, "#FFF1DC", collection=c, angle=4)
    sun.location = (0, 0, 10)
    char_lights(c, 200, 70, 320)
    return c, world("W_city_roundabout", "#CFEFFF", "#3E9BF0", ambient="#A8D4FF", strength=0.9)


def build_park():
    c = coll("SET_park")
    box("Grass_park", (80, 80, 0.4), (0, 0, -0.2), "#6CCB5F", c, 0.0, rough=0.8)
    stud_field("Studs_park", -8, 8, -5, 16, 0.0, "#6CCB5F", c, 0.5, rough=0.7)
    box("Path_park", (24, 1.8, 0.08), (0, 3.4, 0.04), "#E2C290", c, 0.01, rot=(0, 0, 8), rough=0.8)
    for i, (x, y, h, s) in enumerate(((-3.2, 5.2, 1.6, 1.0), (3.6, 6.8, 1.8, 1.1), (-6.5, 9.5, 1.5, 1.0),
                                      (1.0, 11.5, 2.0, 1.2), (6.5, 12.5, 1.7, 1.0), (-2.8, 14.0, 1.9, 1.1),
                                      (-8.5, 4.0, 1.4, 0.9), (8.8, 5.0, 1.5, 0.9))):
        voxel_tree(str(i), x, y, h, c, s)
    bx, by = 2.0, 2.1
    box("Bench_seat", (1.8, 0.5, 0.1), (bx, by, 0.5), "#C47A3A", c, 0.02)
    box("Bench_back", (1.8, 0.1, 0.45), (bx, by + 0.24, 0.8), "#C47A3A", c, 0.02)
    for j, dx in enumerate((-0.75, 0.75)):
        box(f"Bench_leg{j}", (0.1, 0.45, 0.5), (bx + dx, by, 0.25), "#5A3A22", c, 0.0)
    rnd = random.Random(3)
    for k in range(26):
        x, y = rnd.uniform(-5.5, 5.5), rnd.uniform(-2.5, 7)
        if abs(x) < 1.3 and y < 1.5:
            continue
        hexc = rnd.choice(["#E94F37", "#F5C542", "#FF8FB1", "#FFFFFF", "#B48CFF"])
        box(f"Stem_{k}", (0.05, 0.05, 0.25), (x, y, 0.125), "#2E8B3E", c, 0.0)
        box(f"Flower_{k}", (0.16, 0.16, 0.12), (x, y, 0.3), hexc, c, 0.02)
    for k, (x, y, z, s) in enumerate(((-12, 45, 13, 3), (6, 50, 15, 4), (18, 42, 11, 3), (-25, 55, 16, 4))):
        box(f"Cloud_{k}a", (s * 2.2, s, s * 0.7), (x, y, z), "#FFFFFF", c, 0.1, emit=0.4)
        box(f"Cloud_{k}b", (s * 1.2, s, s * 0.6), (x + s * 0.4, y, z + s * 0.5), "#FFFFFF", c, 0.1, emit=0.4)
    light("Sun_park", "SUN", (0, 0, 10), (1.2, 1.0, 8.5), 3.0, "#FFF0D6", collection=c, angle=5)
    char_lights(c, 190, 70, 320, rim_col="#FFE7B0")
    return c, world("W_park", "#DDF4FF", "#58B4F5", ambient="#B3DCFF", strength=0.9)


def build_bedroom():
    c = coll("SET_bedroom")
    fl = box("Floor_bedroom", (16, 14, 0.2), (0, 0, -0.1), "#D9A066", c, 0.0, rough=0.6)
    m = fl.data.materials[0]
    nt = m.node_tree
    bsdf = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")
    br = nt.nodes.new("ShaderNodeTexBrick")
    br.inputs["Color1"].default_value = col("#D9A066")
    br.inputs["Color2"].default_value = col("#C98F55")
    br.inputs["Mortar"].default_value = col("#8A5A30")
    br.inputs["Scale"].default_value = 1.0
    br.inputs["Mortar Size"].default_value = 0.012
    br.inputs["Brick Width"].default_value = 1.6
    br.inputs["Row Height"].default_value = 0.3
    nt.links.new(br.outputs["Color"], bsdf.inputs["Base Color"])
    box("BackWall_bedroom", (16, 0.3, 14), (0, 3.4, 7.0), "#A9D3F5", c, 0.0, rough=0.8)
    box("SideWallL_bedroom", (0.3, 14, 14), (-5.2, 0, 7.0), "#FFD6E0", c, 0.0, rough=0.8)
    box("SideWallR_bedroom", (0.3, 14, 14), (5.2, 0, 7.0), "#FFD6E0", c, 0.0, rough=0.8)
    box("Skirting_bedroom", (16, 0.1, 0.18), (0, 3.22, 0.09), "#FFFFFF", c, 0.0)
    cyl("Rug_bedroom", 1.5, 0.016, (0, 0, 0.008), "#F5C542", c, 40, rough=0.9)
    cyl("RugIn_bedroom", 1.1, 0.02, (0, 0, 0.01), "#E94F37", c, 40, rough=0.9)
    bx, by = 2.5, 2.0
    box("BedFrame", (1.9, 2.5, 0.45), (bx, by, 0.225), "#8B5A2B", c, 0.04)
    box("BedMattress", (1.8, 2.4, 0.26), (bx, by, 0.58), "#F7F7F7", c, 0.06)
    box("BedBlanket", (1.86, 1.7, 0.14), (bx, by - 0.4, 0.72), "#2EC4B6", c, 0.06)
    box("BedPillow", (1.2, 0.45, 0.2), (bx, by + 0.85, 0.8), "#FFFFFF", c, 0.08)
    box("BedHead", (2.0, 0.15, 1.3), (bx, 3.15, 0.65), "#8B5A2B", c, 0.04)
    dx, dy = -2.6, 2.6
    box("DeskTop", (1.7, 0.8, 0.08), (dx, dy, 0.95), "#F2F2F2", c, 0.02)
    for j, (ox, oy) in enumerate(((-0.75, -0.32), (0.75, -0.32), (-0.75, 0.32), (0.75, 0.32))):
        box(f"DeskLeg{j}", (0.07, 0.07, 0.91), (dx + ox, dy + oy, 0.455), "#9AA0AA", c, 0.0)
    box("Monitor", (0.95, 0.07, 0.58), (dx, dy + 0.15, 1.42), "#22252E", c, 0.02)
    box("Screen", (0.85, 0.02, 0.48), (dx, dy + 0.105, 1.42), "#5B5FEF", c, 0.0, emit=1.2)
    box("MonStand", (0.1, 0.1, 0.18), (dx, dy + 0.18, 1.08), "#22252E", c, 0.0)
    for j, (h, hexc) in enumerate(((0.06, "#E94F37"), (0.05, "#2EC4B6"), (0.07, "#F5C542"))):
        box(f"Book{j}", (0.3, 0.22, h), (dx + 0.55, dy - 0.15, 0.99 + 0.07 * j + h / 2), hexc, c, 0.01)
    box("WindowFrame", (1.7, 0.14, 1.5), (-1.7, 3.22, 2.3), "#FFFFFF", c, 0.03)
    box("WindowGlass", (1.5, 0.05, 1.3), (-1.7, 3.15, 2.3), "#BFE8FF", c, 0.0, emit=1.6)
    box("WindowBar", (0.06, 0.06, 1.3), (-1.7, 3.12, 2.3), "#FFFFFF", c, 0.0)
    box("Poster", (1.0, 0.04, 1.3), (1.5, 3.24, 2.5), "#E94F37", c, 0.0)
    text("PosterQ", "?", 0.9, (1.5, 3.195, 2.55), "#FFFFFF", c, 0.02, (90, 0, 0))
    box("Shelf", (1.4, 0.3, 0.06), (1.6, 3.1, 1.55), "#FFFFFF", c, 0.01)
    for j, hexc in enumerate(("#5B5FEF", "#F5C542", "#2EC4B6", "#E94F37")):
        box(f"ShelfBook{j}", (0.14, 0.22, 0.32), (1.15 + 0.2 * j, 3.08, 1.74), hexc, c, 0.01)
    light("WindowLight", "AREA", (-1.7, 2.6, 2.4), (0.5, -1.0, 0.8), 160, "#DDF2FF", 1.6, c)
    light("Ceiling", "AREA", (0, 0.5, 5.5), (0, 0.5, 0), 160, "#FFE7C4", 4.0, c)
    char_lights(c, 300, 110, 300, key_col="#FFF0DC", rim_col="#FFE0B0")
    return c, world("W_bedroom", "#FFE8CC", strength=0.3)


# ------------------------------------------------------------------ cameras
TARGET = Vector((0, 0, 1.76))
CAMS = {
    # name: dist, pitch(+ = above), yaw(+ = toward screen right), lens, face_y (from top, 0..1)
    "close_up": (3.3, 2, 0, 50, 0.44),
    "medium": (3.9, 6, -10, 40, 0.39),
    "wide": (5.4, 16, 8, 30, 0.36),
    "low_angle": (3.0, -24, 12, 30, 0.42),
}


def build_cameras():
    c = coll("CAMERAS")
    for name, (dist, pitch, yaw, lens, face_y) in CAMS.items():
        cd = bpy.data.cameras.new("CAM_" + name)
        cd.lens = lens
        cd.sensor_fit = "AUTO"
        cd.sensor_width = 36
        cd.clip_start = 0.1
        cd.clip_end = 250
        cd.shift_y = -(0.5 - face_y)
        ob = bpy.data.objects.new("CAM_" + name, cd)
        p, y = math.radians(pitch), math.radians(yaw)
        ob.location = TARGET + dist * Vector((math.cos(p) * math.sin(y), -math.cos(p) * math.cos(y), math.sin(p)))
        aim(ob, TARGET)
        ob["dist"] = dist
        ob["face_y"] = face_y
        c.objects.link(ob)


def framing_report(scene) -> dict:
    out = {}
    pts = {"cap_top": (0, 0, 2.13), "brow": (0, -0.3, 1.93), "face": (0, -0.29, 1.76), "mouth": (0, -0.29, 1.62),
           "chin": (0, -0.29, 1.48), "hips": (0, -0.2, 0.9), "feet": (0, -0.3, 0.0),
           "hand_out_L": (0.78, 0, 1.0), "hand_out_R": (-0.78, 0, 1.0)}
    for name in CAMS:
        cam = bpy.data.objects["CAM_" + name]
        row = {}
        for k, co in pts.items():
            v = world_to_camera_view(scene, cam, Vector(co))
            row[k] = [round(v.x, 3), round(1 - v.y, 3)]
        out[name] = row
    return out


# ------------------------------------------------------------------ render settings
def render_settings(scene):
    scene.render.engine = "BLENDER_EEVEE"
    scene.render.resolution_x = CFG["video"]["width"]
    scene.render.resolution_y = CFG["video"]["height"]
    scene.render.resolution_percentage = 100
    scene.render.fps = FPS
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.image_settings.color_depth = "8"
    scene.render.image_settings.compression = 15
    scene.render.use_motion_blur = False
    ee = scene.eevee
    safe_set(ee, "taa_render_samples", 8)  # ~0.8 s/frame at 1080x1920 on a T1000
    safe_set(ee, "use_raytracing", False)
    safe_set(ee, "use_shadows", True)
    safe_set(ee, "shadow_ray_count", 1)
    safe_set(ee, "shadow_step_count", 4)
    safe_set(ee, "shadow_resolution_scale", 0.5)
    try:
        scene.view_settings.view_transform = "Standard"
        scene.view_settings.look = "None"
    except TypeError as exc:
        print("  view transform:", exc)
    scene.view_settings.exposure = -0.35


def main():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.name = "Host"
    render_settings(scene)
    host = coll("HOST")
    rig = build_character(host)
    for name, spec in actions_spec().items():
        write_action(rig, name, spec)
    worlds = {}
    for builder in (build_studio, build_city, build_park, build_bedroom):
        c, w = builder()
        worlds[c.name] = w
    missing = {s for s in KIT["sets"]} - {c.name[4:] for c in bpy.data.collections if c.name.startswith("SET_")}
    assert not missing, f"sets missing from build_host.py: {missing}"
    build_cameras()
    for c in bpy.data.collections:
        if c.name.startswith("SET_") and c.name != "SET_studio":
            c.hide_render = True
            c.hide_viewport = True
    scene.world = bpy.data.worlds["W_studio"]
    scene.camera = bpy.data.objects["CAM_medium"]
    ad = rig.animation_data_create()
    ad.action = bpy.data.actions["idle"]
    bpy.context.view_layer.update()
    report = {
        "actions": sorted(a.name for a in bpy.data.actions),
        "sets": sorted(c.name for c in bpy.data.collections if c.name.startswith("SET_")),
        "cameras": sorted(o.name for o in bpy.data.objects if o.type == "CAMERA"),
        "host_tris": sum(sum(len(p.vertices) - 2 for p in o.data.polygons) for o in host.objects if o.type == "MESH"),
        "host_dims": [round(v, 3) for v in (2 * 0.77, 0.81, 2.13)],
        "framing": framing_report(scene),
    }
    ad.action = None
    bpy.context.preferences.filepaths.save_version = 0  # no host.blend1 backups
    bpy.ops.wm.save_as_mainfile(filepath=str(OUT), compress=True)
    print("@@JSON@@" + json.dumps(report))


if __name__ == "__main__":
    main()
