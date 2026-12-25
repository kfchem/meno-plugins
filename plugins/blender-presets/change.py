# SPDX-License-Identifier: GPL-3.0-or-later
#
# The part Film looks and motions' changes of molecules share: the molecule a piece ends as, who goes where, and the
# camera that runs on through every piece of the film.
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
"""A change of molecules (docs/blender-presets.md, *A motion*): a film in pieces, one for each molecule that becomes
the next - A, the piece's molecule, staged by the kit (motionkit.py), into B, the next. Executed after the kit, in its
namespace, by motion_kit.py `change`, before the change's own `keyed()`.

CFG adds: next (B's index among Meno's molecules: the kit gives it as NEXT_ATOMS and NEXT_BONDS), t_offset (where the piece
starts in the film, in seconds), t_total (the film's length) and loop (whether the film comes back to its first molecule).
Every molecule stands on the same floor (the kit's `stand`), turned as the canvas shows it. Who goes where in a change
(`hungarian`) is the change's choreography: which grain flies to which place, never a mapping of the molecules.
"""

# --- B, built as studio.py builds A: the scene's up the studio's up, its heavy atoms' middle on the vertical, on the floor
# (B: Meno's next molecule, as the kit gives it - its atoms' elements, places, radii and colours, stood on the floor)
BA, BB = NEXT_ATOMS, NEXT_BONDS

def middle(atoms):
    """The middle of a molecule's height, where the camera looks."""
    return 0.5 * (min(a["p"].z for a in atoms) + max(a["p"].z for a in atoms))

# --- who goes where
def hungarian(cost):
    """Least-cost assignment, rows to columns, of a square matrix: for each row its column (Kuhn-Munkres, O(n^3))."""
    n = len(cost); INF = float("inf")
    u, v, p, way = [0.0] * (n + 1), [0.0] * (n + 1), [0] * (n + 1), [0] * (n + 1)
    for i in range(1, n + 1):
        p[0] = i; j0 = 0; minv = [INF] * (n + 1); used = [False] * (n + 1)
        while True:
            used[j0] = True; i0 = p[j0]; delta = INF; j1 = 0
            for j in range(1, n + 1):
                if not used[j]:
                    cur = cost[i0 - 1][j - 1] - u[i0] - v[j]
                    if cur < minv[j]: minv[j] = cur; way[j] = j0
                    if minv[j] < delta: delta = minv[j]; j1 = j
            for j in range(n + 1):
                if used[j]: u[p[j]] += delta; v[j] -= delta
                else: minv[j] -= delta
            j0 = j1
            if p[j0] == 0: break
        while True:
            j1 = way[j0]; p[j0] = p[j1]; j0 = j1
            if j0 == 0: break
    row = [0] * n
    for j in range(1, n + 1):
        if p[j]: row[p[j] - 1] = j - 1
    return row

# --- B, as Meno draws it - the same balls and sticks, as thick and as far apart, in the same colours - so that B, made, is
# the very molecule the next piece starts from
def b_ball(name, j):
    """B's atom `j`: its ball, at its place, for the change to grow and to give its material."""
    ob = bpy.data.objects.new(name, BA[j]["mesh"]); COL.objects.link(ob)
    ob.location = BA[j]["p"]; ob.scale = (BA[j]["r"],) * 3
    ob["col"] = BA[j]["col"]; ob["colB"] = BA[j]["col"]; ob["stick"] = 0.0; ob["r"] = BA[j]["r"]
    return ob

def b_sticks(material):
    """B's sticks in `material`, placed whole for the change to draw as it will: each (object, bond, how far beside its bond)."""
    out = []
    for bi, b in enumerate(BB):
        for k_, s_ in enumerate(b["sticks"]):
            ob = bpy.data.objects.new(f"Bbond{bi:03d}-{k_}", s_["mesh"]); COL.objects.link(ob); ob.rotation_mode = "QUATERNION"
            ob["col"] = s_["col"]; ob["colB"] = s_["col"]; ob["stick"] = 1.0
            ob["rad"] = s_["rad"]; ob["t0"] = s_["t0"]; ob["t1"] = s_["t1"]; ob["half"] = s_["half"]
            place_bond(ob, bi, s_["off"], *ends_of(b, lambda i: BA[i]["p"]))
            out.append((ob, b, s_["off"]))
    assign(material, [x[0] for x in out])
    return out

