"""Tests for the Film looks and motions plugin (plugins/blender-presets), run by the Blender plugin
through the interface `preset` (docs/blender-presets.md).

    python3 -m unittest tests/test_plugin_blender_presets.py

The manifest is checked everywhere. Where Blender is installed - BLENDER names it, or it is where macOS usually has it - a
look of each is rendered on a tagged scene, its files put in the job as Meno puts them; elsewhere those tests are skipped.
"""

import ast
import importlib.util
import json
import math
import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
RENDERER = ROOT / "plugins/blender"
FOLDER = ROOT / "plugins/blender-presets"
spec = importlib.util.spec_from_file_location("plugin_blender_for_presets", RENDERER / "worker.py")
worker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(worker)
MANIFEST = json.loads((FOLDER / "manifest.json").read_text(encoding="utf-8"))
PRESETS = MANIFEST["presets"]


def blender():
    named = os.environ.get("BLENDER")
    for p in [named, "/Applications/Blender.app/Contents/MacOS/Blender", os.path.expanduser("~/Applications/Blender.app/Contents/MacOS/Blender"), shutil.which("blender")]:
        if p and os.path.isfile(p) and os.access(p, os.X_OK):
            return p
    return None


def declared_files():
    """Every file the presets section names, as Meno copies them into a job."""
    items = [x["file"] for kind in ("looks", "studios", "motions") for x in PRESETS.get(kind, [])]
    return sorted(set(items + PRESETS.get("files", [])))


class Manifest(unittest.TestCase):
    def test_it_uses_the_renderer_s_interface_in_the_versions_the_renderer_has(self):
        renderer = json.loads((RENDERER / "manifest.json").read_text(encoding="utf-8"))
        [dep] = MANIFEST["depends"]
        self.assertEqual(dep["plugin"], renderer["id"])
        self.assertEqual(renderer["interfaces"], [{"id": "preset", "version": "1.1.0"}])
        self.assertEqual(dep["interfaces"], [{"id": "preset", "versions": ">=1.0.0 <2.0.0"}])
        self.assertEqual(dep["versions"], ">=0.7.0 <0.8.0")
        self.assertTrue(renderer["version"].startswith("0.7."))

    def test_every_file_it_names_is_in_its_folder(self):
        for f in declared_files():
            self.assertTrue((FOLDER / f).is_file(), f)

    def test_the_renderer_declares_no_look_or_motion_of_its_own(self):
        renderer = json.loads((RENDERER / "manifest.json").read_text(encoding="utf-8"))
        for role in renderer["roles"]:
            self.assertNotIn("looks", role)
            self.assertNotIn("motions", role)

    def test_says_its_licence_and_carries_its_text(self):
        self.assertEqual(MANIFEST["licence"], "GPL-3.0-or-later")
        self.assertIn("GNU GENERAL PUBLIC LICENSE", (FOLDER / "LICENSE").read_text(encoding="utf-8"))
        for f in declared_files():
            if (FOLDER / f).is_file():
                self.assertTrue((FOLDER / f).read_text(encoding="utf-8").startswith("# SPDX-License-Identifier: GPL-3.0-or-later"), f)

    def test_each_motion_says_what_it_begins_and_ends_with_as_its_file_does(self):
        # (what a film of several motions is put together by, and what the renderer holds each step to)
        for m in PRESETS["motions"]:
            said = {}
            for node in ast.parse((FOLDER / m["file"]).read_text(encoding="utf-8")).body:
                if isinstance(node, ast.Assign):
                    for target in node.targets:
                        names, value = ([e.id for e in target.elts], ast.literal_eval(node.value)) if isinstance(target, ast.Tuple) and {getattr(e, "id", "") for e in target.elts} == {"STARTS", "ENDS"} else ([getattr(target, "id", "")], None)
                        if value is not None:
                            said.update(zip(names, value))
                        elif names[0] in ("STARTS", "ENDS"):
                            said[names[0]] = ast.literal_eval(node.value)
            self.assertEqual((m["starts"], m["ends"]), (said["STARTS"], said["ENDS"]), m["id"])

    def test_a_look_s_own_choices_are_shown_with_it(self):
        looks = {x["id"] for x in PRESETS["looks"]}
        self.assertTrue(PRESETS["options"])
        for o in PRESETS["options"]:
            self.assertEqual(o["section"], "look", o["id"])
            self.assertEqual(o["when"]["id"], "look", o["id"])
            self.assertTrue(set(o["when"]["in"]) <= looks, o["id"])

    def test_each_studio_is_its_own_background_said_so(self):
        renderer = json.loads((RENDERER / "manifest.json").read_text(encoding="utf-8"))
        options = {o["id"]: o for o in renderer["roles"][0]["options"]}
        for st in PRESETS["studios"]:
            # (a picture's background and a film's, each the studio's own colour)
            picture, film = st["fixed"]
            self.assertEqual((picture["id"], film["id"]), ("background", "film-background"), st["id"])
            self.assertEqual(picture["value"], film["value"], st["id"])
            for fixed in (picture, film):
                self.assertIn(fixed["value"], [c["value"] for c in options[fixed["id"]]["choices"]], st["id"])
                self.assertTrue(fixed["why"], st["id"])

    def test_a_look_that_fades_into_one_studio_says_which_studio_it_suits(self):
        # (looks against the two studios, 2026-11-18: these five fade into one studio's backdrop, and stay as they are)
        suits = {"marble": "cyclorama", "porcelain": "cyclorama", "slime": "cyclorama", "bubble": "paper", "silver": "paper"}
        studios = {st["id"]: st["label"] for st in PRESETS["studios"]}
        for look in PRESETS["looks"]:
            # (Meno shows a look's description up to 200 characters)
            self.assertLessEqual(len(look["description"]), 200, look["id"])
            if look["id"] in suits:
                self.assertIn(f"It suits the {studios[suits[look['id']]]}", look["description"], look["id"])
            else:
                for label in studios.values():
                    self.assertNotIn(label, look["description"], look["id"])

    def test_each_motion_says_its_length_and_its_loop(self):
        for m in PRESETS["motions"]:
            text = (FOLDER / m["file"]).read_text(encoding="utf-8")
            self.assertRegex(text, r"(?m)^NOMINAL = ", m["id"])
            self.assertRegex(text, r'(?m)^(LOOPS = "(cycle|seamless)"|def LOOPS\(ctx\):)', m["id"])
            # (a change of molecules keys a piece, A becoming B; a motion of one molecule keys it)
            self.assertIn("def key_change(ctx, a, b):" if "change" in m.get("shortest", {}) else "def key(ctx):", text, m["id"])


