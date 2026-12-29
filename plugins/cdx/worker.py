"""The CDX plugin's worker: a drawing file in the CDX format, or in CDXML, its XML form, given to Meno as a drawing.

A reader plugin's worker (Meno's docs/PLUGINS.md, *A reader that gives a drawing*). One JSON object per line on
stdin, one per line back on stdout:

    {"id": 7, "op": "read", "kind": "cdxml", "name": "a.cdxml", "text": "..."}
    {"id": 8, "op": "read", "kind": "cdx", "name": "a.cdx", "bytes": "<the file, in base64>"}
    {"event": "part", "of": 7, "picture": 1, "at": 0, "bytes": "<base64>"}
    {"id": 7, "ok": true, "result": {"drawing": {...}, "notCarried": [...]}}
    {"id": 7, "ok": false, "error": "..."}

A question may say what Meno takes of pictures, `takes: {pictures: {one, all, part}}`: the most bytes of one, the most
of all, and the most letters of base64 on a line. Then the bytes of the drawing's pictures are written before the
answer, in parts, each picture's in order. A question that does not say so gets no picture.

`probe` says whether a file is of the kind, from its start. It reads what it is sent and nothing else: no file, no
network. Written from the format's published specification alone (docs/cdx.md), with Python's own library.
"""

import base64
import json
import platform
import sys

import from_bytes
import from_xml
import to_record
from model import NotRead


def sent(m):
    """The bytes a request holds."""
    try:
        return base64.b64decode(m["bytes"], validate=True)
    except (TypeError, ValueError) as e:
        raise NotRead("The file's bytes did not come as base64.") from e


def put(m):
    """A line written to Meno."""
    print(json.dumps(m), flush=True)


def pictures_taken(m):
    """What a question says Meno takes of pictures; none where it does not say."""
    takes = m.get("takes")
    told = takes.get("pictures") if isinstance(takes, dict) else None
    if not isinstance(told, dict) or any(type(told.get(name)) is not int or told[name] < 1 for name in ("one", "all", "part")):
        return None
    # (four letters are the least that hold whole bytes)
    return told if told["part"] >= 4 else None


def drawing(file, m, out):
    """The answer to `m`, its file read; before it, the bytes of its pictures are written by `out`."""
    takes = pictures_taken(m)

    def hand(picture, data):
        size = takes["part"] // 4 * 3
        for at, start in enumerate(range(0, len(data), size)):
            out({"event": "part", "of": m.get("id"), "picture": picture, "at": at, "bytes": base64.b64encode(data[start:start + size]).decode()})

    return to_record.drawing_of(file, takes, hand)


def op_probe(m, _):
    if "bytes" in m:
        return {"yes": from_bytes.is_one(sent(m))}
    return {"yes": from_xml.is_one(str(m.get("head") or ""))}


def op_read(m, out):
    if "bytes" in m:
        data = sent(m)
        if not data:
            raise NotRead("The file is empty.")
        return drawing(from_bytes.read(data), m, out)
    text = m.get("text")
    if not isinstance(text, str) or not text.strip():
        raise NotRead("The file is empty.")
    return drawing(from_xml.read(text), m, out)


OPS = {"probe": op_probe, "read": op_read}


def answer(line, out=put):
    """One line asked, its answer - and, before it, the parts of its pictures, written by `out`."""
    try:
        m = json.loads(line)
    except ValueError:
        return {"ok": False, "error": "not JSON"}
    rid = m.get("id")
    op = OPS.get(m.get("op"))
    if op is None:
        return {"id": rid, "ok": False, "error": f"no such request: {m.get('op')}"}
    try:
        return {"id": rid, "ok": True, "result": op(m, out)}
    except Exception as e:  # an answer, never a crash
        return {"id": rid, "ok": False, "error": str(e) or type(e).__name__}


def main():
    put({"event": "ready", "version": platform.python_version()})
    for line in sys.stdin:
        line = line.strip()
        if line:
            put(answer(line))


if __name__ == "__main__":
    main()
