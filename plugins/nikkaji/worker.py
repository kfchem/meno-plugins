"""The Nikkaji plugin's worker: a structure found by its Japanese name in the Japan Chemical Substance Dictionary
(Nikkaji, of the Japan Science and Technology Agency), at the SPARQL service of the RDF Portal that holds NikkajiRDF
(Meno's role *A structure found by its name, in a database outside Meno*, for names with kana or kanji).

One JSON object per line on stdin, one per line back on stdout:

    {"id": 4, "op": "find_name", "name": "...", "most": 8}
    {"id": 4, "ok": true, "result": {"found": [{"id": "J2.300K", "page": "https://rdfportal.org/...", "title": "...", "smiles": "CC(=O)Oc1ccccc1C(=O)O"}], "more": 0}}
    {"id": 4, "ok": true, "result": {"none": true}}
    {"id": 4, "ok": true, "result": {"error": "Nikkaji could not be reached"}}
    {"id": 4, "ok": false, "error": "..."}

    {"event": "ready", "version": "0.1.1"}

What goes out is the name looked up, and nothing else: in the body of one request (never in its address), to
rdfportal.org, through Meno's network gate, once the person has allowed it. Where an entry the name matches holds no
structure in Nikkaji, that entry's English name, as Nikkaji writes it, goes to PubChem (pubchem.ncbi.nlm.nih.gov) the
same way, and PubChem's structure for it is given, said to be PubChem's. Those are the manifest's two hosts. No header
says anything of the person or the computer: the client's name is the one Python's own library gives any script.

The plugin does no chemistry and chooses nothing. Each record is a structure alone - Nikkaji's SMILES as Nikkaji
writes it, or PubChem's - and Meno works out its formula, charge, parts and stereo itself. Every entry whose Japanese
name is the name asked, exactly, is given, in one stated order (`order_of`): none is chosen for the person. An answer
that does not fit what the plugin reads is refused, in words - never guessed at.

The structures are NikkajiRDF's, given under its licence, which asks for attribution: NBDC NikkajiRDF, (c) Japan
Science and Technology Agency, licensed under CC Attribution 4.0 International (docs/nikkaji.md, *Licence*), said in
the plugin's description, where Meno lists it.
"""

import json
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

VERSION = "0.1.1"

#: The service, in one place: its host, the path of its SPARQL endpoint, and the two graphs of NikkajiRDF the lookup
#: joins - the core graph, where an entry's number and names hang on its own id, linked by owl:sameAs to its structure,
#: and the SMILES graph, where the structure's SMILES hangs on it. A test alone gives another base (`--base`), a
#: stand-in on its own computer; what ships is this.
HOST = "rdfportal.org"
BASE_URL = f"https://{HOST}"
PATH = "/primary/sparql"
CORE_GRAPH = "http://rdfportal.org/dataset/nikkaji/core"
SMILES_GRAPH = "http://rdfportal.org/dataset/nikkaji/smiles"
#: An entry's own id, as NikkajiRDF names it: its page (`page_of`) is that id described by the service itself.
ENTRY = re.compile(r"http://stirdf\.jst\.go\.jp/id/\d{1,30}")

#: PubChem, asked only for an entry with no structure in Nikkaji, by that entry's English name: the name in the body
#: of one request, the title and SMILES of each compound PubChem holds under it back (PUG REST, docs/nikkaji.md). A
#: test alone gives another base (`--pubchem`).
PUBCHEM_HOST = "pubchem.ncbi.nlm.nih.gov"
PUBCHEM_URL = f"https://{PUBCHEM_HOST}"
PUBCHEM_PATH = "/rest/pug/compound/name/property/Title,SMILES/JSON"
#: PubChem asks for at most 5 requests a second (its programmatic-access policy): one request starts at least this
#: long, in seconds, after the one before.
PUBCHEM_SPACING = 0.2

#: One request is given at most this long, in seconds; a whole lookup, its retries and the waits before them, this
#: long. A lookup by one name answered in under a second when measured; the services publish no timeout of their own.
TIMEOUT = 20.0
DEADLINE = 50.0
#: A gateway's or a busy service's fault - 502, 503 or 504 - is asked once more, after this long, in seconds: the
#: plugin's own choice, as neither service gives a number. Twice, and the service is not reached.
RETRY_WAIT = 3.0
#: The most of an answer read, in bytes, and the most rows asked for: a larger answer is refused, not read.
MOST_READ = 1 << 20
MOST_ROWS = 500
#: The most records asked for at once; the longest name looked up, title and SMILES given (a longer title or SMILES
#: is refused, never cut); the most entries with no structure whose English names go to PubChem in one lookup.
MOST_ASKED = 100
NAME_MOST = 300
TITLE_MOST = 300
SMILES_MOST = 4000
PUBCHEM_MOST = 3
#: How many names' answers the worker keeps while it runs, so that the same name asked again does not go out again.
#: In memory alone: nothing is kept on disk, and an error is never kept.
KEPT_MOST = 512