def bound(path):
    """The names a file binds at its top level: each to ("import", the module) or ("own", None)."""
    import ast
    out = {}
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            out[node.name] = ("own", None)
        elif isinstance(node, ast.Import):
            for a in node.names:
                out[a.asname or a.name.split(".")[0]] = ("import", a.name if a.asname else a.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            for a in node.names:
                out[a.asname or a.name] = ("import", f"{node.module}.{a.name}")
        elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            for t in node.targets if isinstance(node, ast.Assign) else [node.target]:
                for n in ast.walk(t):
                    if isinstance(n, ast.Name):
                        out[n.id] = ("own", None)
    return out


def clashes(a, b):
    """The names two files both bind, other than to the same module."""
    return sorted(k for k in a.keys() & b.keys() if not (a[k][0] == b[k][0] == "import" and a[k][1] == b[k][1]))


def motion_kit():
    spec = importlib.util.spec_from_file_location("motion_kit_for_tests", FOLDER / "motion_kit.py")
    kit = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(kit)
    return kit


class KitNames(unittest.TestCase):
    """The kit's names are handed to a motion's module (motion_kit.run): a motion's own are never overwritten by them."""

    def test_no_motion_binds_a_name_of_the_kit_or_of_the_change_module(self):
        kit = bound(FOLDER / "motionkit.py")
        change = bound(FOLDER / "change.py")
        self.assertEqual(clashes(kit, change), [])
        for m in PRESETS["motions"]:
            own = bound(FOLDER / m["file"])
            self.assertEqual(clashes(own, kit), [], m["id"])
            if "change" in m.get("shortest", {}):
                self.assertEqual(clashes(own, change), [], m["id"])

    def _keyed(self, d, motion_names):
        import os as os_
        import types
        (pathlib.Path(d) / "motionkit.py").write_text("import os\nLOOP = CFG['mode'] == 'loop'\ndef studio():\n    return 'kit'\n", encoding="utf-8")
        calls = []
        motion = {"__file__": str(pathlib.Path(d) / "motion_x.py"), "os": os_, "keyed": lambda: calls.append(1), **motion_names}
        ctx = types.SimpleNamespace(request={"seconds": 6, "frames": 6, "fps": 1, "mode": "loop"})
        return motion, ctx, calls

    def test_the_kit_s_names_reach_the_motion_and_again_on_a_second_keying(self):
        kit = motion_kit()
        with tempfile.TemporaryDirectory() as d:
            motion, ctx, calls = self._keyed(d, {"LOOPS": "seamless"})
            kit.run(ctx, motion, 6.0)
            kit.run(ctx, motion, 6.0)
            self.assertEqual(calls, [1, 1])
            self.assertIs(motion["LOOP"], True)
            self.assertEqual(motion["studio"](), "kit")
            # (its own name, which the renderer reads before keying, as it was)
            self.assertEqual(motion["LOOPS"], "seamless")

    def test_a_motion_binding_a_name_of_the_kit_is_refused_and_left_as_it_was(self):
        kit = motion_kit()
        with tempfile.TemporaryDirectory() as d:
            motion, ctx, calls = self._keyed(d, {"LOOP": "its own", "studio": "its own too"})
            with self.assertRaises(RuntimeError) as said:
                kit.run(ctx, motion, 6.0)
            self.assertIn("LOOP, studio", str(said.exception))
            self.assertIn("motion_x.py", str(said.exception))
            self.assertEqual((motion["LOOP"], motion["studio"], calls), ("its own", "its own too", []))


class Withdrawn(unittest.TestCase):
    """The liquid change and the ice look, withdrawn for now (docs/RENDER.md, *Decided*): not offered."""

    def test_neither_is_offered(self):
        self.assertNotIn("ice", [x["id"] for x in PRESETS["looks"]])
        self.assertNotIn("change-liquid", [x["id"] for x in PRESETS["motions"]])
        self.assertFalse((FOLDER / "motion_change_liquid.py").exists())


# one ball, tagged as Meno tags an atom, in a molecule's node, before an orthographic camera lit by a sun: glTF 2.0
def tagged_ball():
    import base64
    import math
    import struct
    rings, around = 8, 16
    pos, idx = [], []
    for r in range(rings + 1):
        t = math.pi * r / rings
        for a in range(around + 1):
            p = 2 * math.pi * a / around
            pos += [math.sin(t) * math.cos(p), math.cos(t), -math.sin(t) * math.sin(p)]
    for r in range(rings):
        for a in range(around):
            i = r * (around + 1) + a
            idx += [i, i + around + 1, i + 1, i + 1, i + around + 1, i + around + 2]
    data = struct.pack(f"<{len(pos)}f", *pos) + struct.pack(f"<{len(idx)}H", *idx)
    data += b"\0" * (-len(data) % 4)
    n = len(pos) // 3
    return {
        "asset": {"version": "2.0"},
        "extensionsUsed": ["KHR_lights_punctual"],
        "scene": 0,
        "scenes": [{"nodes": [0, 2, 3], "extras": {"meno": {"ambientLight": 0.9}}}],
        "nodes": [
            {"name": "Molecule", "children": [1], "extras": {"meno": {"molecule": 0, "bonds": []}}},
            {"mesh": 0, "scale": [0.8, 0.8, 0.8], "extras": {"meno": {"atom": 0, "element": "C"}}},
            {"camera": 0, "translation": [0, 0, 5]},
            {"extensions": {"KHR_lights_punctual": {"light": 0}}, "rotation": [-0.3647052, 0.2798481, 0.1159169, 0.8804762]},
        ],
        "cameras": [{"type": "orthographic", "orthographic": {"xmag": 2, "ymag": 1.5, "znear": 0.01, "zfar": 10}}],
        "extensions": {"KHR_lights_punctual": {"lights": [{"type": "directional", "intensity": 1}]}},
        "materials": [{"pbrMetallicRoughness": {"baseColorFactor": [0.2, 0.2, 0.2, 1], "metallicFactor": 0, "roughnessFactor": 1}}],
        "meshes": [{"name": "ball", "primitives": [{"attributes": {"POSITION": 0}, "indices": 1, "material": 0}]}],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": n, "type": "VEC3", "min": [-1, -1, -1], "max": [1, 1, 1]},
            {"bufferView": 1, "componentType": 5123, "count": len(idx), "type": "SCALAR"},
        ],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": len(pos) * 4},
            {"buffer": 0, "byteOffset": len(pos) * 4, "byteLength": len(idx) * 2},
        ],
        "buffers": [{"byteLength": len(data), "uri": "data:application/octet-stream;base64," + base64.b64encode(data).decode()}],
    }


