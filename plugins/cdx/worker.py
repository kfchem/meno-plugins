"""The CDX plugin's worker: a drawing file in the CDX format, or in CDXML, its XML form, given to Meno as a drawing.

A reader plugin's worker (Meno's docs/PLUGINS.md, *A reader that gives a drawing*). One JSON object per line on
stdin, one per line back on stdout:

    {"id": 7, "op": "read", "kind": "cdxml", "name": "a.cdxml", "text": "..."}
    {"id": 8, "op": "read", "kind": "cdx", "name": "a.cdx", "bytes": "<the file, in base64>"}
    {"id": 7, "ok": true, "result": {"drawing": {...}, "notCarried": [...]}}
    {"id": 7, "ok": false, "error": "..."}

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


def op_probe(m):
    if "bytes" in m:
        return {"yes": from_bytes.is_one(sent(m))}
    return {"yes": from_xml.is_one(str(m.get("head") or ""))}


def op_read(m):
    if "bytes" in m:
        data = sent(m)
        if not data:
            raise NotRead("The file is empty.")
        return to_record.drawing_of(from_bytes.read(data))
    text = m.get("text")
    if not isinstance(text, str) or not text.strip():
        raise NotRead("The file is empty.")
    return to_record.drawing_of(from_xml.read(text))


OPS = {"probe": op_probe, "read": op_read}


def answer(line):
    try:
        m = json.loads(line)
    except ValueError:
        return {"ok": False, "error": "not JSON"}
    rid = m.get("id")
    op = OPS.get(m.get("op"))
    if op is None:
        return {"id": rid, "ok": False, "error": f"no such request: {m.get('op')}"}
    try:
        return {"id": rid, "ok": True, "result": op(m)}
    except Exception as e:  # an answer, never a crash
        return {"id": rid, "ok": False, "error": str(e) or type(e).__name__}


def main():
    print(json.dumps({"event": "ready", "version": platform.python_version()}), flush=True)
    for line in sys.stdin:
        line = line.strip()
        if line:
            print(json.dumps(answer(line)), flush=True)


if __name__ == "__main__":
    main()