#: The headers sent, all of them beside those HTTP itself needs: none says who asks, or from where.
AGENT = f"Python-urllib/{urllib.request.__version__}"
HEADERS = {"User-Agent": AGENT, "Accept": "application/sparql-results+json",
           "Content-Type": "application/x-www-form-urlencoded"}
PUBCHEM_HEADERS = {"User-Agent": AGENT, "Accept": "application/json",
                   "Content-Type": "application/x-www-form-urlencoded"}

#: A Nikkaji number: J, digits in groups split by dots, a check letter (J2.300K, J2.246.037D).
NUMBER = re.compile(r"J(\d+(?:\.\d+)*)[A-Z]")

#: What the plugin says, in words.
NOT_REACHED = "Nikkaji could not be reached"
LATE = "Nikkaji did not answer in time"
PUBCHEM_NOT_REACHED = "PubChem could not be reached"
PUBCHEM_LATE = "PubChem did not answer in time"


def not_read(status, who="Nikkaji"):
    return f"{who} answered what this plugin does not read (HTTP {status})"


class Said(Exception):
    """A lookup that ends in words: what the person is told."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    # (an answer elsewhere is no answer of the host asked: a redirect is not followed, but taken as it comes)
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def forms_of(name):
    """The forms a name is looked up in: as typed, and in its compatibility form (NFKC) where that differs - half-width
    katakana as full-width, full-width Latin letters and digits as plain ones - each once, ends trimmed."""
    typed = name.strip()
    return list(dict.fromkeys([typed, unicodedata.normalize("NFKC", typed).strip()]))


def literal_of(text):
    """A SPARQL string literal holding `text` exactly, in Japanese (its quote, backslash and line ends escaped)."""
    escaped = (text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "\\r")
               .replace("\t", "\\t"))
    return f'"{escaped}"@ja'


def query_of(forms):
    """The SPARQL query for a name: each entry whose Japanese name is one of its forms, exactly - its number, its own
    id, the form matched, its SMILES where Nikkaji holds one, and its English names."""
    return ("PREFIX owl: <http://www.w3.org/2002/07/owl#>\n"
            "PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>\n"
            "PREFIX dct: <http://purl.org/dc/terms/>\n"
            "PREFIX sio: <http://semanticscience.org/resource/>\n"
            "SELECT DISTINCT ?num ?n ?label ?smiles ?en WHERE {\n"
            f" VALUES ?label {{ {' '.join(literal_of(f) for f in forms)} }}\n"
            f" GRAPH <{CORE_GRAPH}> {{ ?n rdfs:label ?label ; dct:identifier ?num ; owl:sameAs ?c .\n"
            "  OPTIONAL { ?n rdfs:label ?en . FILTER(langMatches(lang(?en), \"en\")) } }\n"
            f" OPTIONAL {{ GRAPH <{SMILES_GRAPH}> {{ ?c sio:CHEMINF_000200 ?s . ?s a sio:CHEMINF_000007 ;"
            " sio:SIO_000300 ?smiles . } }\n"
            f"}} LIMIT {MOST_ROWS}")


def page_of(entry):
    """An entry's page: its own id described by the service - on the manifest's host, whatever base a test gives."""
    return f"{BASE_URL}{PATH}?" + urllib.parse.urlencode({"query": f"DESCRIBE <{entry}>"}, quote_via=urllib.parse.quote)


class Service:
    """A service, as this worker reaches it: one request at a time, each within its time and its size, a gateway's or
    a busy service's fault asked once more."""

    def __init__(self, base=BASE_URL, path=PATH, headers=HEADERS, kinds=("application/sparql-results+json",
                 "application/json"), who="Nikkaji", clock=time.monotonic, sleep=time.sleep, spacing=0.0):
        self.base = base.rstrip("/")
        self.path, self.headers, self.kinds, self.who = path, headers, kinds, who
        self.clock = clock
        self.sleep = sleep
        self.spacing, self.last = spacing, None
        # (the default handlers: the proxy Meno points the worker at is honoured, from its environment)
        self.opener = urllib.request.build_opener(_NoRedirect)
        self.opener.addheaders = []

    def _late(self):
        return LATE if self.who == "Nikkaji" else PUBCHEM_LATE

    def _not_reached(self):
        return NOT_REACHED if self.who == "Nikkaji" else PUBCHEM_NOT_REACHED

    def _once(self, body, until):
        """One request: its status, its headers and its body (at most MOST_READ + 1 bytes), or words."""
        if self.spacing and self.last is not None and self.clock() - self.last < self.spacing:
            self.sleep(self.spacing - (self.clock() - self.last))
        started = self.last = self.clock()
        left = min(TIMEOUT, until - started)
        if left <= 0:
            raise Said(self._late())
        req = urllib.request.Request(self.base + self.path, data=body, headers=dict(self.headers), method="POST")
        try:
            try:
                answer = self.opener.open(req, timeout=left)
            except urllib.error.HTTPError as e:
                answer = e
            with answer:
                status, got = answer.getcode(), answer.headers
                chunks, size = [], 0
                while size <= MOST_READ:
                    if self.clock() - started > left:
                        raise Said(self._late())
                    chunk = answer.read(min(65536, MOST_READ + 1 - size))
                    if not chunk:
                        break
                    chunks.append(chunk)
                    size += len(chunk)
        except Said:
            raise
        except TimeoutError:
            raise Said(self._late()) from None
        except urllib.error.URLError as e:
            raise Said(self._late() if isinstance(e.reason, TimeoutError) else self._not_reached()) from None
        except OSError:
            raise Said(self._not_reached()) from None
        return status, got, b"".join(chunks)

    def ask(self, fields, until, also=()):
        """The service's status and JSON answer for the form `fields` sent; a status other than 200 or one of `also`
        said in words."""
        body = urllib.parse.urlencode(fields).encode("ascii")
        status, got, raw = self._once(body, until)
        if status in (502, 503, 504):
            if self.clock() + RETRY_WAIT >= until:
                raise Said(self._not_reached())
            self.sleep(RETRY_WAIT)
            status, got, raw = self._once(body, until)
            if status in (502, 503, 504):
                raise Said(self._not_reached())
        if status != 200 and status not in also:
            raise Said(not_read(status, self.who))
        # (an answer over the size read is refused; one not said to be JSON - an HTML page, say - is never read as JSON)
        kind = (got.get("Content-Type", "") if got else "").split(";")[0].strip().lower()
        if len(raw) > MOST_READ or kind not in self.kinds:
            raise Said(not_read(status, self.who))
        try:
            return status, json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise Said(not_read(status, self.who)) from None


