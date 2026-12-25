# SPDX-License-Identifier: GPL-3.0-or-later
#
# The stage a film in parts has through all of them - its pieces, each a molecule becoming the next, or its steps, each a
# motion of one molecule or such a change: the camera's one move.
#
# Copyright (C) 2026 Meno contributors
#
# This program is free software: you can redistribute it and/or modify it
# under the terms of the GNU General Public License as published by the Free
# Software Foundation, either version 3 of the License, or (at your option)
# any later version. It is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU General
# Public License, in this folder's LICENSE, for more details.
"""The camera of a film in parts (docs/blender-presets.md, *A motion*): one move from its first frame to its last, whatever
the parts are, each framing the molecule it shows. Executed after the kit (motionkit.py), in its namespace, by motion_kit.py.

CFG adds: t_offset (where the part starts in the film, in seconds), t_total (the film's length), loop (whether the film comes
back to its start) and previous (the molecule shown before, where a step begins with another). Every molecule stands on the
same floor (the kit's `stand`), turned as the canvas shows it.
"""

# --- the camera: one move through the whole film - turning slowly the one way (Once) or swinging and back (Loop); where one
# part ends the next begins, just there
T_OFF, T_TOTAL = float(CFG.get("t_offset", 0.0)), float(CFG.get("t_total", CFG["seconds"]))
# (the frames the camera is keyed on: the part's, and one more at each end, so that a join's motion blur has its neighbour
# and the camera is not seen to stop there)
CAMERA_FRAMES = range(0, N + 2)

def film_time(f):
    """A frame's moment in the whole film, in seconds (the film's, not the motion's own)."""
    return T_OFF + (f - 1) / FPS

def middle(atoms):
    """The middle of a molecule's height, where the camera looks."""
    return 0.5 * (min(a["p"].z for a in atoms) + max(a["p"].z for a in atoms))

def fit(atoms, look_z, margin=None):
    """The distance at which a molecule's widest extent fills `margin` of the frame, looked at from the middle of its height."""
    margin = margin or CFG.get("margin", 0.62)
    hw = CAM.sensor_width / 2 / CAM.lens; hh = hw * sc.render.resolution_y / sc.render.resolution_x
    w = max(abs(a["p"].x) + a["r"] for a in atoms); h = max(abs(a["p"].z - look_z) + a["r"] for a in atoms)
    return max(w / (hw * margin), h / (hh * margin)) * CFG.get("frame_room", 1.08)

def stage_camera(f, d, z):
    """The camera at frame f, at the distance `d`, looking at the height `z`: turned as the film's one move has it."""
    u = film_time(f) / max(T_TOTAL, 1e-6)
    if CFG.get("loop"):
        yaw = -14.0 + 16.0 * math.sin(2 * math.pi * u); pitch = 7.0 + 2.0 * math.sin(2 * math.pi * u + 0.8)
    else:
        yaw = -24.0 + 30.0 * in_out(u, 2.2); pitch = 6.0 + 4.0 * in_out(u, 2.2)
    place_camera(f, yaw, pitch, d, look=Vector((0, 0, z)), fstop=CFG.get("fstop", 5.0))

if STAGED:
    # (a motion of one molecule, its step of a film: the camera holds it - and where it comes after another that has gone, comes
    # over to it from where it held that one)
    here_ = (fit(ATOMS, middle(ATOMS)), middle(ATOMS))
    last_ = stood(CFG["previous"])[0] if CFG.get("previous") is not None else ATOMS
    from_ = (fit(last_, middle(last_)), middle(last_))
    for f_ in CAMERA_FRAMES:
        over = in_out(lin(f_, 1, 1 + 0.6 * N), 2.4)
        stage_camera(f_, *(x + (y - x) * over for x, y in zip(from_, here_)))