def run_job(d, entry, options, scene=None, script=None):
    """The renderer's job for one entry, its preset's files put where Meno puts them, run by Blender: its output. `script`: a
    Python text run in the renderer's place, in the job's folder."""
    (pathlib.Path(d) / "scene.gltf").write_text(json.dumps(scene or tagged_ball()), encoding="utf-8")
    said = worker.answer(json.dumps({"id": 1, "op": "prepare", "step": "render", "entries": [entry], "options": options}))
    job = json.loads(said)["result"]["jobs"][0] if isinstance(said, str) else said["result"]["jobs"][0]
    for f in job["files"]:
        (pathlib.Path(d) / f["name"]).write_text(f["text"], encoding="utf-8")
    # (those it names that are there: Manifest says where one is not)
    for f in [f for f in declared_files() if (FOLDER / f).is_file()]:
        to = pathlib.Path(d, "presets", MANIFEST["id"], f)
        to.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(FOLDER / f, to)
    args = job["args"]
    if script is not None:
        (pathlib.Path(d) / "script.py").write_text(script, encoding="utf-8")
        args = ["script.py" if a == "render.py" else a for a in args]
    return subprocess.run([blender(), *args], cwd=d, capture_output=True, text=True, timeout=900)


SCENE = {"scene": "scene.gltf", "film": False, "width": 96, "height": 72, "frames": 1, "fps": 1}


