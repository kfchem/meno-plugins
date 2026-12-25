# SPDX-License-Identifier: GPL-3.0-or-later
#
# The Blender plugin's worker. Copyright (C) 2026 Meno contributors.
# Under the GNU General Public License, version 3 or later: see this
# folder's LICENSE.
"""The Blender plugin's worker: pictures and films of molecules in 3D, rendered by Blender.

A plugin's worker (docs/PLUGINS.md, docs/RENDER.md), run in an environment
of its own - Python alone, no package. Blender itself, under its own
licence, is Meno's own copy of its official build, fetched beside the
environment as the plugin is set up (the manifest's `downloads`); a job
runs it from there.
One JSON object per line each way, as every plugin's:

    {"id": 4, "op": "prepare", "step": "render", "entries": [{"scene": "scene.gltf", "film": false, "width": 2400, "height": 1600, "frames": 1, "fps": 1}], "options": {...}, "cores": 8}
    {"id": 4, "ok": true, "result": {"jobs": [{"entries": [0], "program": "blender", "args": [...], "files": [...], "reads": []}]}}
    {"id": 5, "op": "collect", "step": "render", "entries": [...], "options": {...}, "files": {}, "log": "...", "ended": "done"}
    {"id": 5, "ok": true, "result": {"made": [{"entry": 0, "file": "picture.png", "media": "image/png"}]}}

It fills the role Render, and runs nothing itself: `prepare` writes each
job's settings and its scripts, render.py and the interface's side of it
(presets.py), which Blender runs in its own Python - beside the scene Meno
writes into the job's folder (each entry's `scene`), and the files of a
preset plugin's look, studio or motion chosen (the entry's `presets`), which
Meno puts there (docs/blender-presets.md) - and says the command
Meno runs, apart from Meno, in the job's folder; `collect` says what the job made - a picture, a PNG, or a film,
an MP4 (a film on a transparent background, two: docs/blender.md) - or, where it failed, why. One job for each entry.

Blender is run as its manual says (docs.blender.org, Blender 5.2,
"Command Line Arguments"): in the background (-b), with its factory
settings and none of the chemist's own (--factory-startup), no sound
(-noaudio), never reaching the network (--offline-mode), as many threads
as Meno gives the job (-t), exiting with an error where the script fails
(--python-exit-code), running render.py (-P), its settings after "--".

It keeps nothing between requests, and reaches no network.
"""

import json
import math
import os
import re
import sys

VERSION = "0.7.7"
PROGRAM = "blender"
SCRIPT = "render.py"
PRESETS_SCRIPT = "presets.py"
SETTINGS = "render.json"
PICTURE = "picture.png"
# the line render.py logs where the graphics processor was asked for and none was found
FELL_BACK = "Rendering on the processor (no graphics processor Blender can use)"
FASTER = "Rendering on the processor (the faster one here)"
FILM = "film.mp4"
# a film on a transparent background: beside its film for the page, the same frames with their transparency (QuickTime, ProRes 4444,
# its alpha kept)
SLIDES = "film.mov"
# the largest frame a film for the page is made in - its picture and its alpha, the two halves of each frame: what video
# decoders in computers take, H.264 at level 5.1 (ITU-T H.264, Table A-1: at most 36864 macroblocks a frame, 4096 x 2304)
FRAME_MOST = (4096, 2304)

ENGINES = {"cycles", "eevee"}
DEVICES = {"auto", "gpu", "cpu"}
BACKGROUNDS = {"transparent", "white", "black", "grey"}
COLOURS = {"neutral", "agx", "standard"}
QUALITIES = {"high", "medium", "lossless"}
SHADINGS = {"lit", "toon"}
OUTLINES = {"none", "thin", "outer", "mixed"}
OUTLINE_COLOURS = {"black", "white", "grey"}
# a preset's choices (docs/blender-presets.md): the interface it is handed under, the kinds it may be chosen of, a plugin's
# id and a file's path inside its folder - Meno puts the files there; this says only what render.py is to run of them
INTERFACE = "preset"
KINDS = ("look", "studio", "motion")
PLUGIN_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
PRESET_FILE = re.compile(r"^(?!.*\.\.)[A-Za-z0-9_][A-Za-z0-9_/.-]{0,127}\.py$")
MODES = {"once", "loop"}
STEPS_MOST = 100
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}\.gltf$")


class Refused(Exception):
    """What was asked cannot be done: said, not thrown."""


