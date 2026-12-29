"""The catalogue Meno reads (`catalogue.json`): each plugin's latest release - its id, version, what it is, under which
licence, the plugin contract it is written to - no fact of its environment, which is known once it is downloaded, the systems it runs on, what it does (roles, kinds of step, kinds it
reads), the kinds of file it brings that are told by their marks (`fileKinds`: so that Meno can say, of a file nothing
added reads, which plugin would read it; from contract 2, a kind whose reader gives a drawing says so, `gives`, and
whether its files are bytes, `bytes`), the tables of atoms its program prints as papers quote them (`quotedTables`, for
the same), the plugin it brings presets to (`presetsFor`: the plugin its presets' interface is used through), and its
archive (url, SHA-256, size) and its manifest's SHA-256 - and when it was issued, which is what Meno orders catalogues by:
UTC, to the second, as `2026-11-05T13:04:09Z` and in no other form. Besides, the plugins no longer offered (`retired`, from
tools/retired.json: each one's id, name and why, in words), so that Meno can say why one set up before is not got again.
Usage: python3 -I tools/build_catalogue.py <archives folder> <base url> [<issued>] [--full <path>] > catalogue.json, the
folder holding each plugin's latest `<id>-<version>.tar.gz` and nothing else; `issued` the time given (the release job's,
later than the catalogue published), or now.

Two lists, one issued (tools/readers.json): catalogue.json, on the standard output, holds only the entries the oldest
released Meno still in use reads whole - one it does not would refuse it the whole list - and `--full` writes every entry
to its own file (catalogue-2.json), the list Meno 0.1.23 and later read. Both carry `retired`."""

import datetime
import hashlib
import io
import json
import os
import pathlib
import re
import sys
import tarfile


def js_text(v, most):
    """Meno's `text()` (src/lib/plugins/catalogue.ts): a string that is not blank and is at most `most` UTF-16 units long."""
    return isinstance(v, str) and v.strip() != "" and len(v.encode("utf-16-le")) // 2 <= most


def refused_by_meno(e):
    """Why Meno's catalogue reader (`entryOf`) would refuse this entry - and with it the whole list - or None. Each check
    is the reader's own: a field present (even as "") must be as `text()` takes it."""
    if not isinstance(e.get("id"), str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,39}", e["id"]):
        return "id not as Meno takes it"
    if not isinstance(e.get("version"), str) or not re.fullmatch(r"\d{1,6}(\.\d{1,6}){2}", e["version"]):
        return f"version {e.get('version')!r} is not three numbers"
    if not js_text(e.get("name"), 60):
        return "name blank or over 60 characters"
    if not js_text(e.get("licence"), 200):
        return "licence blank or over 200 characters"
    c = e.get("contract")
    if not isinstance(c, int) or isinstance(c, bool) or c < 1:
        return "contract is not a whole number above 0"
    for key, most in (("description", 400), ("terms", 2000), ("cite", 2000)):
        if e.get(key) is not None and not js_text(e[key], most):
            return f"{key} is blank or over {most} characters (it is {len(str(e[key]).encode('utf-16-le')) // 2})"
    if e.get("homepage") is not None and not (isinstance(e["homepage"], str) and re.fullmatch(r"https://[^\s]{1,300}", e["homepage"])):
        return "homepage is not an https address of 300 characters or fewer with no space"
    src = e.get("source", {})
    if not (isinstance(src.get("sha256"), str) and re.fullmatch(r"[0-9a-f]{64}", src["sha256"])) or not isinstance(src.get("bytes"), int) or src["bytes"] < 1:
        return "source fingerprint or size not as Meno takes them"
    if not re.fullmatch(r"[0-9a-f]{64}", str(e.get("manifestSha256"))):
        return "manifest fingerprint not as Meno takes it"
    return None

args = sys.argv[1:]
full = None
if "--full" in args:
    i = args.index("--full")
    full = pathlib.Path(args[i + 1])
    del args[i : i + 2]
folder, base = pathlib.Path(args[0]), args[1].rstrip("/")
ISSUED = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")
issued = args[2] if len(args) > 2 else datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
if not ISSUED.fullmatch(issued):
    sys.exit(f"issued must be UTC to the second, as 2026-11-05T13:04:09Z: {issued}")