def draw_stick(ob, b, off, g, f):
    """One of B's sticks as its bond is drawn out from the bond's middle to `g` of its length - the part of the stick that lies
    within it, thin as well as short until it is drawn - keyed on frame f."""
    pa, pb = ends_of(b, lambda i: BA[i]["p"]); d = pb - pa
    u0, u1 = (ob["t0"], ob["t1"]) if g >= 1 else (max(ob["t0"], 0.5 - 0.5 * g), min(ob["t1"], 0.5 + 0.5 * g))
    if u1 - u0 < 1e-5:
        # (not reached yet: nothing of it, at the bond's middle)
        u0 = u1 = 0.5
        g = 0.0
    q = Vector((0, 0, 1)).rotation_difference(d.normalized())
    th = max(ob["rad"] * smooth(lin(g, 0.0, 0.15)), 1e-6)
    ob.location = pa + d * ((u0 + u1) / 2) + off; ob.rotation_quaternion = q
    ob.scale = (th, th, max(d.length * (u1 - u0) / 2 / ob["half"], 1e-5))
    for path in ("location", "rotation_quaternion", "scale"): ob.keyframe_insert(path, frame=f)

# --- the camera: one move through the whole film - turning slowly the one way (Once) or swinging and back (Loop) - each
# piece framing A, then B as it is made; where one piece ends the next begins, just there
T_OFF, T_TOTAL = float(CFG.get("t_offset", 0.0)), float(CFG.get("t_total", CFG["seconds"]))
# (the frames the camera is keyed on: the piece's, and one more at each end, so that a join's motion blur has its neighbour
# and the camera is not seen to stop there)
CAMERA_FRAMES = range(0, N + 2)
# (frames to a second of the change's own time - its moments are timed in it, `tsec`, and played over the piece's length)
FPSM = FPS / SCALE

def film_time(f):
    """A frame's moment in the whole film, in seconds (the film's, not the change's own)."""
    return T_OFF + (f - 1) / FPS

def fit(atoms, look_z, margin=None):
    """The distance at which a molecule's widest extent fills `margin` of the frame, looked at from the middle of its height."""
    margin = margin or CFG.get("margin", 0.62)
    hw = CAM.sensor_width / 2 / CAM.lens; hh = hw * sc.render.resolution_y / sc.render.resolution_x
    w = max(abs(a["p"].x) + a["r"] for a in atoms); h = max(abs(a["p"].z - look_z) + a["r"] for a in atoms)
    return max(w / (hw * margin), h / (hh * margin))

Z_A, Z_B = middle(ATOMS), middle(BA)
D_A, D_B = fit(ATOMS, Z_A), fit(BA, Z_B)

def change_camera(f, refit, far=None, far_z=None, out=0.0):
    """The camera at frame f: framing A until the change refits it to B (`refit`, 0 to 1); `out` of the way, where asked, to
    framing what the change spreads out - at least `far` away, looking at the height `far_z`."""
    u = film_time(f) / max(T_TOTAL, 1e-6)
    if CFG.get("loop"):
        yaw = -14.0 + 16.0 * math.sin(2 * math.pi * u); pitch = 7.0 + 2.0 * math.sin(2 * math.pi * u + 0.8)
    else:
        yaw = -24.0 + 30.0 * in_out(u, 2.2); pitch = 6.0 + 4.0 * in_out(u, 2.2)
    d = (D_A + (D_B - D_A) * refit) * CFG.get("frame_room", 1.08)
    if far is not None: d = d + (max(d, far) - d) * out
    z = Z_A + (Z_B - Z_A) * refit
    if far_z is not None: z = z + (far_z - z) * out
    look = Vector((0, 0, z))
    camera_at(f, yaw, pitch, d, look=look, fstop=CFG.get("fstop", 5.0))