def whole(v, what, least, most):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v != int(v):
        raise Refused(f"{what} is not a whole number")
    if not least <= v <= most:
        raise Refused(f"{what} must be from {least} to {most}")
    return int(v)


def number(v, what, least, most):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise Refused(f"{what} is not a number")
    if not least <= v <= most:
        raise Refused(f"{what} must be from {least} to {most}")
    return float(v)


def one_of(v, what, among):
    if v not in among:
        raise Refused(f"no {what} is called {v!r}")
    return v


def switch(v, what):
    if not isinstance(v, bool):
        raise Refused(f"{what} is neither on nor off")
    return v


def preset_of(p):
    """A preset's choices as Meno hands them (`preset`): the plugin they are of, each chosen look's, studio's and motion's id
    and file, and its own options - each checked for its shape alone; what the files do is the preset's."""
    if not isinstance(p, dict) or p.get("interface") != INTERFACE:
        raise Refused("a preset is not handed under the interface preset")
    if not isinstance(p.get("from"), str) or not PLUGIN_ID.match(p["from"]):
        raise Refused("a preset names no plugin")
    out = {"interface": INTERFACE, "from": p["from"]}
    for kind in KINDS:
        item = p.get(kind)
        if item is None:
            continue
        if not isinstance(item, dict) or not isinstance(item.get("file"), str) or not PRESET_FILE.match(item["file"]):
            raise Refused(f"a preset's {kind} has no file of its folder")
        out[kind] = {"id": str(item.get("id", "")), "file": item["file"]}
    values = p.get("values") or {}
    if not isinstance(values, dict) or any(not isinstance(v, (str, int, float, bool)) for v in values.values()):
        raise Refused("a preset's options are not plain values")
    out["values"] = dict(values)
    return out


def presets_of(items):
    """The preset plugins' choices as Meno hands them (`presets`): one for each plugin whose looks, studios or motions are
    chosen, each checked (`preset_of`); a look, a studio and a motion chosen once at most among them."""
    if not isinstance(items, list) or not items:
        raise Refused("presets are not a list of them")
    out = [preset_of(p) for p in items]
    for kind in KINDS:
        if sum(1 for p in out if kind in p) > 1:
            raise Refused(f"more than one preset {kind} is chosen")
    if len({p["from"] for p in out}) != len(out):
        raise Refused("a preset plugin is handed twice")
    return out


def steps_of(items, presets, frames):
    """A film's steps as Meno hands them (`steps`): each a motion of a preset plugin among `presets`, the molecule it shows, the
    one it becomes (`next`) where it is a change, and its share of the film's frames - each checked for its shape alone."""
    if not isinstance(items, list) or not 1 <= len(items) <= STEPS_MOST:
        raise Refused(f"a film's steps are not a list of 1 to {STEPS_MOST}")
    if any("motion" in p for p in presets):
        raise Refused("a film in steps has one motion chosen for all of it too")
    out = []
    for s in items:
        p = preset_of({"interface": INTERFACE, "from": s.get("from"), "motion": s.get("motion")}) if isinstance(s, dict) else {}
        if "motion" not in p:
            raise Refused("a step of a film has no motion")
        if p["from"] not in {q["from"] for q in presets}:
            raise Refused("a step's motion is of a preset plugin that is not handed")
        out.append({"from": p["from"], "motion": p["motion"], "molecule": whole(s.get("molecule"), "A step's molecule", 0, 9999),
                    **({"next": whole(s["next"], "A step's next molecule", 0, 9999)} if s.get("next") is not None else {}),
                    "frames": whole(s.get("frames"), "A step's frames", 2, 3600)})
    if sum(s["frames"] for s in out) != frames:
        raise Refused("a film's steps do not add up to its frames")
    return out


def plugin_home():
    """The plugin's data folder, where its environment (`venv`) and its files (`files`, Blender's own) are: the folder holding the environment this worker runs in. None where it is run some other way (a test)."""
    prefix = os.path.abspath(sys.prefix)
    if os.path.basename(prefix) == "venv" and os.path.isdir(os.path.dirname(prefix)):
        return os.path.dirname(prefix)
    return None


def background_of(film, options):
    """The background asked for: a picture's (`background`), or a film's (`film-background`; a job that says `background`
    alone - written by hand, or before a film had its own choice - is read for a film too)."""
    if not film:
        return one_of(options.get("background", "transparent"), "background", BACKGROUNDS)
    return one_of(options.get("film-background", options.get("background", "white")), "background", BACKGROUNDS)


def even_up(n):
    """`n`, or the even number just above it."""
    return n + n % 2