datetime.datetime.strptime(issued, "%Y-%m-%dT%H:%M:%SZ")
entries = []
for archive in sorted(folder.glob("*.tar.gz")):
    data = archive.read_bytes()
    with tarfile.open(fileobj=io.BytesIO(data)) as t:
        member = t.getmember("manifest.json")
        raw = t.extractfile(member).read()
    m = json.loads(raw)
    if archive.name != f"{m['id']}-{m['version']}.tar.gz":
        sys.exit(f"{archive.name}: not its manifest's id and version")
    steps = sorted({k for s in m.get("steps", []) for k in s.get("kinds", [])})
    entry = {
        "id": m["id"],
        "version": m["version"],
        "name": m["name"],
        "licence": m.get("licence", ""),
        "contract": m.get("contract", 1),
        "systems": m.get("systems", []),
        "roles": [r["role"] for r in m.get("roles", [])],
        "kinds": steps,
        "reads": m.get("reads", []),
        "source": {"url": f"{base}/{m['id']}-v{m['version']}/{archive.name}", "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)},
        "manifestSha256": hashlib.sha256(raw).hexdigest(),
    }
    # (each kind of file it brings that is told by its marks, as Meno tells it: its id, name, extensions and marks, and
    #  whether the plugin's own program writes it; and, from contract 2, that its reader gives a drawing and, only then,
    #  that its files are bytes)
    #  - only those it reads; a mark's `at` and `anyCase`, and `bytes`, written only where they are set, never as false
    def mark(k):
        return {"text": k["text"], **({"at": "line-start"} if k.get("at") == "line-start" else {}), **({"anyCase": True} if k.get("anyCase") is True else {})}

    def drawing(k):
        c = entry["contract"]
        if not (isinstance(c, int) and c >= 2 and k.get("gives") == "drawing"):
            return {}
        return {"gives": "drawing", **({"bytes": True} if k.get("bytes") is True else {})}

    told = [
        {"id": k["id"], "name": k["name"], "extensions": k.get("extensions", []), "marks": [mark(x) for x in k["marks"]], **({"writtenBy": k["writtenBy"]} if k.get("writtenBy") else {}), **drawing(k)}
        for k in m.get("kinds", [])
        if k.get("marks") and k["id"] in m.get("reads", [])
    ]
    if told:
        entry["fileKinds"] = told
    # (each table of atoms its program prints, as papers quote it - so that Meno can say, of such a table pasted where
    #  no plugin added reads it, whose it is to read: as the manifest declares it)
    #  - one Meno's own check of a manifest would drop is left out (lib/plugins/manifest `acceptQuotedTables`)
    def table_ok(t):
        lines = lambda v, least: isinstance(v, list) and least <= len(v) <= 8 and all(isinstance(x, str) and 1 <= len(x.strip()) <= 80 for x in v)
        cols = t.get("columns")
        return (isinstance(t.get("id"), str) and re.fullmatch(r"[a-z][a-z0-9-]{0,39}", t["id"]) is not None and lines(t.get("headings"), 1) and lines(t.get("heads", []), 0)
                and isinstance(cols, list) and len(set(cols)) == len(cols) and set(cols) <= {"centre", "atomic-number", "element", "type", "x", "y", "z"}
                and {"x", "y", "z"} <= set(cols) and ("atomic-number" in cols) != ("element" in cols))

    tables, ids = [], set()
    for t in m.get("quotedTables", []):
        if table_ok(t) and t["id"] not in ids and len(tables) < 4:
            ids.add(t["id"])
            # (as the manifest's check keeps it: each line trimmed, nothing else of it)
            tables.append({"id": t["id"], "headings": [x.strip() for x in t["headings"]], "heads": [x.strip() for x in t.get("heads", [])], "columns": t["columns"]})
    if tables:
        entry["quotedTables"] = tables
    # (the plugin it brings presets to: the one of its `depends` whose interfaces hold the presets' interface - one, or none said)
    presets = m.get("presets")
    if isinstance(presets, dict):
        through = [d["plugin"] for d in m.get("depends", []) if any(i.get("id") == presets.get("interface") for i in d.get("interfaces", []))]
        if len(through) != 1:
            sys.exit(f"{archive.name}: its presets' interface is used through {len(through)} plugins, not one")
        entry["presetsFor"] = through[0]
    # (a description Meno reads as blank would refuse the list: written only where there is one)
    for extra in ("description", "cite", "terms"):
        if m.get(extra):
            entry[extra] = m[extra]
    # (an entry Meno's reader refuses would refuse the whole list for everyone: never issued; the manifest's own check
    #  reads its description to 300, so that is the most here)
    why = refused_by_meno(entry) or (None if "description" not in m or js_text(m["description"], 300) else "description blank or over 300 characters (the manifest check's most)")
    if why:
        sys.exit(f"{archive.name}: Meno would refuse the catalogue - {why}")
    entries.append(entry)
# (the plugins no longer offered: each by its id, its name and why, in words - none of them also on offer)
# (another file in its place where CATALOGUE_RETIRED names one: the tests')
RETIRED = pathlib.Path(os.environ.get("CATALOGUE_RETIRED") or pathlib.Path(__file__).resolve().parent / "retired.json")
retired = json.loads(RETIRED.read_text(encoding="utf-8")) if RETIRED.is_file() else []
ID = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
for r in retired:
    if set(r) != {"id", "name", "why"} or not ID.fullmatch(str(r["id"])) or not all(isinstance(r[k], str) and 1 <= len(r[k].strip()) <= most for k, most in (("name", 60), ("why", 160))):
        sys.exit(f"retired.json: not an id, a name and why: {r}")
if len({r["id"] for r in retired}) != len(retired):
    sys.exit("retired.json: an id twice")
offered = {e["id"] for e in entries} & {r["id"] for r in retired}
if offered:
    sys.exit(f"retired.json: offered and retired at once: {sorted(offered)}")
# (the entries the oldest released Meno still in use reads whole: each role, system and kind it knows - the rest of an entry
#  written here in the form it takes)
READERS = json.loads((pathlib.Path(__file__).resolve().parent / "readers.json").read_text(encoding="utf-8"))
KIND = re.compile(READERS["kind"])


def read_by_oldest(e):
    return (set(e["roles"]) <= set(READERS["roles"]) and set(e["systems"]) <= set(READERS["systems"])
            and all(KIND.fullmatch(k) for k in e["kinds"] + e["reads"]))


oldest = [e for e in entries if read_by_oldest(e)]
# (both lists say what is retired: what an old Meno set up before is no less retired for it)
gone = {"retired": retired} if retired else {}
if full is not None:
    full.write_text(json.dumps({"schema": 1, "issued": issued, "plugins": entries, **gone}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
print(json.dumps({"schema": 1, "issued": issued, "plugins": oldest, **gone}, indent=2, ensure_ascii=False))
