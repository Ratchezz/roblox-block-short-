"""Render every scene of a clip with the host (one Blender process for the whole clip).

    blender -b --disable-autoexec blender/host_r15.blend -P blender/render_scenes.py -- <clip_dir> [--draft] [--scenes 1,2] [--stills]
    (or host_procedural.blend; pipeline/s03_visuals.py picks and builds the right one)

Reads <clip>/script.json + <clip>/timings.json and writes <clip>/bg/frames_XX/f_0001.png ...
with exactly round(end*fps) - round(start*fps) frames per scene (same rule as
pipeline/s03_visuals.py). --stills renders one frame per scene to bg/still_XX.png instead.

Per scene: only its set is visible, its camera pushes in gently, the base talk (or idle)
loop runs the whole scene, the scene's action is layered on top (poses are held for most of
the scene, motions play once, walk/run enter from the side), and the mouth flaps on the
scene's word times.
"""
from __future__ import annotations

import argparse
import json
import math
import random
import sys
import time
from pathlib import Path

import bpy
from mathutils import Vector

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import rig_util as ru  # noqa: E402
import story_visuals as story  # noqa: E402

CFG = json.loads((ROOT / "config" / "channel.json").read_text(encoding="utf-8"))
KIT = json.loads((ROOT / "config" / "scene_kit.json").read_text(encoding="utf-8"))
FPS = CFG["video"]["fps"]
SC = bpy.context.scene
RIG = bpy.data.objects["HostRig"]
MOUTH = bpy.data.objects["Host_Mouth"]
CAM_BASE = {o.name: (o.location.copy(), o.rotation_euler.copy(), o.data.shift_y, o.data.lens)
            for o in bpy.data.objects if o.type == "CAMERA"}
LOCOMOTION = {"walk": 1.35, "run": 2.7}  # m/s
STORY_LOOPS = {"fart_loop", "eat", "float"}


def log(msg: str) -> None:
    print(msg, flush=True)


def scene_frames(t: dict) -> int:
    return max(1, round(t["end"] * FPS) - round(t["start"] * FPS))


# ------------------------------------------------------------------ set / camera
def apply_set(name: str) -> None:
    if f"SET_{name}" not in bpy.data.collections:
        name = "studio"
    for c in bpy.data.collections:
        if c.name.startswith("SET_"):
            on = c.name == f"SET_{name}"
            c.hide_render = not on
            c.hide_viewport = not on
    SC.world = bpy.data.worlds[f"W_{name}"]


def apply_camera(name: str, n: int, sid: int, set_name: str, action: str, props: set[str], strong: bool = False) -> None:
    cam = bpy.data.objects.get(f"CAM_{name}") or bpy.data.objects["CAM_medium"]
    for o in bpy.data.objects:
        if o.type == "CAMERA":
            o.animation_data_clear()
            o.location, o.rotation_euler, o.data.shift_y, o.data.lens = CAM_BASE[o.name]
    SC.camera = cam
    dist = cam["dist"]
    if name == "aerial" and set_name == "crowd_field":
        cam.location = (0, -11.7, 16.7)
        target = Vector((0, 6.5, 0.60))
        cam.rotation_euler = (target - cam.location).to_track_quat("-Z", "Y").to_euler()
        cam.data.shift_y, cam.data.lens, dist = -0.103, 34, (target - cam.location).length
    elif set_name == "space" and name == "wide":
        cam.location = (0, -5.85, 2.40)
        cam.rotation_euler = (Vector((0.08, 0, 1.67)) - cam.location).to_track_quat("-Z", "Y").to_euler()
        cam.data.shift_y = -0.04
    elif name == "medium" and "gas_bag" in props:
        orientation = cam.rotation_euler.to_matrix()
        cam.location += orientation @ Vector((-0.23, 0, 0.98))
        cam.data.shift_y = -0.12
    elif name == "wide" and action == "faint":
        cam.data.shift_y -= 0.045
    bpy.context.view_layer.update()
    base = cam.location.copy()
    m = cam.matrix_world.to_3x3()
    fwd, right = m @ Vector((0, 0, -1)), m @ Vector((1, 0, 0))
    push = dist * (0.10 if strong else 0.035 if set_name == "crowd_field" else 0.05)
    side = 0.04 * (1 if sid % 2 else -1)
    cam.location = base - right * side
    cam.keyframe_insert("location", frame=1)
    cam.location = base + fwd * push + right * side
    cam.keyframe_insert("location", frame=max(2, n))
    cam.location = base


# ------------------------------------------------------------------ body animation
def _slot(strip, act):
    if getattr(strip, "action_slot", None) is None and len(act.slots):
        strip.action_slot = act.slots[0]