def matte_of(width, height):
    """Where a film on a transparent background keeps its alpha, in each frame of its film for the page (docs/blender.md):
    "below" its picture, or to its "right" - each half the film's size made even, the larger kept within FRAME_MOST -; none
    where neither fits."""
    w, h = even_up(width), even_up(height)
    if w <= FRAME_MOST[0] and 2 * h <= FRAME_MOST[1]:
        return "below"
    if 2 * w <= FRAME_MOST[0] and h <= FRAME_MOST[1]:
        return "right"
    return None


TOO_LARGE = (f"a film on a transparent background is at most {FRAME_MOST[0]} x {FRAME_MOST[1] // 2} or "
             f"{FRAME_MOST[0] // 2} x {FRAME_MOST[1]} pixels: make it smaller, or choose a background colour")


def settings_of(entry, options):
    """A render's settings, as render.py reads them: what Meno asked for, and the options chosen, each checked."""
    if not isinstance(entry, dict):
        raise Refused("an entry is not a scene")
    scene = entry.get("scene")
    if not isinstance(scene, str) or not NAME.match(scene):
        raise Refused("a scene has no name a job's file can have")
    film = switch(entry.get("film", False), "Whether it is a film")
    width = whole(entry.get("width"), "The width", 16, 8192)
    height = whole(entry.get("height"), "The height", 16, 8192)
    background = background_of(film, options)
    # (a film on a transparent background: where its alpha lies in its film for the page - one too large for that, refused)
    matte = matte_of(width, height) if film and background == "transparent" else None
    if film and background == "transparent" and matte is None:
        raise Refused(TOO_LARGE)
    frames = whole(entry.get("frames", 1), "The frames", 1, 3600)
    presets = presets_of(entry["presets"]) if entry.get("presets") is not None else []
    return {
        "scene": scene,
        "out": FILM if film else PICTURE,
        "film": film,
        "width": width,
        "height": height,
        "frames": frames,
        "fps": whole(entry.get("fps", 1), "The frames a second", 1, 120),
        "engine": one_of(options.get("engine", "cycles"), "engine", ENGINES),
        "samples": whole(options.get("samples", 128), "The samples", 1, 4096),
        "denoise": switch(options.get("denoise", True), "Noise removal"),
        "device": one_of(options.get("device", "auto"), "device", DEVICES),
        # (where what is learned of this computer is kept: the plugin's data folder, which this worker knows)
        **({"probe_dir": plugin_home()} if plugin_home() else {}),
        "background": background,
        **({"matte": matte, "slides": SLIDES} if matte else {}),
        "colours": one_of(options.get("colours", "neutral"), "colour transform", COLOURS),
        "key": number(options.get("key", 1), "The key light", 0, 10),
        "ambient": number(options.get("ambient", 1), "The light all round", 0, 10),
        "softness": number(options.get("softness", 10), "The shadows' softness", 0, 90),
        "quality": one_of(options.get("quality", "high"), "film quality", QUALITIES),
        # (how it is shaded and outlined: the look's, which Meno gives with the entry)
        "shading": one_of(entry.get("shading", "lit"), "shading", SHADINGS),
        "band": number(entry.get("band", 0.5), "The lit band's size", 0.05, 1),
        "outlines": one_of(entry.get("outlines", "none"), "outlines", OUTLINES),
        "outline": number(entry.get("outline", 3), "The outline's width", 0.5, 20),
        "outline_colour": one_of(entry.get("outline_colour", "black"), "outline colour", OUTLINE_COLOURS),
        # (a film's Once or Loop, and a preset's look, studio or motion, where one is chosen)
        **({"mode": one_of(entry.get("mode", "once"), "mode", MODES)} if film else {}),
        **({"presets": presets} if presets else {}),
        # (a film in steps: several motions, one after the other, on one or more molecules)
        **({"steps": steps_of(entry["steps"], presets, frames)} if film and entry.get("steps") is not None else {}),
    }


def script_text(name=SCRIPT):
    """A script, as this plugin carries it (render.py, presets.py): copied into the job's folder, so that the job holds all it runs."""
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), name), encoding="utf-8") as f:
        return f.read()