@unittest.skipUnless(blender(), "Blender is not installed here")
class LooksRender(unittest.TestCase):
    def test_every_look_renders_meno_s_ball(self):
        for look in PRESETS["looks"]:
            with self.subTest(look=look["id"]), tempfile.TemporaryDirectory() as d:
                entry = {**SCENE, "presets": [{"interface": "preset", "from": MANIFEST["id"], "look": {"id": look["id"], "file": look["file"]}, "values": {}}]}
                run = run_job(d, entry, {"samples": 2, "background": "white", "device": "cpu", "denoise": False})
                self.assertEqual(run.returncode, 0, run.stdout[-2500:] + run.stderr[-2500:])
                self.assertTrue((pathlib.Path(d) / "picture.png").is_file())


# run in the renderer's place: the same code keys the film, and the hologram's brightness is written down at each frame instead of rendered
HOLOGRAM = '''
import json
code = open("render.py", encoding="utf-8").read().rstrip()
assert code.endswith("\\nmain()")
space = {"__name__": "render", "__file__": "render.py"}
exec(compile(code[:-len("main()")], "render.py", "exec"), space)
seen = []

def keyed_frames(scene, folder, sub, count, progress):
    for f in range(1, count + 1):
        scene.frame_set(f)
        seen.append(scene.objects["scan values"].matrix_world.translation.x)
    return [sub]

space["keyed_frames"], space["assemble"] = keyed_frames, lambda *a: json.dump(seen, open("seen.json", "w"))
space["main"]()
'''


@unittest.skipUnless(blender(), "Blender is not installed here")
class ScanComesUp(unittest.TestCase):
    def test_the_hologram_comes_up_evenly_and_never_goes_back(self):
        scan = next(m for m in PRESETS["motions"] if m["id"] == "scan")
        presets = [{"interface": "preset", "from": MANIFEST["id"], "motion": {"id": "scan", "file": scan["file"]}, "values": {}}]
        with tempfile.TemporaryDirectory() as d:
            entry = {**SCENE, "film": True, "frames": 210, "fps": 30, "mode": "once", "presets": presets}
            run = run_job(d, entry, {"samples": 1, "background": "black", "device": "cpu", "denoise": False}, script=HOLOGRAM)
            self.assertEqual(run.returncode, 0, run.stdout[-2500:] + run.stderr[-2500:])
            seen = json.loads((pathlib.Path(d) / "seen.json").read_text())
        steps = [b - a for a, b in zip(seen, seen[1:])]
        self.assertAlmostEqual(seen[0], 0, places=6)
        self.assertAlmostEqual(seen[-1], 1, places=6)
        self.assertGreaterEqual(min(steps), 0)
        self.assertLess(max(steps), 0.06)            # (from dark to full in no fewer than some 25 frames of the 210)


def in_steps(steps, frames, studio=None, **more):
    """A film in steps, as Meno hands it: each step written "motion:molecule", or "motion:molecule>next" for a change."""
    made = []
    for step in steps.split():
        name, _, shown = step.partition(":")
        shown, _, becomes = shown.partition(">")
        motion = next(m for m in PRESETS["motions"] if m["id"] == name)
        made.append({"from": MANIFEST["id"], "motion": {"id": name, "file": motion["file"]}, "molecule": int(shown), **({"next": int(becomes)} if becomes else {}), "frames": frames})
    chosen = {} if studio is None else {"studio": {"id": studio["id"], "file": studio["file"]}}
    return {**SCENE, "film": True, "fps": 30, "frames": frames * len(made), "presets": [{"interface": "preset", "from": MANIFEST["id"], **chosen}], "steps": made, **more}


