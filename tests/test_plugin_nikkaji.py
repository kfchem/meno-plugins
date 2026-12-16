"""The Nikkaji plugin's worker (plugins/nikkaji/worker.py), against stand-ins for the SPARQL service and for PubChem
that each test starts on this computer: what it sends for a name - method, path, body and headers - how it reads each
answer, which order it gives several entries in, when PubChem is asked, and what it says of each failure. Python
alone; nothing here reaches either service. Every answer here is HAND-WRITTEN in the shapes SPARQL 1.1 Query Results
JSON and PUG REST give, with hand-set values - Nikkaji numbers, ids, names and SMILES chosen for the test, not fetched:
no answer of either service is part of this repository."""

import http.server
import importlib.util
import json
import os
import pathlib
import subprocess
import sys
import threading
import time
import unittest
import urllib.parse
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
WORKER = ROOT / "plugins/nikkaji/worker.py"
spec = importlib.util.spec_from_file_location("nikkaji_worker", WORKER)
worker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(worker)

SPARQL = "application/sparql-results+json"
JSON = "application/json"

#: (hand-set: a Japanese name, in katakana, its English one, and a SMILES; and a second entry's)
JA = "テストアミン"
EN = "Testamine"
SMILES = "CCN"
OTHER = "CCCN"


def lit(value, lang=None):
    d = {"type": "literal", "value": value}
    if lang is not None:
        d["xml:lang"] = lang
    return d


def entry_id(n):
    return f"http://stirdf.jst.go.jp/id/{n}"


def row(num, n, label=JA, smiles=None, en=None):
    """One hand-written binding: an entry's number, its own id, the name matched, and its SMILES and English name where
    given."""
    b = {"num": lit(num), "n": {"type": "uri", "value": entry_id(n)}, "label": lit(label, "ja")}
    if smiles is not None:
        b["smiles"] = lit(smiles)
    if en is not None:
        b["en"] = lit(en, "en")
    return b


def rows(*bindings):
    return {"head": {"vars": ["num", "n", "label", "smiles", "en"]}, "results": {"bindings": list(bindings)}}


#: (hand-set: one entry, with its structure)
ONE = rows(row("J1.001A", 101, smiles=SMILES, en=EN))
#: (hand-set: one entry with no structure, only its English name)
BARE = rows(row("J1.002B", 102, en=EN))


def properties(*compounds):
    """A hand-written PUG REST property table: each (CID, title, SMILES)."""
    return {"PropertyTable": {"Properties": [{"CID": c, "SMILES": s, "Title": t} for c, t, s in compounds]}}


NOT_FOUND = {"Fault": {"Code": "PUGREST.NotFound", "Message": "No CID found"}}