def pubchem(base=PUBCHEM_URL, clock=time.monotonic, sleep=time.sleep):
    """PubChem, as this worker reaches it: as the SPARQL service is reached, at its own path, with JSON alone read."""
    return Service(base, PUBCHEM_PATH, PUBCHEM_HEADERS, ("application/json",), "PubChem", clock, sleep, PUBCHEM_SPACING)


def _record(v):
    return isinstance(v, dict)


def _literal(v):
    """A binding's literal: its text - or None where it is not one."""
    if not (_record(v) and v.get("type") in ("literal", "typed-literal") and isinstance(v.get("value"), str)):
        return None
    return v["value"]


def _words(v, most):
    return isinstance(v, str) and bool(v.strip()) and len(v) <= most and v == v.strip()


def order_of(number):
    """The order entries are given in: by their Nikkaji numbers, those of fewer groups first, then group by group as
    numbers (J2.300K, J9.168E, J2.246.037D). An order, not a choice: every entry is given."""
    groups = [int(g) for g in NUMBER.fullmatch(number).group(1).split(".")]
    return (len(groups), groups, number)


def entries_of(data):
    """Each entry the answer holds - its number, its own id, the name matched, its SMILES (none where Nikkaji holds
    none) and its English names - in `order_of`'s order. Anything of another shape is refused whole."""
    rows = data.get("results") if _record(data) else None
    rows = rows.get("bindings") if _record(rows) else None
    if not isinstance(rows, list):
        raise Said(not_read(200))
    held = {}
    for row in rows:
        if not _record(row):
            raise Said(not_read(200))
        num, entry, label = _literal(row.get("num")), row.get("n"), _literal(row.get("label"))
        entry = entry.get("value") if _record(entry) and entry.get("type") == "uri" else None
        if not num or not NUMBER.fullmatch(num) or not isinstance(entry, str) or not ENTRY.fullmatch(entry) or not label:
            raise Said(not_read(200))
        smiles = _literal(row.get("smiles")) if "smiles" in row else None
        if "smiles" in row and not _words(smiles, SMILES_MOST):
            raise Said(not_read(200))
        e = held.setdefault(num, {"number": num, "entry": entry, "title": label, "smiles": [], "en": []})
        if smiles and smiles not in e["smiles"]:
            e["smiles"].append(smiles)
        en = _literal(row.get("en")) if "en" in row else None
        # (an English name with markup - <sup>, say - or too long is never sent: PubChem holds no name so written)
        if en and en not in e["en"] and len(en) <= NAME_MOST and "<" not in en:
            e["en"].append(en)
    return [held[n] for n in sorted(held, key=order_of)]