@unittest.skipUnless(blender(), "Blender is not installed here")
class FilmInSteps(unittest.TestCase):
    """Several motions in one film (docs/blender-presets.md, *A film in steps*): each begins as the one before it ends."""

    def seen(self, entry):
        with tempfile.TemporaryDirectory() as d:
            run = run_job(d, entry, {"samples": 1, "background": "black", "device": "cpu", "denoise": False}, scene=two_bonded(), script=SEEN)
            self.assertEqual(run.returncode, 0, run.stdout[-2500:] + run.stderr[-2500:])
            return json.loads((pathlib.Path(d) / "seen.json").read_text())

    def test_a_step_that_begins_with_the_molecule_begins_as_the_last_one_ended(self):
        films = [("reveal:0 change-ring:0>1 pulse:1 change-shatter:1>0 scan:0 dissolve:0", "once"), ("assemble:0 pulse:0 change-scan:0>1 scan:1 dissolve:1", "loop")]
        for (steps, mode), studio in zip(films, reversed(PRESETS["studios"])):
            seen = self.seen(in_steps(steps, 90, studio, mode=mode))
            for k, (last, first) in enumerate(zip(seen, seen[1:])):
                with self.subTest(join=steps.split()[k:k + 2]):
                    (_, end, camera), (start, _, camera_next) = last, first
                    for a, b in zip(end["molecule"], start["molecule"], strict=True):
                        self.assertEqual(a[1:], b[1:])
                        for x, y in zip(a[0], b[0]):
                            self.assertAlmostEqual(x, y, delta=4e-4)        # (a hundredth of an angstrom)
                    self.assertEqual(end["others"], start["others"])
                    for name, light in end["lights"].items():
                        for x, y in zip(light, start["lights"][name], strict=True):
                            self.assertAlmostEqual(x, y, delta=0.01 * max(1, abs(x)))
                    # (the camera goes on as it went: the join's step no longer than the frame beside it)
                    went, goes = math.dist(camera[2], camera[3]) * 4, math.dist(camera[2], camera_next[1])
                    self.assertGreater(went, 0)
                    self.assertLess(goes, 1.5 * went + 1e-5)

    def test_between_a_step_that_ends_with_none_and_one_that_begins_with_none_nothing_is_seen(self):
        # (the frames at the join rendered, on a transparent background: not one pixel of either molecule)
        script = SEEN[:SEEN.index("pieces = []")] + """
def keyed_frames(scene, folder, sub, count, progress):
    for f in (1, count // 2, count):
        scene.frame_set(f); scene.render.filepath = f"{folder}/{sub}-{f}.png"; bpy.ops.render.render(write_still=True)
    return [sub]

space["keyed_frames"], space["assemble"] = keyed_frames, lambda *a: None
space["main"]()
"""
        with tempfile.TemporaryDirectory() as d:
            entry = in_steps("dissolve:0 assemble:1", 90, width=160, height=90)
            run = run_job(d, entry, {"samples": 4, "film-background": "transparent", "device": "cpu", "denoise": False}, scene=two_bonded(), script=script)
            self.assertEqual(run.returncode, 0, run.stdout[-2500:] + run.stderr[-2500:])
            share = {p.stem: opaque_share(p, above=0.004) for p in pathlib.Path(d).glob("step-*.png")}
            self.assertEqual((share["step-01-90"], share["step-02-1"]), (0, 0), share)
            self.assertGreater(min(share["step-01-1"], share["step-01-45"], share["step-02-90"]), 0.001, share)


def opaque_share(png, above=0.99):
    """The share of a picture's pixels that are opaque - their alpha `above` this -, as Blender reads it."""
    code = "import bpy,sys; p=list(bpy.data.images.load(sys.argv[-1]).pixels); a=p[3::4]; print('SHARE', sum(1 for x in a if x > float(sys.argv[-2])) / len(a))"
    run = subprocess.run([blender(), "-b", "--factory-startup", "--python-expr", code, "--", str(above), str(png)], capture_output=True, text=True, timeout=300)
    return float(next(l.split()[1] for l in run.stdout.splitlines() if l.startswith("SHARE")))


@unittest.skipUnless(blender(), "Blender is not installed here")
class StudiosRender(unittest.TestCase):
    def test_every_studio_renders_round_meno_s_ball_on_each_background(self):
        for studio in PRESETS["studios"]:
            for bg in ("transparent", "white", "black", "grey"):
                with self.subTest(studio=studio["id"], background=bg), tempfile.TemporaryDirectory() as d:
                    entry = {**SCENE, "presets": [{"interface": "preset", "from": MANIFEST["id"], "studio": {"id": studio["id"], "file": studio["file"]}, "values": {}}]}
                    run = run_job(d, entry, {"samples": 2, "background": bg, "device": "cpu", "denoise": False})
                    self.assertEqual(run.returncode, 0, run.stdout[-2500:] + run.stderr[-2500:])
                    self.assertTrue((pathlib.Path(d) / "picture.png").is_file())
                    # (the studio is the backdrop chosen: the picture is its backdrop all over, on a transparent background too)
                    self.assertGreater(opaque_share(pathlib.Path(d) / "picture.png"), 0.99)
                    # (and Blender's log says nothing is to go: no deprecated part of its API is used)
                    self.assertNotIn("DeprecationWarning", run.stdout + run.stderr)


