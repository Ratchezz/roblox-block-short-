"""Shared helpers for build_host.py and render_scenes.py (runs inside Blender).

Poses are written in "rest armature axes": a rotation (x, y, z) in degrees is applied
to a bone relative to its parent, with the axes as they are in the rest pose
(+X = character's left, -Y = toward the camera / character's front, +Z = up).
That makes the action tables readable:
    arm forward  = X negative      head nod down = X positive
    left arm out = Y negative      right arm out = Y positive
    face turns to character's left (screen right) = Z positive
"""
from __future__ import annotations

import math

import bpy
from bpy_extras import anim_utils
from mathutils import Euler, Quaternion, Vector

# bones whose "l" values are raw channel values (drivers read them) instead of armature-space offsets
RAW_LOC_BONES = {"mouth_ctrl"}


def rest_rot(rig, bone: str):
    return rig.data.bones[bone].matrix_local.to_3x3()


def local_quat(rig, bone: str, deg) -> Quaternion:
    rest = rest_rot(rig, bone)
    q = Euler([math.radians(a) for a in deg], "XYZ").to_matrix()
    return (rest.inverted() @ q @ rest).to_quaternion()


def local_loc(rig, bone: str, vec) -> Vector:
    if bone in RAW_LOC_BONES:
        return Vector(vec)
    return rest_rot(rig, bone).inverted() @ Vector(vec)


class ActionWriter:
    """Write keys straight into a slotted action (5.x channelbags), no frame_set needed."""

    def __init__(self, rig, name: str, replace: bool = True):
        old = bpy.data.actions.get(name)
        if old is not None and replace:
            bpy.data.actions.remove(old)
        self.rig = rig
        self.act = bpy.data.actions.new(name)
        self.act.use_fake_user = True
        self.slot = self.act.slots.new(id_type="OBJECT", name=rig.name)
        self.cb = anim_utils.action_ensure_channelbag_for_slot(self.act, self.slot)
        self._last_q: dict[str, Quaternion] = {}

    def _fc(self, bone: str, prop: str, i: int):
        return self.cb.fcurves.ensure(f'pose.bones["{bone}"].{prop}', index=i, group_name=bone)

    def rot(self, bone: str, frame: float, deg) -> None:
        self.rotq(bone, frame, Euler([math.radians(a) for a in deg], "XYZ").to_quaternion())

    def rotq(self, bone: str, frame: float, q_arm: Quaternion) -> None:
        """q_arm: rotation relative to the parent, in rest armature axes."""
        rest = rest_rot(self.rig, bone)
        q = (rest.inverted() @ q_arm.to_matrix() @ rest).to_quaternion()
        prev = self._last_q.get(bone)
        if prev is not None and prev.dot(q) < 0:
            q.negate()
        self._last_q[bone] = q
        for i in range(4):
            self._fc(bone, "rotation_quaternion", i).keyframe_points.insert(frame, q[i], options={"FAST"})

    def loc(self, bone: str, frame: float, vec) -> None:
        v = local_loc(self.rig, bone, vec)
        for i in range(3):
            self._fc(bone, "location", i).keyframe_points.insert(frame, v[i], options={"FAST"})

    def scale(self, bone: str, frame: float, vec) -> None:
        for i in range(3):
            self._fc(bone, "scale", i).keyframe_points.insert(frame, vec[i], options={"FAST"})

    def finish(self, interpolation: str = "BEZIER") -> bpy.types.Action:
        for fc in self.cb.fcurves:
            for kp in fc.keyframe_points:
                kp.interpolation = interpolation
                kp.handle_left_type = kp.handle_right_type = "AUTO_CLAMPED"
            fc.update()
        return self.act


def reset_pose(rig) -> None:
    for pb in rig.pose.bones:
        pb.location = (0, 0, 0)
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = (1, 0, 0, 0)
        pb.scale = (1, 1, 1)