def op_prepare(m):
    if m.get("step") != "render":
        raise Refused(f"this plugin does no {m.get('step')!r}")
    options = m.get("options") or {}
    cores = m.get("cores")
    threads = whole(cores, "The cores", 1, 1024) if cores is not None else 0
    jobs = []
    for i, entry in enumerate(m.get("entries") or []):
        settings = settings_of(entry, options)
        args = ["-b", "--factory-startup", "-noaudio", "--offline-mode"]
        if threads:
            args += ["-t", str(threads)]
        args += ["--python-exit-code", "1", "-P", SCRIPT, "--", SETTINGS]
        jobs.append({
            "entries": [i],
            "program": PROGRAM,
            "args": args,
            "files": [
                {"name": SCRIPT, "text": script_text()},
                {"name": PRESETS_SCRIPT, "text": script_text(PRESETS_SCRIPT)},
                {"name": SETTINGS, "text": json.dumps(settings, indent=1) + "\n"},
            ],
            "reads": [],
        })
    if not jobs:
        raise Refused("nothing came in")
    return {"jobs": jobs}


# (Blender's own last words as it quits: "Error: script failed" and "Error: Not freed memory blocks")
BLENDER_OWN = re.compile(r"^Error: (script failed|Not freed memory blocks)", re.I)
# (an exception Python raised, as its traceback ends: its kind, then what it says - "TypeError: ...")
RAISED = re.compile(r"^[A-Za-z_][\w.]*(Error|Exception|Exit)\b: ")


# (where what was raised has been said in full: Blender's own words after it - its last, its version as it quits, "Blender
# quit" - or a line of its progress as it renders - "Fra:", "Saved:", "Time:", a line it stamps with the time, info and
# warnings - or of render.py's own: "progress 3/100", "Rendering on ...", "Making the film", "Rendered ...")
SAID_AFTER = re.compile(
    r"^(Error: (script failed|Not freed memory blocks)|Blender |Traceback |progress \d+/\d+$|Fra:|Saved:|Time:|Info:|Warning:"
    r"|\d+:\d+(\.\d+)?\s|Rendering |Making the film|Rendered )",
    re.I,
)


# A place on the computer, written whole, begins at a root: "/", "~/", "~name/" or "~name" (a home, with its user's name), a drive's
# "C:\" or "C:/", a share's "\\", or a
# "file://" link - never inside a word or another link's address (https://, s3://: left as they are).
ROOT = re.compile(r"""(?<![\w.:/\\~-])(?:file://(?:localhost)?(?=/)|[A-Za-z]:[\\/]|\\\\(?=[^\s\\])|~[\w.-]*[\\/]|~[A-Za-z][\w.-]*(?![\w./\\-])|/(?=[^\s/\\]))""", re.I)
QUOTES = "'\"`"
# (what ends a file's name inside a word: a line number, a list, a sentence - "x.py:12:", "x.py,", "x.prior)")
NAME_ENDS = re.compile(r"""[:;,)\]}>]""")
# (a file's name: an extension after a name of its own - model.prior; .config and jane are folders' or none)
FILE_NAME = re.compile(r"[^.]\.\w+$")


def _place_at(words, start):
    """Where a place written whole from a root at `start` ends, and its last name. Quoted - its root right after a quote -
    it runs to that quote where it closes (followed by no letter or digit: o'brien's quote does not close it); unquoted,
    to a blank - its file's name ends it there - and on, from a folder's name, over a blank whose next word holds a
    separator too ("C:\\Users\\Jane Doe\\x.prior")."""
    q = words[start - 1] if start and words[start - 1] in QUOTES else None
    if q:
        end = start
        while True:
            end = words.find(q, end)
            if end < 0:
                end = len(words)
                break
            if end + 1 >= len(words) or not words[end + 1].isalnum():
                break
            end += 1
        body, rest = words[start:end], ""
    else:
        end = start
        while end < len(words) and not words[end].isspace():
            end += 1
        while True:
            # (a file's name ends it: on over a blank only from a folder's name, to a word that holds a separator too)
            if FILE_NAME.search(NAME_ENDS.split(re.split(r"[\\/]", words[start:end])[-1])[0]):
                break
            m = re.match(r"\s(\S+)", words[end:])
            if not m or not re.search(r"[\\/]", m.group(1)):
                break
            end += m.end()
        body = words[start:end]
        cut = max(body.rfind("/"), body.rfind("\\"))
        tail = body[cut + 1:]
        m = NAME_ENDS.search(tail)
        rest = tail[m.start():] if m else ""
        body = body[: len(body) - len(rest)]
        # (a quote closing the words around it is no name's)
        while body and body[-1] in QUOTES:
            rest, body = body[-1] + rest, body[:-1]
        end = start + len(body)
    name = re.split(r"[\\/]", body.rstrip("\\/"))[-1] if body.rstrip("\\/") else ""
    return end, name