def build_body(action: str, n: int, sid: int) -> dict:
    ru.reset_pose(RIG)
    ad = RIG.animation_data or RIG.animation_data_create()
    ad.action = None
    for tr in list(ad.nla_tracks):
        ad.nla_tracks.remove(tr)
    old = bpy.data.actions.get("_travel")
    if old:
        bpy.data.actions.remove(old)

    base = bpy.data.actions["idle" if action == "idle" else "talk"]
    blen = int(base["length"])
    phase = (sid * 37) % blen
    t0 = ad.nla_tracks.new()
    t0.name = "base"
    s0 = t0.strips.new("base", 1 - phase, base)
    _slot(s0, base)
    s0.repeat = math.ceil((n + phase) / blen) + 1
    s0.extrapolation = "HOLD"
    info = {"base": base.name, "action": action}
    act = bpy.data.actions.get(action)
    if act is None or action in ("idle", "talk"):
        return info

    t1 = ad.nla_tracks.new()
    t1.name = "gesture"
    kind = act["kind"]
    if action in LOCOMOTION:
        speed = LOCOMOTION[action]
        enter = round(2.2 / speed * FPS)
        enter = max(8, min(enter, n - 16))
        dist = speed * enter / FPS
        s1 = t1.strips.new(action, 1, act)
        _slot(s1, act)
        s1.repeat = max(1.0, (enter + 10) / int(act["length"]))
        s1.extrapolation = "NOTHING"
        s1.use_auto_blend = False
        s1.blend_out = 8
        side = 1 if sid % 2 == 0 else -1
        tw = ru.ActionWriter(RIG, "_travel")
        for f, x, rz in ((1, -dist * side, 90 * side), (enter, 0, 90 * side), (enter + 8, 0, 0)):
            tw.loc("root", f, (x, 0, 0))
            tw.rot("root", f, (0, 0, rz))
        tact = tw.finish("LINEAR")
        tact.use_fake_user = False
        t2 = ad.nla_tracks.new()
        t2.name = "travel"
        s2 = t2.strips.new("travel", 1, tact)
        _slot(s2, tact)
        s2.extrapolation = "HOLD"
        info.update(enter_frames=enter, distance=round(dist, 2))
        return info

    start = 1 if kind == "hold" or action in STORY_LOOPS else 2
    s1 = t1.strips.new(action, start, act)
    _slot(s1, act)
    s1.use_auto_blend = False
    s1.extrapolation = "NOTHING"
    natural = int(act["length"])
    if action in STORY_LOOPS:
        s1.repeat = max(1, math.ceil((n - 1) / natural))
    elif kind == "hold":
        s1.scale = max(0.05, min(1.0, (n - 1) / (natural - 1)))
        s1.extrapolation = "HOLD_FORWARD"
    elif kind == "pose":
        if action == "serious_stare":
            end = n + 4
            s1.blend_in = 3
        else:
            end = max(natural, round(0.72 * n))
            if act.get("max_hold"):
                end = min(end, max(natural, int(act["max_hold"])))
            s1.blend_in, s1.blend_out = 3, 10
        s1.action_frame_end = end
    else:
        s1.blend_in, s1.blend_out = 2, 4
    info.update(kind=kind, strip=[round(s1.frame_start), round(s1.frame_end)], strip_scale=s1.scale)
    return info


# ------------------------------------------------------------------ lip-sync
def build_mouth(words: list[dict], t0: float, sid: int) -> int:
    key = MOUTH.data.shape_keys
    kb = key.key_blocks["open"]
    ad = key.animation_data or key.animation_data_create()
    old = ad.action
    ad.action = None  # keep the smile/O drivers, drop last scene's lip-sync
    if old is not None:
        bpy.data.actions.remove(old)
    kb.value = 0.0
    rnd = random.Random(sid)
    keys: dict[float, float] = {1.0: 0.0}
    spans = [((w["start"] - t0) * FPS + 1, (w["end"] - t0) * FPS + 1) for w in words]
    for i, (s, e) in enumerate(spans):
        dur = max(1.5, e - s)
        flaps = max(1, round(dur / (0.15 * FPS)))
        step = dur / flaps
        for k in range(flaps):
            a = s + k * step
            keys[round(a + 0.45 * step, 1)] = rnd.uniform(0.55, 1.0)
            keys[round(a + step, 1)] = 0.15
        nxt = spans[i + 1][0] if i + 1 < len(spans) else None
        if nxt is None or nxt - e > 0.18 * FPS:
            keys[round(e + 2.5, 1)] = 0.0
    last = -1.0
    for f in sorted(keys):
        if f - last < 1.0:
            continue
        kb.value = keys[f]
        kb.keyframe_insert("value", frame=f)
        last = f
    kb.value = 0.0
    return len(keys)