class StandIn:
    """A stand-in for a service on 127.0.0.1: answers given in turn, each (status, content type, body), and every
    request it is sent, as sent."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.seen = []
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def _any(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                outer.seen.append({"method": self.command, "path": self.path, "headers": self.headers, "body": body})
                status, kind, data = outer.answers.pop(0) if outer.answers else (500, SPARQL, b"{}")
                if callable(data):
                    data(self)
                    return
                raw = data if isinstance(data, bytes) else json.dumps(data).encode("utf-8")
                self.send_response(status)
                if kind:
                    self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(raw)

            do_GET = do_POST = _any

            def log_message(self, *a):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def answer(status, data, kind=SPARQL):
    return (status, kind, data)


def sent_query(seen):
    return urllib.parse.parse_qs(seen["body"].decode("ascii"))["query"][0]


class Base(unittest.TestCase):
    def setUp(self):
        # (the stand-ins are on this computer: no proxy of this one's environment between)
        for k in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "all_proxy", "ALL_PROXY"):
            self._env(k)
        self._env("no_proxy", "*")
        self.slept = []

    def _env(self, k, v=None):
        old = os.environ.get(k)
        self.addCleanup(lambda: os.environ.__setitem__(k, old) if old is not None else os.environ.pop(k, None))
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v

    def stand_in(self, *answers):
        s = StandIn(*answers)
        self.addCleanup(s.close)
        return s

    def worker_for(self, s, p=None):
        sleep = self.slept.append
        p = p or self.stand_in()
        return worker.Worker(worker.Service(s.base, sleep=sleep), worker.pubchem(p.base, sleep=sleep))

    def look(self, s, name=JA, most=8, p=None, w=None):
        return (w or self.worker_for(s, p)).find_name({"name": name, "most": most})


class Request(Base):
    def test_the_name_goes_in_the_body_of_one_post_and_no_header_says_who_asks(self):
        s = self.stand_in(answer(200, ONE))
        p = self.stand_in()
        self.look(s, p=p)
        (seen,) = s.seen
        self.assertEqual((seen["method"], seen["path"]), ("POST", "/primary/sparql"))
        self.assertEqual(sent_query(seen), worker.query_of([JA]))
        self.assertNotIn(urllib.parse.quote(JA), seen["path"])
        sent = {k.lower(): v for k, v in seen["headers"].items()}
        self.assertEqual(sent["user-agent"], f"Python-urllib/{urllib.request.__version__}")
        self.assertEqual(sent["accept"], SPARQL)
        self.assertEqual(set(sent) - {"host", "content-length", "connection", "accept-encoding"},
                         {"user-agent", "accept", "content-type"})
        self.assertEqual(p.seen, [])

    def test_the_query_matches_the_japanese_name_exactly_and_joins_the_core_graph_to_the_smiles_graph(self):
        q = worker.query_of([JA])
        self.assertIn(f'VALUES ?label {{ "{JA}"@ja }}', q)
        self.assertIn("GRAPH <http://rdfportal.org/dataset/nikkaji/core>", q)
        self.assertIn("GRAPH <http://rdfportal.org/dataset/nikkaji/smiles>", q)
        self.assertIn("sio:CHEMINF_000007", q)
        self.assertNotIn("CONTAINS", q.upper())
        self.assertNotIn("REGEX", q.upper())

    def test_a_name_is_also_looked_up_in_its_compatibility_form_each_form_once(self):
        self.assertEqual(worker.forms_of(" ﾃｽﾄｱﾐﾝ "), ["ﾃｽﾄｱﾐﾝ", JA])
        self.assertEqual(worker.forms_of("ＬーテストＢ"), ["ＬーテストＢ", "LーテストB"])
        self.assertEqual(worker.forms_of(JA), [JA])
        s = self.stand_in(answer(200, ONE))
        self.look(s, name="ﾃｽﾄｱﾐﾝ")
        self.assertIn(f'"ﾃｽﾄｱﾐﾝ"@ja "{JA}"@ja', sent_query(s.seen[0]))

    def test_a_quote_or_backslash_in_a_name_stays_in_its_literal(self):
        self.assertEqual(worker.literal_of('テ"ス\\ト'), '"テ\\"ス\\\\ト"@ja')

    def test_what_is_asked_is_checked_before_anything_goes_out(self):
        s = self.stand_in()
        w = self.worker_for(s)
        for req in ({"name": "", "most": 8}, {"name": "   ", "most": 8}, {"name": 5, "most": 8},
                    {"name": "テ" * 301, "most": 8}, {"name": "テ\x00スト", "most": 8}, {"name": JA, "most": 0},
                    {"name": JA, "most": 101}, {"name": JA, "most": True}, {"name": JA}):
            with self.assertRaises(ValueError, msg=req):
                w.find_name(req)
        self.assertEqual(s.seen, [])

    def test_the_hosts_and_the_names_it_takes_are_the_manifest_s(self):
        manifest = json.loads((ROOT / "plugins/nikkaji/manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["roles"], [{"role": "names", "hosts": [worker.HOST, worker.PUBCHEM_HOST],
                                              "accepts": {"characters": ["kana", "kanji"],
                                                          "alongside": ["latin", "greek", "digits"]}}])
        self.assertEqual(worker.BASE_URL, "https://rdfportal.org")
        self.assertEqual(worker.PUBCHEM_URL, "https://pubchem.ncbi.nlm.nih.gov")


class Found(Base):
    def test_one_entry_its_structure_alone_with_its_number_its_page_and_the_name_matched(self):
        s = self.stand_in(answer(200, ONE))
        page = ("https://rdfportal.org/primary/sparql?query=DESCRIBE%20%3Chttp%3A%2F%2Fstirdf.jst.go.jp%2Fid%2F101%3E")
        self.assertEqual(self.look(s), {"found": [{"id": "J1.001A", "page": page, "title": JA, "smiles": SMILES}],
                                        "more": 0})

    def test_several_entries_fewer_groups_first_then_group_by_group_as_numbers(self):
        s = self.stand_in(answer(200, rows(row("J2.246.037D", 3, smiles="C"), row("J9.168E", 2, smiles="CC"),
                                           row("J2.300K", 1, smiles="CCC"), row("J10.001A", 4, smiles="CCCC"))))
        self.assertEqual([r["id"] for r in self.look(s)["found"]], ["J2.300K", "J9.168E", "J10.001A", "J2.246.037D"])

    def test_the_first_most_and_how_many_more(self):
        s = self.stand_in(answer(200, rows(*[row(f"J1.00{i}A", i, smiles="C" * i) for i in range(1, 6)])))
        got = self.look(s, most=2)
        self.assertEqual(([r["id"] for r in got["found"]], got["more"]), (["J1.001A", "J1.002A"], 3))

    def test_an_entry_given_in_several_rows_is_given_once(self):
        s = self.stand_in(answer(200, rows(row("J1.001A", 101, smiles=SMILES, en=EN),
                                           row("J1.001A", 101, smiles=SMILES, en="Testamine base"))))
        self.assertEqual(len(self.look(s)["found"]), 1)

    def test_none_where_no_entry_has_the_name(self):
        s = self.stand_in(answer(200, rows()))
        p = self.stand_in()
        self.assertEqual(self.look(s, p=p), {"none": True})
        self.assertEqual(p.seen, [])

    def test_the_same_name_asked_again_does_not_go_out_again_an_error_is_not_kept(self):
        s = self.stand_in(answer(500, b"{}"), answer(200, ONE))
        w = self.worker_for(s)
        self.assertIn("error", self.look(s, w=w))
        self.assertEqual(self.look(s, w=w)["found"][0]["id"], "J1.001A")
        self.look(s, w=w)
        self.assertEqual(len(s.seen), 2)


class AtPubChem(Base):
    def test_an_entry_with_no_structure_its_english_name_goes_to_pubchem_whose_structure_is_said_to_be_pubchem_s(self):
        s = self.stand_in(answer(200, BARE))
        p = self.stand_in(answer(200, properties((501, "Testamine (PubChem)", "CCNC")), JSON))
        self.assertEqual(self.look(s, p=p), {"found": [{
            "id": "J1.002B / PubChem CID 501", "page": "https://pubchem.ncbi.nlm.nih.gov/compound/501",
            "title": "Testamine (PubChem)", "smiles": "CCNC"}], "more": 0})
        (seen,) = p.seen
        self.assertEqual((seen["method"], seen["path"]), ("POST", worker.PUBCHEM_PATH))
        self.assertEqual(urllib.parse.parse_qs(seen["body"].decode("ascii")), {"name": [EN]})
        sent = {k.lower(): v for k, v in seen["headers"].items()}
        self.assertEqual(sent["user-agent"], f"Python-urllib/{urllib.request.__version__}")
        self.assertEqual(set(sent) - {"host", "content-length", "connection", "accept-encoding"},
                         {"user-agent", "accept", "content-type"})

    def test_an_entry_with_a_structure_never_goes_to_pubchem(self):
        s = self.stand_in(answer(200, rows(row("J1.001A", 101, smiles=SMILES, en=EN), row("J1.002B", 102, en=EN))))
        p = self.stand_in(answer(200, properties((501, "Testamine", "CCNC")), JSON))
        self.assertEqual([r["id"] for r in self.look(s, p=p)["found"]], ["J1.001A", "J1.002B / PubChem CID 501"])
        self.assertEqual(len(p.seen), 1)

    def test_nothing_goes_to_pubchem_with_no_english_name_or_one_with_markup(self):
        s = self.stand_in(answer(200, rows(row("J1.002B", 102), row("J1.003C", 103, en="rel-(2R<sup>*</sup>)-Testane"))))
        p = self.stand_in()
        self.assertEqual(self.look(s, p=p), {"none": True})
        self.assertEqual(p.seen, [])

    def test_pubchem_holding_none_is_none_for_that_entry(self):
        s = self.stand_in(answer(200, BARE))
        p = self.stand_in(answer(404, NOT_FOUND, JSON))
        self.assertEqual(self.look(s, p=p), {"none": True})

    def test_pubchem_failing_is_said_where_nothing_else_is_found_and_left_out_where_something_is(self):
        s = self.stand_in(answer(200, BARE))
        p = self.stand_in(answer(503, b"", "text/html"), answer(503, b"", "text/html"))
        self.assertEqual(self.look(s, p=p), {"error": "PubChem could not be reached"})
        s = self.stand_in(answer(200, rows(row("J1.001A", 101, smiles=SMILES), row("J1.002B", 102, en=EN))))
        p = self.stand_in(answer(400, {}, JSON))
        self.assertEqual([r["id"] for r in self.look(s, p=p)["found"]], ["J1.001A"])

    def test_at_most_three_entries_go_to_pubchem_in_one_lookup(self):
        s = self.stand_in(answer(200, rows(*[row(f"J1.00{i}A", i, en=f"Testane {i}") for i in range(1, 6)])))
        p = self.stand_in(*[answer(200, properties((500 + i, f"Testane {i}", "C" * i)), JSON) for i in range(1, 6)])
        self.assertEqual(len(self.look(s, p=p)["found"]), worker.PUBCHEM_MOST)
        self.assertEqual(len(p.seen), 3)
        # (one after another, each at least 0.2 s after the one before: PubChem's 5 a second)
        self.assertEqual(len([w for w in self.slept if 0 < w <= worker.PUBCHEM_SPACING]), 2)

    def test_pubchem_s_answers_of_another_shape_are_refused_whole(self):
        for status, data in ((200, {}), (200, {"PropertyTable": {"Properties": []}}),
                             (200, properties((0, "T", "C"))), (200, properties((5, "", "C"))),
                             (200, properties((5, "T", "C" * 4001))), (404, {"Fault": {"Code": "PUGREST.BadRequest"}})):
            s = self.stand_in(answer(200, BARE))
            p = self.stand_in(answer(status, data, JSON))
            self.assertEqual(self.look(s, p=p), {"error": worker.not_read(status, "PubChem")}, data)


class Failures(Base):
    def test_a_502_asked_once_more_after_a_short_wait_then_answered(self):
        s = self.stand_in(answer(502, b"<html>Bad Gateway</html>", "text/html"), answer(200, ONE))
        self.assertEqual(self.look(s)["found"][0]["id"], "J1.001A")
        self.assertEqual(self.slept, [worker.RETRY_WAIT])
        self.assertEqual(len(s.seen), 2)
        self.assertEqual(s.seen[0]["body"], s.seen[1]["body"])

    def test_a_gateway_s_fault_twice_is_not_reached_in_plain_words(self):
        for status in (502, 503, 504):
            s = self.stand_in(answer(status, b"", "text/html"), answer(status, b"", "text/html"))
            self.slept = []
            self.assertEqual(self.look(s), {"error": "Nikkaji could not be reached"})
            self.assertEqual((len(s.seen), self.slept), (2, [worker.RETRY_WAIT]))

    def test_another_status_in_words_and_not_asked_again(self):
        for status in (400, 404, 500):
            s = self.stand_in(answer(status, b"{}"))
            self.assertEqual(self.look(s), {"error": f"Nikkaji answered what this plugin does not read (HTTP {status})"})
            self.assertEqual(len(s.seen), 1)

    def test_an_html_page_is_never_read_as_json(self):
        s = self.stand_in(answer(200, ONE, "text/html"))
        self.assertEqual(self.look(s), {"error": worker.not_read(200)})

    def test_an_answer_over_one_mebibyte_is_refused(self):
        s = self.stand_in(answer(200, b" " * (worker.MOST_READ + 10) + json.dumps(ONE).encode()))
        self.assertEqual(self.look(s), {"error": worker.not_read(200)})

    def test_malformed_answers_are_refused_whole_never_filled_in(self):
        good = row("J1.001A", 101, smiles=SMILES)
        bad = [
            b"{not json",
            b"\xff\xfe",
            [],
            {"head": {}},
            {"results": {"bindings": {}}},
            rows({**good, "num": lit("J10135")}),
            rows({**good, "num": {"type": "uri", "value": "J1.001A"}}),
            rows({**good, "n": lit(entry_id(101))}),
            rows({**good, "n": {"type": "uri", "value": "http://example.org/id/101"}}),
            rows({k: v for k, v in good.items() if k != "label"}),
            rows({**good, "smiles": {"type": "uri", "value": "http://example.org/s"}}),
            rows({**good, "smiles": lit(" CCN")}),
            rows({**good, "smiles": lit("C" * 4001)}),
            rows(good, "a row"),
        ]
        for data in bad:
            s = self.stand_in(answer(200, data))
            self.assertEqual(self.look(s), {"error": worker.not_read(200)}, data)

    def test_no_answer_in_time(self):
        def never(handler):
            time.sleep(1.0)
        s = self.stand_in(answer(200, never))
        old = worker.TIMEOUT
        worker.TIMEOUT = 0.3
        self.addCleanup(setattr, worker, "TIMEOUT", old)
        self.assertEqual(self.look(s), {"error": "Nikkaji did not answer in time"})

    def test_a_refused_connection_is_not_reached(self):
        s = StandIn()
        s.close()
        self.assertEqual(self.look(s), {"error": "Nikkaji could not be reached"})

    def test_a_redirect_is_not_followed(self):
        def elsewhere(handler):
            handler.send_response(302)
            handler.send_header("Location", "http://127.0.0.1:9/elsewhere")
            handler.send_header("Content-Length", "0")
            handler.end_headers()
        s = self.stand_in(answer(200, elsewhere))
        self.assertEqual(self.look(s), {"error": worker.not_read(302)})
        self.assertEqual(len(s.seen), 1)


class Lines(Base):
    def test_the_worker_says_it_is_ready_and_answers_each_line(self):
        s = self.stand_in(answer(200, ONE), answer(200, BARE))
        p = self.stand_in(answer(200, properties((501, "Testamine", "CCNC")), JSON))
        lines = "\n".join([json.dumps({"id": 1, "op": "find_name", "name": JA, "most": 8}),
                           json.dumps({"id": 2, "op": "find_name", "name": "テストアミン塩", "most": 8}),
                           json.dumps({"id": 3, "op": "names_by_key", "key": "x"}), "not json"]) + "\n"
        out = subprocess.run([sys.executable, "-I", str(WORKER), "--base", s.base, "--pubchem", p.base], input=lines,
                             capture_output=True, text=True, timeout=30, env={**os.environ, "no_proxy": "*"})
        said = [json.loads(line) for line in out.stdout.splitlines()]
        self.assertEqual(said[0], {"event": "ready", "version": worker.VERSION})
        self.assertEqual(said[1]["result"]["found"][0]["smiles"], SMILES)
        self.assertEqual(said[2]["result"]["found"][0]["id"], "J1.002B / PubChem CID 501")
        self.assertEqual(said[3], {"id": 3, "ok": False, "error": "Not something this plugin does: names_by_key"})
        self.assertEqual(said[4], {"ok": False, "error": "Not a request"})


if __name__ == "__main__":
    unittest.main()