# run in the renderer's place: the same code keys the film, and the ball's size is written down at each frame instead of rendered
BALLS = '''
import json
code = open("render.py", encoding="utf-8").read().rstrip()
assert code.endswith("\\nmain()")
space = {"__name__": "render", "__file__": "render.py"}
exec(compile(code[:-len("main()")], "render.py", "exec"), space)
seen = []

def keyed_frames(scene, folder, sub, count, progress):
    for f in range(1, count + 1):
        scene.frame_set(f)
        seen.append(next(o for o in scene.objects if o.get("stick") == 0.0).scale.x)
    return [sub]

space["keyed_frames"], space["assemble"] = keyed_frames, lambda *a: json.dump(seen, open("seen.json", "w"))
space["main"]()
'''


@unittest.skipUnless(blender(), "Blender is not installed here")
class PulseLoops(unittest.TestCase):
    def test_a_ball_swells_and_settles_with_no_jump_at_the_loop_s_seam_or_between_pulses(self):
        pulse = next(m for m in PRESETS["motions"] if m["id"] == "pulse")
        presets = [{"interface": "preset", "from": MANIFEST["id"], "motion": {"id": "pulse", "file": pulse["file"]}, "values": {}}]
        with tempfile.TemporaryDirectory() as d:
            entry = {**SCENE, "film": True, "frames": 240, "fps": 30, "mode": "loop", "presets": presets}
            run = run_job(d, entry, {"samples": 1, "background": "black", "device": "cpu", "denoise": False}, script=BALLS)
            self.assertEqual(run.returncode, 0, run.stdout[-2500:] + run.stderr[-2500:])
            seen = json.loads((pathlib.Path(d) / "seen.json").read_text())
        rest = min(seen)
        steps = [abs(b - a) / rest for a, b in zip(seen, seen[1:] + seen[:1])]
        self.assertGreater(max(seen) / rest, 1.08)   # (it swells by a tenth as a pulse passes)
        self.assertLess(max(steps), 0.04)            # (over some frames, never within one)


def two_balls():
    """Two molecules of one ball each, tagged as Meno tags them: a change's first and next."""
    g = tagged_ball()
    g["nodes"].append({"name": "Molecule 2", "translation": [3, 0, 0], "children": [5], "extras": {"meno": {"molecule": 1, "bonds": []}}})
    g["nodes"].append({"mesh": 0, "scale": [0.5, 0.5, 0.5], "extras": {"meno": {"atom": 0, "element": "N"}}})
    g["scenes"][0]["nodes"].append(4)
    return g


@unittest.skipUnless(blender(), "Blender is not installed here")
class MotionsRender(unittest.TestCase):
    def test_every_motion_makes_a_short_film_once_and_as_a_loop(self):
        for m in PRESETS["motions"]:
            change = "change" in m.get("shortest", {})
            for mode in ("once", "loop"):
                with self.subTest(motion=m["id"], mode=mode), tempfile.TemporaryDirectory() as d:
                    entry = {**SCENE, "film": True, "width": 64, "height": 48, "frames": 6, "fps": 6, "mode": mode,
                             "presets": [{"interface": "preset", "from": MANIFEST["id"], "motion": {"id": m["id"], "file": m["file"]}, "values": {}}]}
                    run = run_job(d, entry, {"samples": 1, "background": "black", "device": "cpu", "denoise": False}, scene=two_balls() if change else None)
                    self.assertEqual(run.returncode, 0, run.stdout[-2500:] + run.stderr[-2500:])
                    self.assertTrue((pathlib.Path(d) / "film.mp4").is_file())
                    self.assertNotIn("DeprecationWarning", run.stdout + run.stderr)