def pubchem_records(entry, status, data):
    """The compounds PubChem holds under an entry's English name, each a record said to be PubChem's (the entry's
    number with its CID, its page at PubChem, PubChem's own title, its SMILES); none where PubChem holds none (a 404 of
    PUG REST's NotFound). Anything of another shape is refused whole."""
    if status == 404:
        fault = data.get("Fault") if _record(data) else None
        if _record(fault) and fault.get("Code") == "PUGREST.NotFound":
            return []
        raise Said(not_read(404, "PubChem"))
    table = data.get("PropertyTable") if _record(data) else None
    found = table.get("Properties") if _record(table) else None
    if not isinstance(found, list) or not found:
        raise Said(not_read(200, "PubChem"))
    records = []
    for p in found:
        cid = p.get("CID") if _record(p) else None
        if not (isinstance(cid, int) and not isinstance(cid, bool) and cid > 0):
            raise Said(not_read(200, "PubChem"))
        if not (_words(p.get("Title"), TITLE_MOST) and _words(p.get("SMILES"), SMILES_MOST)):
            raise Said(not_read(200, "PubChem"))
        records.append({"id": f"{entry['number']} / PubChem CID {cid}", "page": f"{PUBCHEM_URL}/compound/{cid}",
                        "title": p["Title"], "smiles": p["SMILES"]})
    return records


class Worker:
    """What the worker keeps while it runs: the services, and the records already found, by name."""

    def __init__(self, service, pubchem_service=None):
        self.service = service
        self.pubchem = pubchem_service or pubchem(clock=service.clock, sleep=service.sleep)
        self.kept = {}

    def records_of(self, forms):
        """Every record for the name's forms, in order: each entry's own structure where Nikkaji holds one, else
        PubChem's for its English name (for the first `PUBCHEM_MOST` such entries) - or words where nothing is found
        and a service failed."""
        until = self.service.clock() + DEADLINE
        _, data = self.service.ask({"query": query_of(forms)}, until)
        records, failed, asked = [], None, 0
        for e in entries_of(data):
            if e["smiles"]:
                records += [{"id": e["number"], "page": page_of(e["entry"]), "title": e["title"], "smiles": s}
                            for s in e["smiles"]]
            elif e["en"] and asked < PUBCHEM_MOST:
                asked += 1
                try:
                    status, answer = self.pubchem.ask({"name": e["en"][0]}, until, also=(404,))
                    records += pubchem_records(e, status, answer)
                except Said as said:
                    failed = failed or str(said)
        if not records and failed:
            raise Said(failed)
        return records

    def find_name(self, req):
        """The structures the name finds, the first `most` in order, and how many more."""
        name, most = req.get("name"), req.get("most")
        if not isinstance(name, str) or not name.strip() or len(name) > NAME_MOST:
            raise ValueError(f"A name of 1 to {NAME_MOST} characters is looked up")
        if any(unicodedata.category(ch) == "Cc" for ch in name.strip()):
            raise ValueError("A name with no control characters is looked up")
        if not (isinstance(most, int) and not isinstance(most, bool) and 1 <= most <= MOST_ASKED):
            raise ValueError(f"Between 1 and {MOST_ASKED} records are asked for")
        forms = forms_of(name)
        key = tuple(forms)
        if key not in self.kept:
            try:
                records = self.records_of(forms)
            except Said as e:
                return {"error": str(e)}
            if len(self.kept) >= KEPT_MOST:
                self.kept.pop(next(iter(self.kept)))
            self.kept[key] = records
        records = self.kept[key]
        if not records:
            return {"none": True}
        return {"found": records[:most], "more": max(0, len(records) - most)}

    def answer(self, line):
        """One line asked, its answer."""
        try:
            req = json.loads(line)
        except ValueError:
            return {"ok": False, "error": "Not a request"}
        rid = req.get("id") if isinstance(req, dict) else None
        try:
            if not isinstance(req, dict) or req.get("op") != "find_name":
                raise ValueError(f"Not something this plugin does: {req.get('op') if isinstance(req, dict) else req}")
            return {"id": rid, "ok": True, "result": self.find_name(req)}
        except Exception as e:  # (said in words: what fails here is the request's, never the worker's end)
            return {"id": rid, "ok": False, "error": str(e) or "It failed"}


def main(argv):
    base, pubchem_base = BASE_URL, PUBCHEM_URL
    # (a test's stand-ins, on its own computer: never given by Meno, which passes no arguments)
    args = list(argv)
    while len(args) >= 2 and args[0] in ("--base", "--pubchem"):
        base, pubchem_base = (args[1], pubchem_base) if args[0] == "--base" else (base, args[1])
        args = args[2:]
    w = Worker(Service(base), pubchem(pubchem_base))
    print(json.dumps({"event": "ready", "version": VERSION}), flush=True)
    for line in sys.stdin:
        if line.strip():
            print(json.dumps(w.answer(line), ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