# ------------------------------------------------------------------ main
def scene_options(sc, key):
    valid = set()
    for name in sc.get(key) or []:
        if isinstance(name, str) and name in KIT.get(key, {}):
            valid.add(name)
        else:
            log(f"[3d] warning: scene {sc['id']} ignores unknown {key} {name!r}")
    return valid


def setup_scene(sc: dict, t: dict, n: int, outro: bool = False) -> dict:
    action = sc.get("action") if sc.get("action") in KIT["actions"] else "talk"
    set_name = sc.get("set") if sc.get("set") in KIT["sets"] else "studio"
    camera = sc.get("camera") if sc.get("camera") in KIT["cameras"] else "medium"
    fx, props = scene_options(sc, "fx"), scene_options(sc, "props")
    if action == "eat":
        props.add("bean_can")
    apply_set(set_name)
    sid = int(sc["id"])
    apply_camera(camera, n, sid, set_name, action, props, strong=outro or action == "serious_stare")
    info = build_body(action, n, sid)
    info["mouth_keys"] = build_mouth(t.get("words", []), t["start"], sid)
    puffs = story.puff_frames(action, info.get("strip", [1])[0], info.get("strip_scale", 1), n, fx)
    events = story.apply(SC, RIG, action, set_name, camera, fx, props, puffs, n, sid)
    info.update(set=set_name, camera=camera, frames=n, fx=sorted(fx), props=sorted(props), events=events)
    SC.frame_start, SC.frame_end = 1, n
    return info


def main() -> None:
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("clip")
    ap.add_argument("--draft", action="store_true")
    ap.add_argument("--scenes", help="comma list of scene ids (default all)")
    ap.add_argument("--stills", action="store_true", help="one frame per scene → bg/still_XX.png")
    ap.add_argument("--samples", type=int)
    ap.add_argument("--out", help="output folder (default <clip>/bg)")
    args = ap.parse_args(argv)

    clip = Path(args.clip).resolve()
    script = json.loads((clip / "script.json").read_text(encoding="utf-8"))
    timings = json.loads((clip / "timings.json").read_text(encoding="utf-8"))
    out = Path(args.out).resolve() if args.out else clip / "bg"
    out.mkdir(parents=True, exist_ok=True)
    SC.render.resolution_x = CFG["video"]["width"]
    SC.render.resolution_y = CFG["video"]["height"]
    SC.render.resolution_percentage = 50 if args.draft else 100
    SC.render.fps = FPS
    if args.samples:
        SC.eevee.taa_render_samples = args.samples

    by_id = {int(s["id"]): s for s in script["scenes"]}
    wanted = {int(x) for x in args.scenes.split(",")} if args.scenes else None
    todo = [t for t in timings["scenes"] if wanted is None or int(t["id"]) in wanted]
    total_frames, t_start, report = 0, time.time(), []
    for i, t in enumerate(todo):
        sid = int(t["id"])
        sc = by_id.get(sid, {"id": sid})
        n = scene_frames(t)
        info = setup_scene(sc, t, n, outro=bool(sc.get("is_outro")))
        t1 = time.time()
        if args.stills:
            puffs = [event["t"] for event in info["events"] if event["kind"] == "fart"]
            sample = round(0.6 * n)
            if puffs:
                delay = 0.70 if info["set"] == "crowd_field" else 0.53
                sample = 1 + round((puffs[0] + delay) * FPS)
            elif info["action"] == "eat":
                sample = 28
            SC.frame_set(max(1, min(n, sample)))
            SC.render.filepath = str(out / f"still_{sid:02d}.png")
            bpy.ops.render.render(write_still=True)
            rendered = 1
        else:
            fdir = out / f"frames_{sid:02d}"
            fdir.mkdir(parents=True, exist_ok=True)
            for old in fdir.glob("f_*.png"):
                old.unlink()
            SC.render.filepath = str(fdir / "f_")
            bpy.ops.render.render(animation=True)
            rendered = len(list(fdir.glob("f_*.png")))
            if rendered != n:
                raise SystemExit(f"scene {sid}: rendered {rendered} frames, expected {n}")
            (out / f"sfx_{sid:02d}.json").write_text(json.dumps(info["events"], indent=2) + "\n", encoding="utf-8")
        dt = time.time() - t1
        total_frames += rendered
        info.update(seconds=round(dt, 1), s_per_frame=round(dt / max(1, rendered), 3))
        report.append(info)
        log(f"[3d] scene {sid} ({i + 1}/{len(todo)}): {info['action']} · {info['set']} · {info['camera']} · "
            f"{rendered} frames in {dt:.0f}s ({dt / max(1, rendered):.2f} s/frame)")
    elapsed = time.time() - t_start
    log("@@JSON@@" + json.dumps({"frames": total_frames, "seconds": round(elapsed, 1),
                                 "s_per_frame": round(elapsed / max(1, total_frames), 3), "scenes": report}))


if __name__ == "__main__":
    main()