def two_bonded(ring=False, alone=False):
    """Two molecules as Meno draws them, a change's first and next, apart from each other and unlike in everything a stick has:
    C-O, one thin stick in two halves, each in its atom's colour; and N=N-H, the double bond two sticks well apart, black. With
    `ring`, the next is an O over a ring of three C, bound to the ring's middle alone: one stick in two halves; `alone`: with no first."""
    import base64
    import math
    import struct
    g = tagged_ball()
    around, pos, idx = 8, [], []
    for a in range(around):
        p = 2 * math.pi * a / around
        pos += [math.cos(p), -0.5, math.sin(p), math.cos(p), 0.5, math.sin(p)]
        i, j = 2 * a, 2 * ((a + 1) % around)
        idx += [i, i + 1, j, j, i + 1, j + 1]
    data = struct.pack(f"<{len(pos)}f", *pos) + struct.pack(f"<{len(idx)}H", *idx)
    g["buffers"].append({"byteLength": len(data), "uri": "data:application/octet-stream;base64," + base64.b64encode(data).decode()})
    g["bufferViews"] += [{"buffer": 1, "byteOffset": 0, "byteLength": len(pos) * 4}, {"buffer": 1, "byteOffset": len(pos) * 4, "byteLength": len(idx) * 2}]
    g["accessors"] += [{"bufferView": 2, "componentType": 5126, "count": len(pos) // 3, "type": "VEC3", "min": [-1, -0.5, -1], "max": [1, 0.5, 1]},
                       {"bufferView": 3, "componentType": 5123, "count": len(idx), "type": "SCALAR"}]
    colours = {"C": [0.2, 0.2, 0.2, 1], "O": [1, 0.05, 0.05, 1], "N": [0.05, 0.1, 1, 1], "H": [0.9, 0.9, 0.9, 1], "black": [0, 0, 0, 1]}
    g["materials"] = [{"pbrMetallicRoughness": {"baseColorFactor": c, "metallicFactor": 0, "roughnessFactor": 1}} for c in colours.values()]
    ball = {c: k for k, c in enumerate(colours)}
    stick = {c: k + len(colours) for c, k in ball.items()}
    g["meshes"] = [{"name": f"ball {c}", "primitives": [{"attributes": {"POSITION": 0}, "indices": 1, "material": k}]} for c, k in ball.items()]
    g["meshes"] += [{"name": f"stick {c}", "primitives": [{"attributes": {"POSITION": 2}, "indices": 3, "material": k}]} for c, k in ball.items()]
    g["nodes"], roots = g["nodes"][2:], [0, 1]          # (its camera and its light)

    def molecule(at, atoms, bonds, sticks):
        kids = []
        for i, (el, r, p) in enumerate(atoms):
            kids.append({"mesh": ball[el], "scale": [r] * 3, "translation": p, "extras": {"meno": {"atom": i, "element": el}}})
        for b, colour, r, x0, x1, y in sticks:
            # (laid along x: glTF's cylinder stands on y)
            kids.append({"mesh": stick[colour], "scale": [r, x1 - x0, r], "translation": [(x0 + x1) / 2, y, 0], "rotation": [0, 0, -math.sqrt(0.5), math.sqrt(0.5)], "extras": {"meno": {"bond": b}}})
        k = len(g["nodes"])
        g["nodes"] += kids + [{"name": "Molecule", "translation": at, "children": list(range(k, k + len(kids))), "extras": {"meno": {"molecule": len(roots) - 2, "bonds": bonds}}}]
        roots.append(len(g["nodes"]) - 1)

    if not alone:
        molecule([0, 0, 0], [("C", 0.4, [0, 0, 0]), ("O", 0.35, [1.4, 0, 0])], [{"a": 0, "b": 1, "order": 1}],
                 [(0, "C", 0.08, 0, 0.7, 0), (0, "O", 0.08, 0.7, 1.4, 0)])
    if ring:
        around = [("C", 0.4, [1.6, 0.8 * math.cos(a), 0.8 * math.sin(a)]) for a in (0, 2 * math.pi / 3, 4 * math.pi / 3)]
        molecule([5, 1, 2], [("O", 0.35, [0, 0, 0]), *around], [{"a": 0, "b": 1, "order": 1, "centre": [1, 2, 3]}],
                 [(0, "O", 0.08, 0, 0.8, 0), (0, "C", 0.08, 0.8, 1.6, 0)])
    else:
        molecule([5, 1, 2], [("N", 0.4, [0, 0, 0]), ("N", 0.4, [1.2, 0, 0]), ("H", 0.25, [2.2, 0, 0])], [{"a": 0, "b": 1, "order": 2}, {"a": 1, "b": 2, "order": 1}],
                 [(0, "black", 0.05, 0, 1.2, 0.17), (0, "black", 0.05, 0, 1.2, -0.17), (1, "black", 0.12, 1.2, 2.2, 0)])
    g["scenes"][0]["nodes"] = roots
    return g


# run in the renderer's place: the same code keys the film, and at each piece's first and last frame what is seen is written down
# - every ball and stick (place, thickness, colour, whether it has a material), the backdrop, the camera - instead of rendered
SEEN = '''
import json, bpy
code = open("render.py", encoding="utf-8").read().rstrip()
assert code.endswith("\\nmain()")
space = {"__name__": "render", "__file__": "render.py"}
exec(compile(code[:-len("main()")], "render.py", "exec"), space)
pieces = []

def seen(scene):
    scene.view_layers[0].update()
    balls, others = [], []
    for o in scene.objects:
        if o.hide_render or o.type != "MESH" or not o.data.vertices: continue
        w = [o.matrix_world @ v.co for v in o.data.vertices]
        low, high = [min(p[k] for p in w) for k in range(3)], [max(p[k] for p in w) for k in range(3)]
        if max(b - a for a, b in zip(low, high)) < 1e-3: continue      # (drawn to nothing)
        box = [round(x, 4) for x in low + high]
        if "stick" not in o: others.append([o.name.split(".")[0], box]); continue
        landed = "mx" in o and o["mx"] > 0.5                          # (a ball that takes the next atom's colour as it lands)
        balls.append([box, [round(c, 3) for c in o["col2" if landed else "col"]][:3], bool(o.material_slots and o.material_slots[0].material)])
    return {"molecule": sorted(balls), "others": sorted(others), "steps": [o["d"] for o in scene.objects if "d" in o],
            "lights": {o.name: [*o.matrix_world.translation, *o.matrix_world.to_quaternion(), o.data.energy] for o in scene.objects if o.type == "LIGHT" and not o.hide_render}}

def keyed_frames(scene, folder, sub, count, progress):
    ends = []
    for f in (1, count):
        scene.frame_set(f); ends.append(seen(scene))
    ends.append([list(scene.camera.matrix_world.translation) for f in (0.75, 1, count, count + 0.25) if scene.frame_set(int(f), subframe=f - int(f)) is None])
    pieces.append(ends)
    return [sub]

space["keyed_frames"], space["assemble"] = keyed_frames, lambda *a: json.dump(pieces, open("seen.json", "w"))
space["main"]()
'''


@unittest.skipUnless(blender(), "Blender is not installed here")
class ChangesJoin(unittest.TestCase):
    def test_the_molecule_a_change_makes_is_the_one_the_next_piece_starts_from(self):
        for m in [m for m in PRESETS["motions"] if "change" in m.get("shortest", {})]:
            for studio, ring in [(None, False), *((s, False) for s in PRESETS["studios"]), (None, True)]:
                with self.subTest(motion=m["id"], studio=studio and studio["id"], ring=ring), tempfile.TemporaryDirectory() as d:
                    presets = {"interface": "preset", "from": MANIFEST["id"], "motion": {"id": m["id"], "file": m["file"]}, "values": {}}
                    if studio:
                        presets["studio"] = {"id": studio["id"], "file": studio["file"]}
                    entry = {**SCENE, "film": True, "frames": 240, "fps": 30, "mode": "loop", "presets": [presets]}
                    run = run_job(d, entry, {"samples": 1, "background": "black", "device": "cpu", "denoise": False}, scene=two_bonded(ring), script=SEEN)
                    self.assertEqual(run.returncode, 0, run.stdout[-2500:] + run.stderr[-2500:])
                    pieces = json.loads((pathlib.Path(d) / "seen.json").read_text())
                    self.assertEqual(len(pieces), 2)
                    for k, balls_and_sticks in ((0, 6), (1, 4)):
                        (_, end, camera), (start, _, camera_next) = pieces[k], pieces[1 - k]
                        self.assertEqual(len(end["molecule"]), balls_and_sticks)
                        self.assertTrue(all(material for _, _, material in end["molecule"]))
                        for a, b in zip(end["molecule"], start["molecule"], strict=True):
                            self.assertEqual(a[1:], b[1:])
                            for x, y in zip(a[0], b[0]):
                                self.assertAlmostEqual(x, y, delta=4e-4)        # (a hundredth of an angstrom)
                        self.assertEqual(end["others"], start["others"])
                        # (and the camera moves on through the join: within the last frame's motion blur, and the next one's)
                        self.assertNotEqual(camera[2], camera[3])
                        self.assertNotEqual(camera_next[0], camera_next[1])

    def test_a_stick_to_a_ring_s_middle_takes_part_in_a_motion_of_one_molecule(self):
        for m in [m for m in PRESETS["motions"] if "change" not in m.get("shortest", {})]:
            with self.subTest(motion=m["id"]), tempfile.TemporaryDirectory() as d:
                presets = [{"interface": "preset", "from": MANIFEST["id"], "motion": {"id": m["id"], "file": m["file"]}, "values": {}}]
                entry = {**SCENE, "film": True, "frames": 240, "fps": 30, "mode": "once", "presets": presets}
                run = run_job(d, entry, {"samples": 1, "background": "black", "device": "cpu", "denoise": False}, scene=two_bonded(ring=True, alone=True), script=SEEN)
                self.assertEqual(run.returncode, 0, run.stdout[-2500:] + run.stderr[-2500:])
                [[start, end, _]] = json.loads((pathlib.Path(d) / "seen.json").read_text())
                self.assertEqual([o for seen in (start, end) for o in seen["others"] if o[0].startswith("stick")], [])
                self.assertLess(max(end["steps"], default=0), 1e8)          # (a pulse reaches every atom)