def placeless(words):
    """Words with each place on the computer written whole (`ROOT`, `_place_at`) taken out: a file's place said by its
    name alone - the last name, where it has an extension ("/Users/name/My Models/model.prior" is "model.prior") - and a
    folder's by "a folder", its names said by none ("/Users/name" is "a folder"): a failure's words are copied into
    reports and questions, and no folder - the home folder with the person's name in it, the program's own - is a word
    for them. Left as they are: a path from no root (models/x) and a link with an address (https://). Unquoted, a path is
    taken to end at a blank unless the word after it holds a separator, so a folder's name of three words or more
    ("/Users/Jane van Doe/x.prior") leaves its later words, and a word holding a slash right after a folder's place
    ("/Users/jane and/or") is taken for part of it."""
    out, at = [], 0
    for m in ROOT.finditer(words):
        if m.start() < at:
            continue
        end, name = _place_at(words, m.start())
        file = FILE_NAME.search(name) is not None
        out.append(words[at:m.start()] + (name if file else "a folder"))
        at = end
    return "".join(out) + words[at:]


def why_of(log):
    """Why Blender stopped (`said_of`), each place on the computer in it, written whole, said by its file's name alone."""
    return placeless(said_of(log))


def said_of(log):
    """Why Blender stopped, as it says: the last that render.py said as it stopped ("render.py: ...", said without the
    script's name, which is no word for the person) or that Python raised - all of it, a message of several lines as
    one - else its last line that says error, else its last; never Blender's own last words as it quits, "Error:
    script failed" and "Error: Not freed memory blocks"."""
    lines = [line.strip() for line in log.splitlines() if line.strip()]
    told = [line for line in lines if not BLENDER_OWN.match(line)]
    for k in range(len(lines) - 1, -1, -1):
        if "render.py:" in lines[k] or RAISED.match(lines[k]):
            first = re.sub(r"^.*?render\.py:\s*", "", lines[k]) if "render.py:" in lines[k] else lines[k]
            whole = [first[:1].upper() + first[1:]]
            for more in lines[k + 1:]:
                if SAID_AFTER.match(more):
                    break
                whole.append(more)
            return " ".join(whole)
    for line in reversed(told):
        if re.search(r"\berror\b", line, re.I):
            return line
    return told[-1] if told else (lines[-1] if lines else "Blender said nothing")


def op_collect(m):
    if m.get("step") != "render":
        raise Refused(f"this plugin does no {m.get('step')!r}")
    if m.get("ended") != "done":
        return {"why": why_of(m.get("log") or "")}
    made = []
    for i, entry in enumerate(m.get("entries") or []):
        film = isinstance(entry, dict) and entry.get("film") is True
        if not film:
            made.append({"entry": i, "file": PICTURE, "media": "image/png"})
            continue
        # (a film on a transparent background: its film for the page, saying where its alpha lies, and its film with transparency)
        s = settings_of(entry, m.get("options") or {})
        if s.get("matte"):
            made.append({"entry": i, "file": FILM, "media": "video/mp4", "matte": s["matte"]})
            made.append({"entry": i, "file": SLIDES, "media": "video/quicktime"})
        else:
            made.append({"entry": i, "file": FILM, "media": "video/mp4"})
    result = {"made": made}
    # (the graphics processor asked for, and Blender fell back to the processor: said once, which the card may show - nothing where it rendered on the graphics processor or was not asked to)
    if FELL_BACK in (m.get("log") or "") or FASTER in (m.get("log") or ""):
        result["note"] = "Rendered on the processor"
    return result


OPS = {"prepare": op_prepare, "collect": op_collect}


def answer(line):
    try:
        m = json.loads(line)
    except ValueError:
        return {"ok": False, "error": "not JSON"}
    op = OPS.get(m.get("op"))
    try:
        if op is None:
            raise Refused(f"no such request: {m.get('op')!r}")
        return {"id": m.get("id"), "ok": True, "result": op(m)}
    except Refused as e:
        return {"id": m.get("id"), "ok": False, "error": f"Blender: {e}."}
    except Exception as e:  # noqa: BLE001 - said, not thrown: the worker keeps answering
        return {"id": m.get("id"), "ok": False, "error": f"Blender: {e}"}


def main():
    print(json.dumps({"event": "ready", "version": VERSION}), flush=True)
    for line in sys.stdin:
        line = line.strip()
        if line:
            print(json.dumps(answer(line)), flush=True)


if __name__ == "__main__":
    main()
