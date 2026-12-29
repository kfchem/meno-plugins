"""Tests for the CDX plugin (plugins/cdx): files written here by hand from the format's published specification, with
made-up content, and what each must become, worked out by hand. No program wrote any of them. Python alone.

Every drawing is held to Meno's own table of what a drawing may hold: tests/drawing-contract.json, a copy of
src/lib/io/testdata/drawingContract.json in Meno.
"""

import ast
import importlib.util
import json
import math
import pathlib
import re
import subprocess
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
FOLDER = ROOT / "plugins/cdx"
CONTRACT = json.loads((ROOT / "tests/drawing-contract.json").read_text(encoding="utf-8"))

# (a plugin's folder holds no cache: tests/test_layout.py)
sys.dont_write_bytecode = True
sys.path.insert(0, str(FOLDER))
try:
    spec = importlib.util.spec_from_file_location("reader_cdx", FOLDER / "worker.py")
    worker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(worker)
    import tables
    import to_record
finally:
    sys.path.remove(str(FOLDER))

HEAD = '<?xml version="1.0" encoding="UTF-8" ?>\n<!DOCTYPE CDXML SYSTEM "none.dtd" >\n'


def paper(inside, document="", before=""):
    return f"{HEAD}<CDXML {document}>{before}<page id=\"900\">{inside}</page></CDXML>"


def answer(text):
    return worker.answer(json.dumps({"id": 1, "op": "read", "kind": "cdxml", "name": "a.cdxml", "text": text}))


def fits(spec, v):
    """Whether `v` is what the contract's table says, ids aside."""
    kind = spec["is"]
    if kind in ("id", "atom", "bond", "place"):
        return type(v) is int and v >= (0 if kind == "place" else 1)
    if kind in ("number", "integer"):
        return type(v) in ((int,) if kind == "integer" else (int, float)) and spec["least"] <= v <= spec["most"]
    if kind == "text":
        return isinstance(v, str) and bool(v.strip()) and len(v) <= spec["most"] and (spec.get("lines") or "\n" not in v)
    if kind == "typeface":
        return isinstance(v, str) and 0 < len(v) <= 120
    if kind == "colour":
        return bool(re.fullmatch("#[0-9a-f]{6}", v))
    if kind == "true":
        return v is True
    if kind == "boolean":
        return isinstance(v, bool)
    if kind == "one-of":
        return v in spec["of"]
    if kind == "either":
        return any(fits(s, v) for s in spec["of"])
    if kind == "list":
        return spec.get("least", 0) <= len(v) <= spec["most"] and all(fits(spec["of"], x) for x in v)
    if kind == "by":
        return fits(spec["of"][v[spec["by"]]], v)
    must, may = spec["must"], spec.get("may", {})
    return set(must) <= set(v) <= set(must) | set(may) and all(fits(must.get(k) or may[k], x) for k, x in v.items())


class Reading(unittest.TestCase):
    def read(self, inside, document="", before=""):
        return self.taken(paper(inside, document, before))

    def taken(self, text):
        return self.holds(answer(text))

    def holds(self, a):
        """The drawing of an answer and what it does not carry, each held to Meno's table."""
        self.assertTrue(a["ok"], a)
        d = a["result"]["drawing"]
        self.assertEqual((d["format"], d["version"]), (CONTRACT["format"], CONTRACT["form"]))
        for name, field in CONTRACT["fields"].items():
            things = d.get(name, [])
            self.assertEqual(len({t["id"] for t in things}), len(things))
            for thing in things:
                self.assertTrue(fits(field, thing), f"{name}: {thing}")
        self.assertLessEqual(len(d.get("pictures", [])), CONTRACT["pictures"]["limits"]["count"])
        for p in d.get("pictures", []):
            self.assertTrue(fits(CONTRACT["pictures"]["fields"], p), p)
        for c in d.get("captions", []):
            # (one place of the two, whole)
            self.assertIn({"x", "y", "start"} & set(c), ({"x", "y"}, {"start"}), c)
        for a_ in (*d["atoms"], *(inner for t in d["atoms"] for inner in t.get("abbrev", {}).get("atoms", ()))):
            # (the numbers of an R atom and its element are given together)
            self.assertEqual("rgroups" in a_, a_["el"] == "R#", a_)
        atoms = {t["id"] for t in d["atoms"]}
        for b in d["bonds"]:
            self.assertLessEqual({b["a"], b["b"]}, atoms)
        for n in a["result"]["notCarried"]:
            self.assertLessEqual(len(n["what"]), 60)
            self.assertIn(n["how"], ("left-out", "nearly", "damaged"))
            self.assertEqual("as" in n, n["how"] == "nearly", n)
        return d, a["result"]["notCarried"]

    def said(self, notes, what):
        return next((n for n in notes if n["what"] == what), None)

    def pair(self, bond="", document="", first="", second=""):
        """Two atoms 20 points apart, the second to the right, and the bond between them."""
        d, n = self.read(f'<fragment id="1"><n id="2" p="100 100" {first}/><n id="3" p="120 100" {second}/><b id="4" B="2" E="3" {bond}/></fragment>', document or 'BondLength="20"')
        return d, n


class Protocol(Reading):
    def test_it_runs_as_meno_runs_it(self):
        lines = [json.dumps({"id": 5, "op": "read", "kind": "cdxml", "text": paper('<t id="1" p="10 10"><s>Xx</s></t>')}), json.dumps({"id": 6, "op": "ping"})]
        out = subprocess.run([sys.executable, "-B", str(FOLDER / "worker.py")], input="\n".join(lines), capture_output=True, text=True, check=True).stdout.splitlines()
        ready, first, second = map(json.loads, out)
        self.assertEqual(ready["event"], "ready")
        self.assertEqual((first["id"], first["ok"]), (5, True))
        self.assertEqual((second["id"], second["ok"]), (6, False))

    def test_probe_tells_the_kind_by_its_first_element(self):
        def yes(head):
            return worker.answer(json.dumps({"id": 1, "op": "probe", "head": head}))["result"]["yes"]

        self.assertTrue(yes("<CDXML><page"))
        self.assertTrue(yes("\ufeff" + HEAD + '<CDXML BondLength="2">'))
        self.assertFalse(yes("<svg><CDXML/></svg>"))
        self.assertFalse(yes("CDXML"))
        self.assertFalse(yes(""))

    def test_the_tables_hold_every_object_and_property_listed(self):
        # (38 objects, three of them with no tag; 263 properties, four of which the XML form does not have)
        self.assertEqual((len(tables.OBJECTS), sum(len(r.tags) for r in tables.OBJECTS.values())), (38, 35))
        self.assertEqual(sum(len(r.tags) for r in tables.PROPERTIES.values()), 263 - 4)
        self.assertEqual(tables.symbol(1), "H")
        self.assertEqual(tables.symbol(118), "Og")
        for table in (tables.OBJECTS, tables.PROPERTIES):
            for name, row in table.items():
                self.assertLessEqual(len(row.said or ""), 60, name)


class Counts(Reading):
    """What is not carried is said for its count."""

    def test_no_phrase_is_without_its_words_for_one(self):
        said = {row.said for table in (tables.OBJECTS, tables.PROPERTIES) for row in table.values() if row.said}
        said |= {words for _, near in to_record.DISPLAYS.values() if near for words in near}
        said |= {words for words in (*to_record.BRACKET_USES.values(), to_record.POLYMER) if words}
        # (and those written in the walk itself: in a call of `say`, as `near`, and in a loop's list of them)
        made = []

        def take(node):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                said.add(node.value)
            elif isinstance(node, ast.JoinedStr):
                made.append(ast.unparse(node))
            elif isinstance(node, ast.Tuple):
                for part in node.elts:
                    take(part)
            elif isinstance(node, ast.Subscript) and isinstance(node.value, ast.Dict):
                for part in node.value.values:
                    take(part)
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get":
                for part in node.func.value.values:
                    take(part)
                take(node.args[1])

        for node in ast.walk(ast.parse((FOLDER / "to_record.py").read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and getattr(node.func, "attr", getattr(node.func, "id", None)) in ("say", "put"):
                for part in (*node.args[:1], *(k.value for k in node.keywords if k.arg == "as_")):
                    take(part)
            elif isinstance(node, ast.Assign) and ast.unparse(node.targets[0]) == "near" and isinstance(node.value, ast.Tuple):
                take(node.value)
            elif isinstance(node, ast.For) and "what" in ast.unparse(node.target) and isinstance(node.iter, ast.Tuple):
                for row in node.iter.elts:
                    take(row.elts[1])
        # (the phrases made of a part: each is listed here for each part there is)
        self.assertEqual(sorted(made), sorted(["f'{key}s out of range'", "f'bonds of order {order}'", "f'rest of the file, from {self.file.broken}'"]))
        said |= {f"{key}s out of range" for key in ("charge", "isotope")}
        said |= {f"bonds of order {n}" for n in tables.BOND_ORDERS - set("1234") - {"1.5", "dative", "ionic", "hydrogen", "threecenter"}}
        said |= {"things", "properties"}
        self.assertEqual(said - set(tables.ONE), set())
        self.assertEqual(set(tables.ONE) - said, set())
        for many, one in tables.ONE.items():
            self.assertLessEqual(max(len(many), len(one)), 60, many)

    def told(self, inside):
        """What is said of a drawing that holds `inside` beside some words: each entry's words, count and `as`."""
        notes = self.read(f'<t id="90" p="10 10" BoundingBox="0 0 20 10"><s>Xx</s></t>{inside}')[1]
        return [(n["what"], n["count"], n.get("as")) for n in notes]

    def test_one_and_two(self):
        oval = '<graphic id="{}" GraphicType="Oval" BoundingBox="0 0 20 0"/>'
        atom = '<fragment><n p="{} 0" NumHydrogens="21"/></fragment>'
        bond = '<fragment><n id="{0}1" p="{0}0 0"/><n id="{0}2" p="{0}0 20"/><b B="{0}1" E="{0}2" Order="ionic"/></fragment>'
        words = '<t id="{}" p="10 10" Justification="Center"><s>Xx</s></t>'
        for inside, many, single in (
            (oval, ("ovals whose shorter axis the file does not give", None), ("oval whose shorter axis the file does not give", None)),
            (atom, ("hydrogen counts set on atoms", None), ("hydrogen count set on an atom", None)),
            (bond, ("ionic bonds", "single bonds"), ("ionic bond", "a single bond")),
            (words, ("words whose box the file does not give", "words at about their place"), ("piece of text whose box the file does not give", "words at about their place")),
            ('<spectrum id="{}"/>', ("spectra", None), ("spectrum", None)),
            ('<fragment><n p="{} 0" AtomNumber="1"/></fragment>', ("atom numbers", None), ("atom number", None)),
        ):
            with self.subTest(single[0]):
                self.assertEqual(self.told(inside.format(1)), [(single[0], 1, single[1])])
                self.assertEqual(self.told(inside.format(1) + inside.format(2)), [(many[0], 2, many[1])])


class Structures(Reading):
    def test_places_run_up_the_page_and_the_usual_bond_is_1_8(self):
        # (a chain of five bonds, each 20 points long: along, down, along, up, along)
        points = [(0, 0), (20, 0), (20, 20), (40, 20), (40, 0), (60, 0)]
        nodes = "".join(f'<n id="{i + 1}" p="{x} {y}"/>' for i, (x, y) in enumerate(points))
        bonds = "".join(f'<b id="{i + 11}" B="{i + 1}" E="{i + 2}"/>' for i in range(5))
        d, notes = self.read(f'<fragment id="50">{nodes}{bonds}</fragment>', 'BondLength="14.4"')
        self.assertEqual(d["bondPt"], 20)
        self.assertEqual([(a["x"], a["y"]) for a in d["atoms"]], [(-2.7, 0.9), (-0.9, 0.9), (-0.9, -0.9), (0.9, -0.9), (0.9, 0.9), (2.7, 0.9)])
        self.assertEqual({a["el"] for a in d["atoms"]}, {"C"})
        self.assertEqual([(b["a"], b["b"], b["order"]) for b in d["bonds"]], [(i, i + 1, 1) for i in range(1, 6)])
        self.assertEqual(notes, [])

    def test_the_scale_is_the_document_s_where_bonds_are_few_and_the_usual_one_where_it_says_none(self):
        self.assertEqual(self.pair()[0]["bondPt"], 20)
        self.assertEqual(self.pair(document="LabelSize='10'")[0]["bondPt"], 14.4)

    def test_what_an_atom_is(self):
        d, notes = self.pair(first='Element="7" Charge="1" Isotope="15"', second='Element="8" Radical="Doublet"')
        a, b = d["atoms"]
        self.assertEqual((a["el"], a["charge"], a["isotope"]), ("N", 1, 15))
        self.assertEqual((b["el"], b["radical"]), ("O", "doublet"))
        self.assertEqual(notes, [])
        d, notes = self.pair(first='Element="8.0" NumHydrogens="0"')
        self.assertEqual((d["atoms"][0]["el"], d["atoms"][0]["hydrogens"], notes), ("O", 0, []))

    def test_a_list_of_elements(self):
        d, _ = self.pair(first='NodeType="ElementList" ElementList="NOT 9 17"')
        self.assertEqual((d["atoms"][0]["el"], d["atoms"][0]["list"]), ("L", {"not": True, "symbols": ["F", "Cl"]}))

    def labelled(self, node, runs, document=""):
        return self.read(f'<fragment id="1"><n id="2" p="10 10" {node}><t id="3" p="8 12">{runs}</t></n></fragment>', document)

    def test_a_label_is_the_words_as_drawn(self):
        d, notes = self.labelled('NodeType="Nickname"', '<s face="96">OXx</s><s face="96">2</s>')
        self.assertEqual(d["atoms"][0]["el"], "OXx2")
        self.assertEqual(notes, [])
        self.assertNotIn("captions", d)

    def test_a_label_wins_over_the_properties_and_what_they_say_besides_is_said(self):
        d, notes = self.labelled('Element="7" Charge="1"', "<s>NH3+</s>")
        self.assertEqual((d["atoms"][0]["el"], notes), ("NH3+", []))
        d, notes = self.labelled('Element="7" Charge="1" Isotope="15" Radical="Doublet"', "<s>N</s>")
        self.assertNotIn("charge", d["atoms"][0])
        self.assertEqual({n["what"] for n in notes}, {f"{w} the label does not show" for w in ("charge", "isotope", "radical")})

    def test_a_label_s_colour_and_weight(self):
        table = '<colortable><color r="1" g="1" b="1"/><color r="0" g="0" b="0"/><color r="1" g="0" b="0"/></colortable>'
        text = '<fragment id="1"><n id="2" p="10 10"><t id="3">{}</t></n></fragment>'
        d, notes = self.read(text.format('<s color="4" face="1">Xx</s>'), before=table)
        self.assertEqual((d["atoms"][0]["color"], d["atoms"][0]["weight"], notes), ("#ff0000", "bold", []))
        d, notes = self.read(text.format('<s color="4">X</s><s color="3">x</s>'), before=table)
        self.assertNotIn("color", d["atoms"][0])
        self.assertEqual(self.said(notes, "label in several colours or weights")["how"], "nearly")

    def test_a_structure_behind_a_label_is_said_and_not_drawn(self):
        d, notes = self.read('<fragment id="1"><n id="2" p="1 1" NodeType="Fragment"><t id="5"><s>Xy</s></t><fragment id="3"><n id="4" p="1 1"/></fragment></n></fragment>')
        self.assertEqual([a["el"] for a in d["atoms"]], ["Xy"])
        self.assertEqual(self.said(notes, "structure behind an abbreviation")["count"], 1)

    # an atom, 20 points to its right a label, and behind that an oxygen in the label's place with a carbon beyond it
    INNER = '<n id="11" p="120 100" Element="8"/><n id="12" p="140 100"/><n id="13" p="100 100" NodeType="ExternalConnectionPoint"/><b id="14" B="13" E="11"/><b id="15" B="11" E="12"/>'

    def behind(self, inner=INNER, outer="", node='NodeType="Fragment"', fragment="", label="<t><s>Xy</s></t>"):
        return self.read(
            f'<fragment id="1"><n id="2" p="100 100"/><n id="3" p="120 100" {node}>{label}<fragment id="10" {fragment}>{inner}</fragment></n>'
            f'<b id="4" B="2" E="3"/>{outer}</fragment>', 'BondLength="20"',
        )

    def test_a_structure_behind_a_label_goes_with_it(self):
        for kind in ("Fragment", "Nickname"):
            d, notes = self.behind(node=f'NodeType="{kind}"')
            self.assertEqual((notes, len(d["atoms"]), len(d["bonds"])), ([], 2, 1))
            # (each atom from the label, the usual bond 1.8 long; and the bond out of the label goes to the left)
            self.assertEqual(d["atoms"][1]["el"], "Xy")
            self.assertEqual(d["atoms"][1]["abbrev"], {
                "atoms": [{"el": "O", "x": 0, "y": 0}, {"el": "C", "x": 1.8, "y": 0}],
                "bonds": [{"a1": 0, "a2": 1, "order": 1}],
                "attach": [0],
                "toward": {"x": -1.8, "y": 0},
            })

    def test_what_the_atoms_and_bonds_behind_a_label_are(self):
        inner = (
            '<n id="11" p="120 100" Element="7" Charge="1" NumHydrogens="1"/><n id="12" p="120 80" Isotope="13" Radical="Doublet" color="0"/><n id="16" p="120 60"><t><s>Zz</s></t></n>'
            '<n id="13" p="100 100" NodeType="ExternalConnectionPoint"/><b id="14" B="13" E="11"/><b id="15" B="12" E="11" Display="WedgeEnd"/><b id="17" B="12" E="16" Order="2" DoublePosition="Left"/>'
        )
        d, notes = self.behind(inner)
        held = d["atoms"][1]["abbrev"]
        self.assertEqual(held["atoms"], [{"el": "N", "charge": 1, "hydrogens": 1, "x": 0, "y": 0}, {"el": "C", "isotope": 13, "radical": "doublet", "x": 0, "y": 1.8}, {"el": "Zz", "x": 0, "y": 3.6}])
        self.assertEqual(held["bonds"], [{"a1": 1, "a2": 0, "order": 1, "stereo": "up", "narrow": 0}, {"a1": 1, "a2": 2, "order": 2}])
        self.assertEqual(notes, [])
        # (what is said of them is said on the label)
        _, notes = self.behind(self.INNER.replace('Element="8"', 'Element="8" HDot="yes"').replace('B="11"', 'B="11" Display="Hash"'))
        self.assertEqual(notes, [
            {"what": "wedged hydrogen shown as a dot", "count": 1, "how": "left-out", "on": {"atoms": [2]}},
            {"what": "hashed bond behind a label", "count": 1, "how": "nearly", "as": "a plain bond", "on": {"atoms": [2]}},
        ])

    # two bonds to a label, and two ways out of what stands behind it: 21 from its carbon, 22 from its oxygen
    TWO = (
        '<n id="11" p="110 100"/><n id="12" p="130 100" Element="8"/><n id="21" p="90 100" NodeType="ExternalConnectionPoint"/><n id="22" p="150 100" NodeType="ExternalConnectionPoint"/>'
        '<b id="14" B="21" E="11"/><b id="15" B="11" E="12"/><b id="16" B="12" E="22"/>'
    )
    SECOND = '<n id="5" p="140 100"/><b id="6" B="3" E="5"/>'

    def test_several_ways_out_go_by_the_two_orders_the_file_gives(self):
        for bonds, ways, attach in (("4 6", "21 22", [0, 1]), ("6 4", "21 22", [1, 0]), ("4 6", "22 21", [1, 0])):
            d, notes = self.behind(self.TWO, self.SECOND, f'NodeType="Fragment" BondOrdering="{bonds}"', f'ConnectionOrder="{ways}"')
            self.assertEqual((notes, d["atoms"][1]["abbrev"]["attach"]), ([], attach))
        # (from one atom, no order is asked for)
        both = self.TWO.replace('B="12" E="22"', 'B="11" E="22"')
        self.assertEqual(self.behind(both, self.SECOND)[0]["atoms"][1]["abbrev"]["attach"], [0, 0])

    def test_a_label_in_a_structure_behind_one_is_what_stands_behind_it(self):
        deeper = (
            '<n id="12" p="140 100" NodeType="Nickname"><t><s>Zz</s></t><fragment id="30"><n id="31" p="140 100" Element="16"/><n id="32" p="140 80" Element="9"/>'
            '<n id="33" p="120 100" NodeType="ExternalConnectionPoint"/><b id="34" B="31" E="33"/><b id="35" B="31" E="32" Display="WedgeBegin"/></fragment></n>'
        )
        d, notes = self.behind(self.INNER.replace('<n id="12" p="140 100"/>', deeper))
        held = d["atoms"][1]["abbrev"]
        self.assertEqual([(a["el"], a["x"], a["y"]) for a in held["atoms"]], [("O", 0, 0), ("S", 1.8, 0), ("F", 1.8, 1.8)])
        self.assertEqual(held["bonds"], [{"a1": 1, "a2": 2, "order": 1, "stereo": "up", "narrow": 1}, {"a1": 0, "a2": 1, "order": 1}])
        self.assertEqual((held["attach"], notes), ([0], []))
        # (one whose own structure cannot be held stays the label it is, and that is said)
        d, notes = self.behind(self.INNER.replace('<n id="12" p="140 100"/>', deeper.replace('NodeType="ExternalConnectionPoint"', "")))
        self.assertEqual([a["el"] for a in d["atoms"][1]["abbrev"]["atoms"]], ["O", "Zz"])
        self.assertEqual(notes, [{"what": "structure behind an abbreviation", "count": 1, "how": "left-out", "on": {"atoms": [2]}}])

    def test_labels_are_followed_eight_deep(self):
        def nest(depth):
            if not depth:
                return self.INNER
            return self.INNER.replace('<n id="12" p="140 100"/>', f'<n id="12" p="140 100" NodeType="Fragment"><t><s>Q{depth}</s></t><fragment>{nest(depth - 1)}</fragment></n>')

        for depth, last, said in ((7, "C", 0), (8, "Q1", 1)):
            d, notes = self.behind(nest(depth))
            held = d["atoms"][1]["abbrev"]["atoms"]
            self.assertEqual(([a["el"] for a in held], len(notes)), (["O"] * 8 + [last], said))

    def test_a_structure_that_cannot_be_held_leaves_the_label_alone_and_is_said(self):
        one = self.INNER
        for name, given in {
            "no way out": {"inner": one.replace('NodeType="ExternalConnectionPoint"', "")},
            "two ways out for one bond": {"inner": self.TWO},
            "two bonds and one way out": {"outer": self.SECOND},
            "two of each, in no order": {"inner": self.TWO, "outer": self.SECOND},
            "an order of the bonds alone": {"inner": self.TWO, "outer": self.SECOND, "node": 'NodeType="Fragment" BondOrdering="4 6"'},
            "an order that names another": {"inner": self.TWO, "outer": self.SECOND, "node": 'NodeType="Fragment" BondOrdering="4 9"', "fragment": 'ConnectionOrder="21 22"'},
            "a wedge to the way out": {"inner": one.replace('B="13" E="11"', 'B="13" E="11" Display="WedgeEnd"')},
            "another order to the way out": {"inner": one.replace('B="13" E="11"', 'B="13" E="11" Order="2"')},
            "a dative bond": {"inner": one.replace('B="11" E="12"', 'B="11" E="12" Order="dative"')},
            "an atom of no place": {"inner": one.replace(' p="140 100"', "")},
            "a bond to nothing": {"inner": one.replace('E="12"', 'E="77"')},
            "a bond twice": {"inner": one + '<b B="12" E="11"/>'},
            "several structures": {"inner": one + "</fragment><fragment>"},
            "a point of several atoms": {"inner": one + '<n id="18" p="0 0" NodeType="MultiAttachment" Attachments="11 12"/>'},
            "a label of another kind": {"node": 'NodeType="NamedAlternativeGroup"'},
        }.items():
            with self.subTest(name):
                d, notes = self.behind(**given)
                self.assertEqual((d["atoms"][1]["el"], "abbrev" in d["atoms"][1]), ("Xy", False))
                self.assertEqual(notes, [{"what": "structure behind an abbreviation", "count": 1, "how": "left-out", "on": {"atoms": [2]}}])
        d, notes = self.behind(label="")
        self.assertEqual((d["atoms"][1]["el"], len(notes)), ("?", 2))

    def test_a_way_out_of_the_order_of_the_bond_to_the_label(self):
        inner = self.INNER.replace('B="13" E="11"', 'B="13" E="11" Order="2"')
        text = f'<fragment><n id="2" p="100 100"/><n id="3" p="120 100" NodeType="Nickname"><t><s>Xy</s></t><fragment>{inner}</fragment></n><b id="4" B="2" E="3" Order="2"/></fragment>'
        self.assertEqual(self.read(text)[0]["atoms"][1]["abbrev"]["attach"], [0])

    def test_a_label_the_file_breaks_off_in_has_no_part_of_its_structure(self):
        whole = paper(f'<fragment id="1"><n id="3" p="0 0" NodeType="Nickname"><t><s>Xy</s></t><fragment>{self.INNER}</fragment></n></fragment>')
        self.assertIn("abbrev", self.taken(whole)[0]["atoms"][0])
        d, notes = self.taken(whole[: whole.index('<b id="15"')])
        self.assertNotIn("abbrev", d["atoms"][0])
        self.assertEqual(notes[0]["what"], "structure behind an abbreviation")

    def test_each_order_of_a_bond(self):
        for order, looks in {
            "1": {"order": 1}, "2": {"order": 2}, "3": {"order": 3}, "4": {"order": 3, "quadruple": True},
            "dative": {"order": 1, "dative": True}, "hydrogen": {"order": 1, "hydrogen": True},
            "1 2": {"order": 1, "query": "single-or-double"}, "2 1.5": {"order": 2, "query": "double-or-aromatic"},
            "1.5": {"order": 4},
        }.items():
            with self.subTest(order):
                d, notes = self.pair(f'Order="{order}"')
                self.assertEqual(d["bonds"], [{"id": 1, "a": 1, "b": 2, **looks}])
                self.assertEqual(notes, [])
        for order, what in {"0.5": "bond of order 0.5", "ionic": "ionic bond", "threecenter": "three-centre bond", "2 3": "bond of several orders"}.items():
            with self.subTest(order):
                d, notes = self.pair(f'Order="{order}"')
                self.assertEqual(d["bonds"][0]["order"], 1)
                self.assertEqual(notes, [{"what": what, "count": 1, "how": "nearly", "as": "a single bond", "on": {"bonds": [1]}}])

    def test_a_ring_of_six_aromatic_bonds_is_passed_on_as_such(self):
        points = [(0, 10), (17, 0), (34, 10), (34, 30), (17, 40), (0, 30)]
        nodes = "".join(f'<n id="{i + 1}" p="{x} {y}"/>' for i, (x, y) in enumerate(points))
        bonds = "".join(f'<b id="{i + 11}" B="{i + 1}" E="{(i + 1) % 6 + 1}" Order="1.5" Display2="Dash"/>' for i in range(6))
        d, notes = self.read(f'<fragment id="50">{nodes}{bonds}</fragment>')
        self.assertEqual(([b["order"] for b in d["bonds"]], notes), ([4] * 6, []))

    def test_an_aromatic_bond_takes_no_wedge(self):
        for display in ("WedgeBegin", "WedgedHashEnd", "Wavy"):
            with self.subTest(display):
                d, notes = self.pair(f'Order="1.5" Display="{display}"')
                self.assertEqual(d["bonds"][0], {"id": 1, "a": 1, "b": 2, "order": 4})
                self.assertEqual(notes, [{"what": "aromatic bond drawn as a wedge or wavy bond", "count": 1, "how": "nearly", "as": "a plain bond", "on": {"bonds": [1]}}])
        d, notes = self.pair('Order="1.5" Display="Bold"')
        self.assertEqual((d["bonds"][0]["display"], notes), ("bold", []))

    def test_an_atom_s_group_of_enhanced_stereo(self):
        for given, group in (
            ('EnhancedStereoType="Absolute"', {"kind": "abs"}), ('EnhancedStereoType="Absolute" EnhancedStereoGroupNum="4"', {"kind": "abs"}),
            ('EnhancedStereoType="Or" EnhancedStereoGroupNum="2"', {"kind": "or", "n": 2}), ('EnhancedStereoType="And" EnhancedStereoGroupNum="3"', {"kind": "and", "n": 3}),
            ('EnhancedStereoType="And"', {"kind": "and", "n": 1}), ('EnhancedStereoType="None" EnhancedStereoGroupNum="3"', None), ('EnhancedStereoGroupNum="3"', None),
        ):
            with self.subTest(given):
                # (and the letter the file worked out for the atom is no part of the drawing)
                d, notes = self.pair(first=given + ' AS="R"')
                self.assertEqual((d["atoms"][0], notes), ({"id": 1, "x": -0.9, "y": 0, "el": "C", **({"stereoGroup": group} if group else {})}, []))
        for n in (0, 10_000):
            d, notes = self.pair(first=f'EnhancedStereoType="Or" EnhancedStereoGroupNum="{n}"')
            self.assertNotIn("stereoGroup", d["atoms"][0])
            self.assertEqual(notes, [{"what": "enhanced stereo group", "count": 1, "how": "left-out", "on": {"atoms": [1]}}])

    def test_an_atom_behind_a_label_keeps_its_group(self):
        d, notes = self.behind(self.INNER.replace('Element="8"', 'EnhancedStereoType="Or" EnhancedStereoGroupNum="2"'))
        self.assertEqual((d["atoms"][1]["abbrev"]["atoms"][0]["stereoGroup"], notes), ({"kind": "or", "n": 2}, []))

    def test_a_stated_count_of_hydrogens_is_passed_on_with_an_element(self):
        for first, atom in (
            ('Element="8" NumHydrogens="1"', {"el": "O", "hydrogens": 1}),
            ('NumHydrogens="1"', {"el": "C", "hydrogens": 1}),
            ('Element="7" NumHydrogens="4" Charge="1"', {"el": "N", "hydrogens": 4, "charge": 1}),
            ('NumHydrogens="20"', {"el": "C", "hydrogens": 20}),
        ):
            with self.subTest(first):
                d, notes = self.pair(first=first)
                made = d["atoms"][0]
                self.assertEqual(({k: made[k] for k in made if k not in ("id", "x", "y")}, notes), (atom, []))
        # (a label that is an element's symbol and nothing more is that element)
        d, notes = self.labelled('Element="7" NumHydrogens="1"', "<s>N</s>")
        self.assertEqual((d["atoms"][0]["el"], d["atoms"][0]["hydrogens"], notes), ("N", 1, []))

    def test_a_stated_count_the_drawing_cannot_hold_is_said(self):
        said = [{"what": "hydrogen count set on an atom", "count": 1, "how": "left-out", "on": {"atoms": [1]}}]
        for first in ('NumHydrogens="21"', 'NumHydrogens="-1"'):
            with self.subTest(first):
                d, notes = self.pair(first=first)
                self.assertEqual(("hydrogens" in d["atoms"][0], notes), (False, said))

    def test_a_stated_count_on_a_label_or_a_query_atom_is_passed_over(self):
        # (a group's label writes its own hydrogens, a query atom has none to carry: nothing of the drawing is lacking)
        for node, words in (("", "XxYy"), ('Element="8"', "OH"), ('NodeType="Nickname"', "Ac")):
            with self.subTest(words):
                d, notes = self.labelled(f'{node} NumHydrogens="1"', f"<s>{words}</s>")
                self.assertEqual((d["atoms"][0]["el"], "hydrogens" in d["atoms"][0]), (words, False))
                self.assertEqual([n for n in notes if "hydrogen" in n["what"]], [])
        for first in ('NodeType="ElementList" ElementList="9 17"', 'NodeType="Unspecified"', 'Element="200"'):
            with self.subTest(first):
                d, notes = self.pair(first=f'{first} NumHydrogens="1"')
                self.assertNotIn("hydrogens", d["atoms"][0])
                self.assertEqual([n for n in notes if "hydrogen" in n["what"]], [])

    def test_each_way_a_single_bond_is_drawn(self):
        up, down = {"stereo": "up"}, {"stereo": "down"}
        for display, looks, near in (
            ("Solid", {}, 0), ("Dash", {"display": "dashed"}, 0), ("Hash", {"display": "hashed"}, 0), ("Bold", {"display": "bold"}, 0),
            ("WedgedHashBegin", {**down, "narrow": 1}, 0), ("WedgedHashEnd", {**down, "narrow": 2}, 0),
            ("WedgeBegin", {**up, "narrow": 1}, 0), ("WedgeEnd", {**up, "narrow": 2}, 0), ("Wavy", {"stereo": "wavy"}, 0),
            ("HollowWedgeBegin", {**up, "narrow": 1}, 1), ("HollowWedgeEnd", {**up, "narrow": 2}, 1),
            ("WavyWedgeBegin", {"stereo": "wavy"}, 1), ("WavyWedgeEnd", {"stereo": "wavy"}, 1),
            ("Dot", {"display": "dashed"}, 1), ("DashDot", {"display": "dashed"}, 1),
        ):
            with self.subTest(display):
                d, notes = self.pair(f'Display="{display}"')
                self.assertEqual(d["bonds"][0], {"id": 1, "a": 1, "b": 2, "order": 1, **looks})
                self.assertEqual(len(notes), near)

    def test_a_double_bond_s_second_line_and_a_crossed_one(self):
        for side in ("Center", "Left", "Right"):
            self.assertEqual(self.pair(f'Order="2" DoublePosition="{side}"')[0]["bonds"][0]["doubleMode"], side.lower())
        self.assertEqual(self.pair('Order="2" Display="Wavy"')[0]["bonds"][0]["stereo"], "either")
        d, notes = self.pair('Order="2" Display="WedgeBegin" Display2="Dash"')
        self.assertNotIn("stereo", d["bonds"][0])
        self.assertEqual(len(notes), 2)

    def test_a_bond_to_several_atoms(self):
        nodes = "".join(f'<n id="{i}" p="{i * 10} 0"/>' for i in (1, 2, 3))
        for kind, attach in (("MultiAttachment", "all"), ("VariableAttachment", "any")):
            d, notes = self.read(f'<fragment id="9">{nodes}<n id="4" p="20 5" NodeType="{kind}" Attachments="1 2 3"/><n id="5" p="20 30" Element="26"/><b id="6" B="4" E="5"/></fragment>')
            self.assertEqual((d["bonds"][0]["endpoints"], d["bonds"][0]["attach"], notes), ([1, 2, 3], attach, []))

    def test_the_bond_further_back_is_drawn_behind(self):
        d, _ = self.read(
            '<fragment id="9"><n id="1" p="0 0"/><n id="2" p="20 20"/><n id="3" p="0 20"/><n id="4" p="20 0"/>'
            '<b id="5" B="1" E="2" Z="8" CrossingBonds="6"/><b id="6" B="3" E="4" Z="7" CrossingBonds="5"/></fragment>'
        )
        self.assertEqual([b.get("behind") for b in d["bonds"]], [None, [1]])

    def test_bonds_cross_where_they_do_and_one_with_no_depth_is_at_0(self):
        nodes = '<n id="1" p="0 0"/><n id="2" p="20 20"/><n id="3" p="0 20"/><n id="4" p="20 0"/>'
        for first, second, behind in (("", 'Z="1"', [[2], None]), ("", 'Z="-1"', [None, [1]]), ('Z="4"', 'Z="4"', [None, None]), ("", "", [None, None])):
            with self.subTest((first, second)):
                d, notes = self.read(f'<fragment id="9">{nodes}<b id="5" B="1" E="2" {first}/><b id="6" B="3" E="4" {second}/></fragment>')
                self.assertEqual(([b.get("behind") for b in d["bonds"]], notes), (behind, []))
        # (two that meet at an atom, and two that pass one another, do not cross)
        d, _ = self.read(f'<fragment id="9">{nodes}<b id="5" B="1" E="2" Z="1"/><b id="6" B="2" E="3" Z="2"/><b id="7" B="1" E="4" Z="3"/></fragment>')
        self.assertEqual([b for b in d["bonds"] if "behind" in b], [])

    def test_each_radical(self):
        for name, number in (("Singlet", 1), ("Doublet", 2), ("Triplet", 3)):
            for value in (name, number):
                self.assertEqual(self.pair(first=f'Radical="{value}"')[0]["atoms"][0]["radical"], name.lower())
        self.assertNotIn("radical", self.pair(first='Radical="None"')[0]["atoms"][0])

    def test_charges_both_ways_and_out_of_range(self):
        self.assertEqual(self.pair(first='Charge="-2"')[0]["atoms"][0]["charge"], -2)
        self.assertNotIn("charge", self.pair(first='Charge="0" Isotope="0"')[0]["atoms"][0])
        for first, what in (('Charge="99"', "charge out of range"), ('Isotope="-3"', "isotope out of range")):
            self.assertEqual(self.pair(first=first)[1], [{"what": what, "count": 1, "how": "damaged", "on": {"atoms": [1]}}])
        d, notes = self.pair(first='Element="200"')
        self.assertEqual((d["atoms"][0]["el"], notes), ("?", [{"what": "atom of no element", "count": 1, "how": "nearly", "as": "a question mark", "on": {"atoms": [1]}}]))

    def test_a_point_with_no_label_is_a_question_mark_and_a_link_atom_its_element(self):
        for kind in ("Unspecified", "Nickname", "Formula", "ExternalConnectionPoint"):
            d, notes = self.pair(first=f'NodeType="{kind}"')
            self.assertEqual((d["atoms"][0]["el"], [n["what"] for n in notes]), ("?", ["point with no label"]))
        d, notes = self.pair(first='NodeType="LinkNode" Element="8" LinkCountLow="1" LinkCountHigh="5"')
        self.assertEqual((d["atoms"][0]["el"], notes), ("O", [{"what": "repeat count of a link atom", "count": 1, "how": "left-out", "on": {"atoms": [1]}}]))

    def test_a_charge_spread_over_several_atoms_is_said(self):
        _, notes = self.pair(first='NodeType="MultiAttachment" Attachments="3" Charge="-1" Radical="Doublet"')
        self.assertEqual({n["what"] for n in notes}, {"charge spread over several atoms", "radical spread over several atoms", "bond to several atoms"})

    def test_a_mass_on_a_label_that_is_no_element_has_no_meaning(self):
        self.assertEqual(self.labelled('NodeType="Fragment" Isotope="13" Radical="Doublet"', "<s>XxYy</s>")[1], [])

    def test_a_run_that_says_its_typeface_and_no_face_is_plain(self):
        # (the file's usual face is bold: a run that says nothing has it, and one that says anything else has its own)
        self.assertNotIn("weight", self.labelled("", '<s font="3" size="10">Xx</s>', 'LabelFace="1"')[0]["atoms"][0])
        text = '<t id="1" p="0 0" BoundingBox="0 0 9 9">{}</t>'
        self.assertNotIn("marks", self.read(text.format('<s size="9">Xx</s>'), 'CaptionFace="1"')[0]["captions"][0])
        self.assertEqual(self.read(text.format("<s>Xx</s>"), 'CaptionFace="1"')[0]["captions"][0]["marks"], [{"from": 0, "to": 2, "bold": True}])

    def test_a_bond_of_three_lines_has_one_look_and_a_double_one_may_be_bold(self):
        d, notes = self.pair('Order="3" Display="Bold"')
        self.assertEqual((d["bonds"][0], notes[0]["what"]), ({"id": 1, "a": 1, "b": 2, "order": 3}, "double or triple bond drawn with a wedge or broken line"))
        d, notes = self.pair('Order="2" Display="Bold"')
        self.assertEqual((d["bonds"][0]["display"], notes), ("bold", []))
        _, notes = self.pair('Order="2" Display2="Dash"')
        self.assertEqual(notes, [{"what": "second line of a bond drawn otherwise", "count": 1, "how": "nearly", "as": "a plain line", "on": {"bonds": [1]}}])
        # (a single bond has no second line)
        self.assertEqual(self.pair('Display2="Dash"')[1], [])

    def test_the_nearest_of_two_things_of_one_id_is_meant(self):
        one = '<fragment id="{0}"><n id="1" p="{0} 0"/><n id="2" p="{0} 20"/><b id="3" B="1" E="2"/></fragment>'
        d, _ = self.read(one.format(10) + one.format(60))
        self.assertEqual([(b["a"], b["b"]) for b in d["bonds"]], [(1, 2), (3, 4)])

    def test_a_bond_that_joins_nothing_or_the_same_twice_is_said_damaged(self):
        d, notes = self.read('<fragment id="9"><n id="1" p="0 0"/><n id="2" p="0 20"/><b id="3" B="1" E="2"/><b id="4" B="2" E="1"/><b id="5" B="1" E="1"/><b id="6" B="1" E="77"/></fragment>')
        self.assertEqual(len(d["bonds"]), 1)
        self.assertEqual(notes, [{"what": "bonds that do not join two atoms of their own", "count": 3, "how": "damaged"}])

    def test_a_structure_with_an_atom_of_no_place_is_left_out_whole(self):
        fragment = '<fragment id="9"><n id="1" p="0 0"/><n id="2"/><b id="3" B="1" E="2"/></fragment>'
        d, notes = self.read(fragment + '<t id="4" p="0 0"><s>Xx</s></t>')
        self.assertEqual(d["atoms"], [])
        self.assertEqual(self.said(notes, "structure with an atom that has no place")["how"], "damaged")
        a = answer(paper(fragment))
        self.assertFalse(a["ok"])
        self.assertIn("structure with an atom that has no place", a["error"])


class Maps(Reading):
    def mapped(self, *steps):
        """The numbers of six atoms with the ids 1 to 6, in the drawing's order, and what is said."""
        atoms = "".join(f'<fragment><n id="{i}" p="{i * 30} 0"/></fragment>' for i in range(1, 7))
        d, notes = self.read(atoms + "".join(f"<step {s}/>" for s in steps))
        return [a.get("map") for a in d["atoms"]], [(n["what"], n["count"]) for n in notes]

    def test_the_atoms_of_a_pair_have_one_number(self):
        self.assertEqual(self.mapped('ReactionStepAtomMap="1 4 2 5"'), ([1, 2, None, 1, 2, None], []))
        # (a pair may be said in two of the three lists, or in one alone)
        self.assertEqual(self.mapped('ReactionStepAtomMap="1 4" ReactionStepAtomMapManual="1 4" ReactionStepAtomMapAuto="2 5"'), ([1, 2, None, 1, 2, None], []))

    def test_an_atom_keeps_its_number_from_step_to_step(self):
        self.assertEqual(self.mapped('ReactionStepAtomMap="1 3"', 'ReactionStepAtomMap="2 4 3 5"'), ([1, 2, 1, 2, 1, None], []))

    def test_numbers_say_no_pair_the_file_does_not(self):
        # (1 becomes both 3 and 4: one number says just that. With 2 becoming 4 as well, it would say 2 becomes 3)
        self.assertEqual(self.mapped('ReactionStepAtomMap="1 3 1 4"'), ([1, None, 1, 1, None, None], []))
        self.assertEqual(self.mapped('ReactionStepAtomMap="1 3 1 4 2 4 5 6"'), ([None] * 4 + [1, 1], [("pairs of mapped atoms", 3)]))
        self.assertEqual(self.mapped('ReactionStepAtomMap="1 2 2 3"'), ([None] * 6, [("pairs of mapped atoms", 2)]))

    def test_a_pair_that_names_no_two_atoms_is_said(self):
        self.assertEqual(self.mapped('ReactionStepAtomMap="1 77 0 3 2 2 4 5"'), ([None, None, None, 1, 1, None], [("pairs of mapped atoms", 3)]))
        self.assertEqual(self.mapped('ReactionStepAtomMap="1 4 2"'), ([None] * 6, [("value that does not read", 1)]))

    def test_there_are_no_more_numbers_than_a_drawing_has(self):
        most = to_record.MAPS_MOST
        self.assertEqual(most, CONTRACT["fields"]["atoms"]["may"]["map"]["most"])
        to_record.MAPS_MOST = 1
        try:
            self.assertEqual(self.mapped('ReactionStepAtomMap="1 4 2 5"'), ([1, None, None, 1, None, None], [("pair of mapped atoms", 1)]))
        finally:
            to_record.MAPS_MOST = most

    def test_an_atom_behind_a_label_has_its_number_there(self):
        inner = Structures.INNER
        d, notes = self.read(
            f'<fragment><n id="2" p="100 100"/><n id="3" p="120 100" NodeType="Nickname"><t><s>Xy</s></t><fragment>{inner}</fragment></n><b B="2" E="3"/></fragment>'
            '<fragment><n id="50" p="200 100"/><n id="51" p="220 100"/></fragment><step ReactionStepAtomMap="12 50 13 51"/>'
        )
        self.assertEqual([a.get("map") for a in d["atoms"][1]["abbrev"]["atoms"]], [None, 1])
        # (the way out is no atom)
        self.assertEqual(([a.get("map") for a in d["atoms"]], notes), ([None, None, 1, None], [{"what": "pair of mapped atoms", "count": 1, "how": "left-out"}]))


class Words(Reading):
    def test_words_stand_where_the_file_has_them_with_their_runs(self):
        fonts = '<fonttable><font id="3" charset="iso-8859-1" name="Made Sans"/><font id="4" charset="iso-8859-1" name="Made Serif"/></fonttable>'
        d, notes = self.read(
            '<t id="1" p="0 10" BoundingBox="0 0 40 20" CaptionJustification="Center"><s font="3" size="12">\U0001d6fc in </s>'
            '<s font="3" size="12" face="3">Xx</s><s font="3" size="12" face="32">2</s><s font="3" size="12" face="64">+</s><s font="4" size="12">\nb</s><s font="3" size="12" face="96">H2</s></t>'
            '<t id="2" p="0 40" BoundingBox="0 20 40 40"><s>low</s></t>',
            'BondLength="18" LabelSize="10" CaptionSize="12" CaptionFont="3"', fonts,
        )
        first, second = d["captions"]
        self.assertEqual((first["x"], first["y"], second["start"]), (0, 1, {"x": -2, "y": -2}))
        self.assertEqual(first["text"], "\U0001d6fc in Xx2+\nbH2")
        # (the first letter counts as two, as Meno counts)
        self.assertEqual(first["marks"], [
            {"from": 6, "to": 8, "bold": True, "italic": True}, {"from": 8, "to": 9, "script": "sub"},
            {"from": 9, "to": 10, "script": "sup"}, {"from": 10, "to": 12, "font": "Made Serif"},
        ])
        self.assertEqual((first["size"], d["labelPt"]), (12, 10))
        self.assertNotIn("align", first)
        self.assertEqual(second["align"], "left")
        self.assertEqual(notes, [])

    # words about a middle that a line of 40 by 40 points sets: a point is 0.1
    ROUND = '<t id="1" {}><s size="10">{}</s></t><graphic id="2" GraphicType="Line" BoundingBox="-20 -20 20 20"/>'

    def test_words_set_to_the_left_begin_at_their_place(self):
        for more in ("", 'Justification="Left"', 'BoundingBox="1 -5 19 5"', 'BoundingBox="1 -5 19 5" WordWrapWidth="50"'):
            for letters in ("Xxxx", "Xxxx\nx"):
                with self.subTest(more=more, letters=letters):
                    d, notes = self.read(self.ROUND.format('p="0 3" ' + more, letters), 'BondLength="18"')
                    self.assertEqual((d["captions"][0]["start"], d["captions"][0]["align"], notes), ({"x": 0, "y": -0.3}, "left", []))

    def test_words_that_do_not_say_where_they_begin_stand_at_the_middle_of_their_box(self):
        box = 'BoundingBox="0 -6 20 10"'
        for more in ('p="0 3" Justification="Right"', 'p="0 3" Justification="Center"', 'p="0 3" Justification="Full"', ""):
            for letters in ("Xxxx", "Xxxx\nx"):
                with self.subTest(more=more, letters=letters):
                    d, notes = self.read(self.ROUND.format(f"{more} {box}", letters), 'BondLength="18"')
                    self.assertEqual((d["captions"][0]["x"], d["captions"][0]["y"], notes), (1, -0.2, []))

    def test_words_with_no_box_that_are_not_set_to_the_left_are_put_about_their_place_and_it_is_said(self):
        # (four letters of 10 points taken as 20 wide, a line's middle 3 above its foot, two lines' 3 below the first's)
        for side, x in (("Right", -1), ("Center", 0), ("Full", 1)):
            for letters, y in (("Xxxx", 0), ("Xxxx\nx", -0.6)):
                with self.subTest(side=side, letters=letters):
                    d, notes = self.read(self.ROUND.format(f'p="0 3" Justification="{side}"', letters), 'BondLength="18"')
                    self.assertEqual((d["captions"][0]["x"], d["captions"][0]["y"]), (x, y))
                    self.assertEqual(notes, [{"what": "piece of text whose box the file does not give", "count": 1, "how": "nearly", "as": "words at about their place", "on": {"captions": [1]}}])

    def test_turned_words_stand_at_the_middle_of_their_box_and_with_none_begin_at_their_place(self):
        for box, place in (('BoundingBox="0 -6 20 10"', {"x": 1, "y": -0.2}), ("", {"start": {"x": 0, "y": -0.3}})):
            d, notes = self.read(self.ROUND.format(f'p="0 3" RotationAngle="90" {box}', "Xxxx"), 'BondLength="18"')
            self.assertEqual({k: d["captions"][0][k] for k in ("x", "y", "start") if k in d["captions"][0]}, place)
            self.assertEqual([n["what"] for n in notes], ["turned piece of text"])

    def test_turned_words_are_said_in_either_measure_of_an_angle(self):
        # (45 degrees in 65536ths of one are a whole number of times 360)
        for angle, count in ((0, 0), (45, 1), (45 * 65536, 1), (-90 * 65536, 1)):
            _, notes = self.read(f'<t id="1" p="0 0" BoundingBox="0 0 9 9" RotationAngle="{angle}"><s>a</s></t>')
            self.assertEqual([n["what"] for n in notes], ["turned piece of text"] * count, angle)

    def test_the_sides_words_are_set_to(self):
        for said, side in (("Left", "left"), ("Right", "right"), ("Full", "justify"), ("Center", None), ("Auto", "left"), ("-1", "right")):
            for name in ("Justification", "CaptionJustification"):
                d, _ = self.read(f'<t id="1" p="0 0" BoundingBox="0 0 9 9" {name}="{said}"><s>a</s></t>')
                self.assertEqual(d["captions"][0].get("align"), side)
        d, _ = self.read('<t id="1" p="0 0" BoundingBox="0 0 18 9" WordWrapWidth="50"><s>a</s></t>', 'BondLength="18" CaptionJustification="Right"')
        self.assertEqual((d["captions"][0]["align"], d["captions"][0]["width"]), ("right", 1.8))

    def test_words_set_to_a_side_a_drawing_does_not_have_are_set_to_the_left_and_it_is_said(self):
        many, one = "words set above, below, automatically or as is best", "piece of text set above, below, automatically or as is best"
        for side in ("Above", "Below", "Auto", "Best", "3", "4", "5", "6"):
            with self.subTest(side):
                d, notes = self.read(self.ROUND.format(f'p="0 3" Justification="{side}" BoundingBox="0 -6 20 10"', "Xxxx"), 'BondLength="18"')
                self.assertEqual((d["captions"][0]["x"], d["captions"][0]["y"], d["captions"][0]["align"]), (1, -0.2, "left"))
                self.assertEqual(notes, [{"what": one, "count": 1, "how": "nearly", "as": "words set to the left", "on": {"captions": [1]}}])
        # (the page's setting, for two; and of one with no box both things are said)
        words = '<t p="0 0" BoundingBox="0 0 9 9"><s>a</s></t>'
        self.assertEqual(self.read(words + words, 'CaptionJustification="Best"')[1], [{"what": many, "count": 2, "how": "nearly", "as": "words set to the left", "on": {"captions": [1, 2]}}])
        _, notes = self.read('<t p="0 0" Justification="Auto"><s>a</s></t>')
        self.assertEqual([n["what"] for n in notes], ["piece of text whose box the file does not give", one])

    def test_a_box_of_next_to_no_width_is_as_narrow_as_a_drawing_has(self):
        d, _ = self.read('<t WordWrapWidth="9" BoundingBox="0 0 0.001 9"><s>Xx</s></t>')
        self.assertEqual(d["captions"][0]["width"], CONTRACT["fields"]["captions"]["may"]["width"]["least"])

    def test_words_of_no_place_are_said(self):
        _, notes = self.read(LeftOut.WORDS + "<t><s>lost</s></t>")
        self.assertEqual(notes, [{"what": "piece of text with no place", "count": 1, "how": "damaged"}])

    def test_what_words_cannot_hold_is_said(self):
        _, notes = self.read('<t id="1" p="0 0" BoundingBox="0 0 9 9" RotationAngle="90"><s size="10" face="4">a</s><s size="12">bc</s></t>')
        self.assertEqual([(n["what"], n["how"]) for n in notes], [(w, "nearly") for w in ("piece of text in several sizes", "underlined, outlined or shadowed piece of text", "turned piece of text")])


class Lines(Reading):
    def graphic(self, more, box="0 0 36 0", around=""):
        return self.read(f'<graphic id="1" BoundingBox="{box}" {more}/>{around}', 'BondLength="18"')

    def test_a_line_and_its_look(self):
        d, notes = self.graphic('GraphicType="Line" LineType="Dashed"')
        self.assertEqual(d["shapes"], [{"id": 1, "kind": "line", "x0": -1.8, "y0": 0, "x1": 1.8, "y1": 0, "dash": True}])
        self.assertEqual(notes, [])

    def test_an_arrow_points_from_its_tail_to_its_head(self):
        for head, tail, angle in (("36 0 0", "0 0 0", 0), ("0 0 0", "36 0 0", math.pi)):
            d, notes = self.graphic(f'GraphicType="Line" ArrowType="FullHead" Head3D="{head}" Tail3D="{tail}"')
            arrow = d["arrows"][0]
            self.assertEqual((arrow["x"], arrow["y"], arrow["length"], notes), (0, 0, 3.6, []))
            self.assertAlmostEqual(abs(arrow["angle"]), angle)
        # (down the page is down in the drawing)
        d, _ = self.graphic('GraphicType="Line" ArrowType="FullHead" Head3D="0 36 0" Tail3D="0 0 0"', "0 0 0 36")
        self.assertAlmostEqual(d["arrows"][0]["angle"], -math.pi / 2)

    def test_an_arrow_with_no_head_or_tail_given_points_from_its_start_to_its_end(self):
        # (a line's first point is its start and its second its end, whichever of them is further left or up)
        for box, angle in (("0 0 36 0", 0), ("36 0 0 0", math.pi), ("0 36 0 0", math.pi / 2), ("0 0 0 36", -math.pi / 2)):
            with self.subTest(box):
                d, notes = self.graphic('GraphicType="Line" ArrowType="FullHead"', box)
                self.assertAlmostEqual(abs(d["arrows"][0]["angle"]) if angle == math.pi else d["arrows"][0]["angle"], angle)
                self.assertEqual((d["arrows"][0]["length"], d.get("shapes"), notes), (3.6, None, []))

    def test_an_arrow_type_of_no_head_is_a_line(self):
        for none in ("NoHead", "0"):
            d, notes = self.graphic(f'GraphicType="Line" ArrowType="{none}"')
            self.assertEqual((d.get("arrows"), d["shapes"][0]["kind"], notes), (None, "line", []))

    def test_an_arrow_s_look(self):
        table = '<colortable><color r="1" g="1" b="1"/><color r="0" g="0" b="0"/><color r="0" g="0" b="1"/></colortable>'
        d, notes = self.read('<graphic GraphicType="Line" ArrowType="FullHead" LineType="Dashed Bold" color="4" BoundingBox="0 0 36 0"/>', 'BondLength="18"', table)
        self.assertEqual(d["arrows"], [{"id": 1, "x": 0, "y": 0, "angle": 0, "length": 3.6, "dash": True, "color": "#0000ff", "weight": "thick"}])
        self.assertEqual(notes, [])
        # (the same two values as the number they add up to)
        self.assertEqual(self.graphic('GraphicType="Line" ArrowType="2" LineType="3"')[0]["arrows"][0]["weight"], "thick")

    def test_what_a_line_or_an_arrow_is_only_near_to(self):
        for more, said in (
            ('LineType="Wavy"', ("wavy line", "a straight line", "shapes")),
            ('LineType="Bold"', ("bold line", "a line of the usual width", "shapes")),
            ('ArrowType="HalfHead"', ("half-headed arrow", "a plain arrow", "arrows")),
            ('ArrowType="Hollow"', ("hollow arrow", "a plain arrow", "arrows")),
            ('ArrowType="NoGo Equilibrium"', ("crossed-out arrow of another kind", "a plain crossed-out arrow", "arrows")),
        ):
            with self.subTest(more):
                what, near, on = said
                self.assertEqual(self.graphic(f'GraphicType="Line" {more}')[1], [{"what": what, "count": 1, "how": "nearly", "as": near, "on": {on: [1]}}])

    def test_each_kind_of_arrow(self):
        for kind, looks, near in (
            ("FullHead", {}, 0), ("HalfHead", {}, 1), ("Hollow", {}, 1), ("Resonance", {"heads": 2}, 0), ("Equilibrium", {"kind": "equilibrium"}, 0),
            ("RetroSynthetic", {"kind": "retrosynthetic"}, 0), ("NoGo", {"kind": "noReaction"}, 0), ("66", {"kind": "noReaction"}, 0), ("Dipole", {"kind": "dipole"}, 0),
        ):
            with self.subTest(kind):
                d, notes = self.graphic(f'GraphicType="Line" ArrowType="{kind}" Head3D="36 0 0" Tail3D="0 0 0"')
                self.assertEqual({k: v for k, v in d["arrows"][0].items() if k in ("kind", "heads")}, looks)
                self.assertEqual(len(notes), near)

    def test_shapes_and_brackets(self):
        box = "0 0 36 18"
        place = {"id": 1, "x0": -1.8, "y0": -0.9, "x1": 1.8, "y1": 0.9}
        self.assertEqual(self.graphic('GraphicType="Rectangle" RectangleType="Dashed"', box)[0]["shapes"], [{**place, "kind": "rect", "dash": True}])
        self.assertEqual(self.graphic('GraphicType="Rectangle" RectangleType="Filled" color="1"', "36 18 0 0")[0]["shapes"], [{**place, "kind": "rect", "fill": "#ffffff", "stroke": "#ffffff"}])
        self.assertEqual(self.graphic('GraphicType="Bracket"', box), ({**self.graphic('GraphicType="Bracket"', box)[0], "shapes": [{**place, "kind": "brackets", "round": True}]}, []))
        self.assertEqual(self.graphic('GraphicType="Bracket" BracketType="SquarePair"', box)[0]["shapes"], [{**place, "kind": "brackets"}])

    def test_a_circle_is_given_by_its_middle_and_a_point_of_it(self):
        # (18 points from the middle, whichever way: 1.8 units; the line beside it sets the drawing's middle at the circle's)
        beside = '<graphic id="2" GraphicType="Line" BoundingBox="70 100 130 100"/>'
        for end in ("118 100", "82 100", "100 118"):
            with self.subTest(end):
                d, notes = self.graphic('GraphicType="Oval" OvalType="Circle Dashed"', f"100 100 {end}", beside if end != "100 118" else beside.replace('130 100"', '130 82"'))
                circle = d["shapes"][0]
                self.assertEqual((circle["kind"], circle["dash"], notes), ("ellipse", True, []))
                self.assertEqual([round(circle[k], 6) for k in ("x0", "y0", "x1", "y1")], [-1.8, -1.8, 1.8, 1.8])

    def test_an_oval_that_is_no_circle_is_left_out_and_said(self):
        _, notes = self.graphic('GraphicType="Oval"', "0 0 36 0", LeftOut.WORDS)
        self.assertEqual(notes, [{"what": "oval whose shorter axis the file does not give", "count": 1, "how": "left-out"}])
        _, notes = self.graphic('GraphicType="Oval" OvalType="Circle"', "9 9 9 9", LeftOut.WORDS)
        self.assertEqual(notes, [{"what": "circle of no size", "count": 1, "how": "damaged"}])

    def test_what_a_shape_is_only_near_to(self):
        box = "0 0 36 18"
        for more, what, near in (
            ('GraphicType="Rectangle" RectangleType="RoundEdge"', "shape with rounded corners", "a plain shape"),
            ('GraphicType="Rectangle" RectangleType="Shadow"', "shade or shadow of a shape", "a plain shape"),
            ('GraphicType="Rectangle" RectangleType="4"', "shade or shadow of a shape", "a plain shape"),
            ('GraphicType="Rectangle" RectangleType="Bold"', "bold line", "a plain shape"),
            ('GraphicType="Oval" OvalType="Circle Shadowed"', "shade or shadow of a shape", "a plain shape"),
            ('GraphicType="Bracket" BracketType="CurlyPair"', "pair of curly brackets", "a pair of square brackets"),
        ):
            with self.subTest(more):
                self.assertEqual(self.graphic(more, box)[1], [{"what": what, "count": 1, "how": "nearly", "as": near, "on": {"shapes": [1]}}])

    def test_graphics_that_are_not_drawn_are_said(self):
        for more, box, what, how in (
            ('GraphicType="Arc"', "0 0 9 9", "arc", "left-out"),
            ('GraphicType="Orbital"', "0 0 9 9", "orbital", "left-out"),
            ('GraphicType="Symbol" SymbolType="Electron"', "0 0 9 9", "symbol (a charge, an electron or the like)", "left-out"),
            ("", "0 0 9 9", "graphic of no kind given", "left-out"),
            ('GraphicType="Bracket" BracketType="Square"', "0 0 9 9", "single bracket", "left-out"),
            ('GraphicType="Bracket" BracketType="Round"', "0 0 0 9", "shape or bracket given by two points on one line", "left-out"),
            ('GraphicType="Line"', "9 9 9 9", "line of no length", "damaged"),
        ):
            with self.subTest(what):
                self.assertEqual(self.graphic(more, box, LeftOut.WORDS)[1], [{"what": what, "count": 1, "how": how}])
        _, notes = self.read(LeftOut.WORDS + '<graphic GraphicType="Rectangle"/>')
        self.assertEqual(notes, [{"what": "line or shape with no place", "count": 1, "how": "damaged"}])

    # four atoms in a row, 20 points apart, and a pair of brackets around the middle two
    ROW = '<fragment id="1">' + "".join(f'<n id="{i}" p="{i * 20} 0"/>' for i in (2, 3, 4, 5)) + '<b id="6" B="2" E="3"/><b id="7" B="3" E="4"/><b id="8" B="4" E="5"/></fragment>'
    PAIR = '<graphic id="9" GraphicType="Bracket" BracketType="SquarePair" BoundingBox="50 -10 90 10" {}/>'
    GROUP = '<bracketedgroup id="10" BracketedObjectIDs="{}" {}><bracketattachment id="11" GraphicID="9"><crossingbond BondID="6" InnerAtomID="3"/></bracketattachment><bracketattachment id="12" GraphicID="{}"/></bracketedgroup>'

    def bracketed(self, held="3 4", more="", on_pair="", other=9, brackets=None, beside=""):
        d, notes = self.read(self.ROW + (brackets or self.PAIR.format(on_pair)) + self.GROUP.format(held, more, other) + beside, 'BondLength="20"')
        return d.get("shapes"), notes

    def test_a_pair_of_brackets_is_round_the_atoms_of_its_group(self):
        # (the row is 60 long, from -2.7 to 2.7; the brackets go from 20 left of its middle to 20 right of it)
        pair = {"id": 1, "kind": "brackets", "x0": -1.8, "y0": -0.9, "x1": 1.8, "y1": 0.9}
        self.assertEqual(self.bracketed(), ([{**pair, "around": [2, 3]}], []))
        self.assertEqual(self.bracketed("6 3 7 4 8 9"), ([{**pair, "around": [2, 3]}], []))
        self.assertEqual(self.bracketed("1"), ([{**pair, "around": [1, 2, 3, 4]}], []))
        self.assertEqual(self.bracketed(""), ([pair], []))
        # (a group in it, which names no brackets of its own)
        shapes, notes = self.bracketed("20", beside='<bracketedgroup id="20" BracketedObjectIDs="4 20"/>')
        self.assertEqual((shapes, [n["what"] for n in notes]), ([{**pair, "around": [3]}], ["group in brackets, as a repeat unit"]))

    def test_two_single_brackets_of_a_group_are_a_pair(self):
        def two(a, b, first="Round", second="Round"):
            return f'<graphic id="9" GraphicType="Bracket" BracketType="{first}" BoundingBox="{a}"/><graphic id="19" GraphicType="Bracket" BracketType="{second}" BoundingBox="{b}"/>'

        pair = {"id": 1, "kind": "brackets", "round": True, "x0": -1.8, "y0": -0.9, "x1": 1.8, "y1": 0.9, "around": [2, 3]}
        self.assertEqual(self.bracketed(brackets=two("50 -10 50 10", "90 10 90 -10"), other=19), ([pair], []))
        for brackets in (two("50 -10 50 10", "90 -10 90 10", "Round", "Square"), two("50 -10 60 -10", "50 10 60 10"), two("50 -10 50 10", "90 30 90 50")):
            shapes, notes = self.bracketed(brackets=brackets, other=19)
            self.assertIsNone(shapes)
            self.assertIn("group in brackets, as a repeat unit", [n["what"] for n in notes])

    def test_what_a_group_in_brackets_is_for_is_said(self):
        polymer, times, mixture = "polymer unit in brackets", "group in brackets there a number of times", "mixture or part of one in brackets"
        what = {**dict.fromkeys(tables.ONE_OF["BracketUsage"], polymer), "MultipleGroup": times, "Component": mixture, "MixtureUnordered": mixture, "MixtureOrdered": mixture}
        what.update(dict.fromkeys(("Unspecified", "Unused1", "Unused2")))
        for use, words in what.items():
            said = [{"what": words, "count": 1, "how": "nearly", "as": "a pair of plain brackets", "on": {"shapes": [1]}}] if words else []
            for given in ({"more": f'BracketUsage="{use}" RepeatCount="3" SRULabel="n"'}, {"on_pair": f'BracketUsage="{use}"'}):
                with self.subTest(use):
                    self.assertEqual(self.bracketed(**given)[1], said)
        # (on brackets that no group names, too)
        self.assertEqual(self.read(self.PAIR.format('BracketUsage="SRU"'))[1][0]["what"], polymer)

    def test_what_brackets_do_not_hold_is_said(self):
        shapes, notes = self.bracketed("3 4 77")
        self.assertNotIn("around", shapes[0])
        self.assertEqual(notes, [{"what": "atom in brackets that is not in the drawing", "count": 1, "how": "left-out", "on": {"shapes": [1]}}])
        shapes, notes = self.bracketed("3 4 30", beside='<t id="30" p="0 50" BoundingBox="0 50 9 59"><s>Xx</s></t>')
        self.assertEqual((shapes[0]["around"], notes), ([2, 3], [{"what": "word or shape that brackets hold", "count": 1, "how": "left-out", "on": {"shapes": [1]}}]))

    def test_an_atom_behind_a_label_is_in_the_brackets_the_label_is_in(self):
        label = f'<fragment><n id="40" p="120 100" NodeType="Nickname"><t><s>Xy</s></t><fragment>{Structures.INNER.replace("11", "61").replace("12", "62")}</fragment></n></fragment>'
        shapes, _ = self.bracketed("3 62", beside=label)
        self.assertEqual(shapes[0]["around"], [2, 5])

    def test_a_plus_drawn_as_a_symbol_stands_at_its_first_point(self):
        d, _ = self.read('<graphic id="3" GraphicType="Symbol" SymbolType="Plus" BoundingBox="18 0 27 9"/><graphic GraphicType="Line" BoundingBox="0 -9 36 9"/><step ReactionStepPlusses="3"/>', 'BondLength="18"')
        self.assertEqual(d["pluses"], [{"id": 1, "x": 0, "y": 0}])

    def test_a_plus_with_no_box_is_put_at_about_its_place_and_it_is_said(self):
        # (a letter of 10 points taken as 5 wide and 12 high, its foot 9 below its top; a line of 40 by 40 sets the middle)
        plus = '<t id="3" p="0 3" {}><s size="10">+</s></t><graphic GraphicType="Line" BoundingBox="-20 -20 20 20"/><step ReactionStepPlusses="3"/>'
        d, notes = self.read(plus.format(""), 'BondLength="18"')
        self.assertEqual((d["pluses"], d.get("captions")), ([{"id": 1, "x": 0.25, "y": 0}], None))
        self.assertEqual(notes, [{"what": "plus sign whose box the file does not give", "count": 1, "how": "nearly", "as": "a plus sign at about its place"}])
        # (it is a sign, and has no side)
        d, notes = self.read(plus.format('BoundingBox="0 -5 10 5" Justification="Auto"'), 'BondLength="18"')
        self.assertEqual((d["pluses"], notes), ([{"id": 1, "x": 0.5, "y": 0}], []))

    def test_a_plus_a_step_names_is_a_plus_and_another_stays_words(self):
        plus = '<t id="3" p="0 0" BoundingBox="0 0 9 9"><s>+</s></t>'
        d, _ = self.read(plus + '<step id="4" ReactionStepPlusses="3"/>')
        self.assertEqual((d["pluses"], d.get("captions")), ([{"id": 1, "x": 0, "y": 0}], None))
        self.assertEqual(self.read(plus)[0]["captions"][0]["text"], "+")


class Alternatives(Reading):
    """Atoms that stand for a group of alternatives, and the groups: a name, and the structures it may be."""

    NAME = '<t id="21"><s size="10">R1</s></t>'
    AS_STRUCTURES = {"what": "alternative group", "count": 1, "how": "nearly", "as": "separate structures"}

    def one(self, i, x, y, ways=1):
        """A carbon, and a way out 20 points to its right; with two ways, another 20 to its left."""
        out = f'<n id="{i + 1}" p="{x} {y}"/>'
        for n, side in enumerate((20, -20)[:ways]):
            out += f'<n id="{i + 2 + n}" p="{x + side} {y}" NodeType="ExternalConnectionPoint"/><b id="{i + 4 + n}" B="{i + 1}" E="{i + 2 + n}"/>'
        return f'<fragment id="{i}">{out}</fragment>'

    def group(self, inside, more='TextFrame="0 20 70 30"'):
        return f'<altgroup id="20" {more}>{inside}</altgroup>'

    def drawn(self, inside):
        return self.read(inside, 'BondLength="20"')

    def named(self, label, more="", kind="NamedAlternativeGroup"):
        """What the atom of this label is, and what is said."""
        d, notes = self.drawn(f'<fragment id="1"><n id="2" p="0 0"/><n id="3" p="20 0" NodeType="{kind}" {more}><t id="4">{label}</t></n><b id="5" B="2" E="3"/></fragment>')
        return {k: v for k, v in d["atoms"][1].items() if k not in "idxy"}, notes

    def test_a_name_of_r_and_a_number_is_an_r_atom_and_any_other_a_label(self):
        for name, number in (("R1", 1), ("R12", 12), ("R999", 999)):
            with self.subTest(name):
                self.assertEqual(self.named(f"<s>{name}</s>"), ({"el": "R#", "rgroups": [number]}, []))
        for name in ("R", "R0", "R01", "R1000", "R'", "R1'", "Ra", "R1a", "R 1", "r1", "G", "G1", "XR1", "R\u00b9", "R\u0661", "R1\u0661"):
            with self.subTest(name):
                self.assertEqual(self.named(f"<s>{name}</s>"), ({"el": name}, []))
        # (its number raised, in a run of its own; and its colour)
        self.assertEqual(self.named('<s>R</s><s face="64">2</s>')[0], {"el": "R#", "rgroups": [2]})
        self.assertEqual(self.named('<s color="1">R2</s>')[0], {"el": "R#", "rgroups": [2], "color": "#ffffff"})
        # (a label is not read for what it may mean: the file says which atoms are such ones)
        self.assertEqual(self.named("<s>R1</s>", kind="Unspecified"), ({"el": "R1"}, []))
        self.assertEqual(self.named("<s>R1</s>", 'Charge="1"')[1], [{"what": "charge the label does not show", "count": 1, "how": "left-out", "on": {"atoms": [2]}}])

    def test_an_r_atom_behind_a_label(self):
        inner = Structures.INNER.replace('<n id="12" p="140 100"/>', '<n id="12" p="140 100" NodeType="NamedAlternativeGroup"><t><s>R3</s></t></n>')
        d, notes = self.read(f'<fragment id="1"><n id="2" p="100 100"/><n id="3" p="120 100" NodeType="Fragment"><t><s>OXx</s></t><fragment id="10">{inner}</fragment></n><b id="4" B="2" E="3"/></fragment>', 'BondLength="20"')
        self.assertEqual((d["atoms"][1]["abbrev"]["atoms"], notes), ([{"el": "O", "x": 0, "y": 0}, {"el": "R#", "rgroups": [3], "x": 1.8, "y": 0}], []))

    def test_three_alternatives_and_the_name_as_worked_out_by_hand(self):
        # (the whole is 70 wide and goes from 0 to 60 down: its middle is at 35, 30, and 20 points are 1.8. The middle of
        # the frame of the name is at 35, 25)
        inside = self.NAME + self.one(30, 0, 60) + self.one(40, 50, 60) + self.one(50, 0, 40)
        places = [(-3.15, 2.7), (-1.35, 2.7), (-3.15, -2.7), (-1.35, -2.7), (1.35, -2.7), (3.15, -2.7), (-3.15, -0.9), (-1.35, -0.9)]
        for link in ('AltGroupID="20"', "", 'AltGroupID="77"', 'AltGroupID="2"', 'AltGroupID="3"'):
            for box in (self.group(inside), f'<group id="60"><group>{self.group(inside)}</group></group>'):
                with self.subTest(link):
                    atom = f'<fragment id="1"><n id="2" p="0 0"/><n id="3" p="20 0" NodeType="NamedAlternativeGroup" {link}><t id="4"><s>R1</s></t></n><b id="5" B="2" E="3"/></fragment>'
                    d, notes = self.drawn(atom + box)
                    self.assertEqual([(a["x"], a["y"]) for a in d["atoms"]], places)
                    self.assertEqual([a["el"] for a in d["atoms"]], ["C", "R#", "C", "*", "C", "*", "C", "*"])
                    self.assertEqual([(b["a"], b["b"], b["order"]) for b in d["bonds"]], [(1, 2, 1), (3, 4, 1), (5, 6, 1), (7, 8, 1)])
                    self.assertEqual(d["captions"], [{"id": 1, "x": 0, "y": 0.45, "text": "R1", "align": "left", "size": 10}])
                    self.assertEqual(notes, [{**self.AS_STRUCTURES, "on": {"captions": [1]}}])

    def test_alternatives_with_two_ways_out_whatever_their_number_is_said_to_be(self):
        for more in ("", 'Valence="2"', 'Valence="1"', 'Valence="-7"'):
            with self.subTest(more):
                d, notes = self.drawn(self.group(self.NAME + self.one(30, 20, 60, 2) + self.one(40, 100, 60), f'TextFrame="0 20 70 30" {more}'))
                self.assertEqual([a["el"] for a in d["atoms"]], ["C", "*", "*", "C", "*"])
                self.assertEqual([(b["a"], b["b"]) for b in d["bonds"]], [(1, 2), (1, 3), (4, 5)])
                self.assertEqual([n["what"] for n in notes], ["alternative group"])

    def test_a_name_with_no_frame_is_put_over_the_topmost_and_it_is_said(self):
        # (the name, 10 by 12 points, is over the middle of the second, its foot 10 above it: its middle at 10, 44. All of
        # it goes from 38 to 100, and 0 to 20: the middle at 10, 69)
        about = {"what": "piece of text whose box the file does not give", "count": 1, "how": "nearly", "as": "words at about their place", "on": {"captions": [1]}}
        for more in ("", 'GroupFrame="0 0 5 5"', 'TextFrame="0 none"'):
            with self.subTest(more):
                d, notes = self.drawn(self.group(self.NAME + self.one(30, 0, 100) + self.one(40, 0, 60), more))
                self.assertEqual([(c["x"], c["y"]) for c in d["captions"]], [(0, 2.25)])
                self.assertEqual([a["y"] for a in d["atoms"]], [-2.79, -2.79, 0.81, 0.81])
                self.assertEqual(notes[:2], [about, {**self.AS_STRUCTURES, "on": {"captions": [1]}}])
                self.assertEqual(len(notes), 3 if "none" in more else 2)

    def test_a_name_with_a_place_of_its_own_is_there(self):
        # (the structure is at 60. Words that begin at 45 have their top nine tenths of their size above it, at 36: the
        # middle of the whole is at 48. A box from 30 to 50 has its middle at 40, and that of the whole is at 45)
        for place, at in (('p="0 45"', {"start": {"x": -0.9, "y": 0.27}}), ('BoundingBox="0 30 20 50"', {"x": 0, "y": 0.45})):
            with self.subTest(place):
                d, notes = self.drawn(self.group(self.NAME.replace('id="21"', f'id="21" {place}') + self.one(30, 0, 60), 'TextFrame="500 500 600 600"'))
                self.assertEqual({k: v for k, v in d["captions"][0].items() if k in ("x", "y", "start")}, at)
                self.assertEqual([n["what"] for n in notes], ["alternative group"])
        # (words set to the middle and given no box are at about their place, as any others are: 10 by 12 points from 36)
        d, notes = self.drawn(self.group(self.NAME.replace('id="21"', 'id="21" p="10 45" Justification="Center"') + self.one(30, 0, 60)))
        self.assertEqual([(c["x"], c["y"]) for c in d["captions"]], [(0, 0.54)])
        self.assertEqual([n["what"] for n in notes], ["piece of text whose box the file does not give", "alternative group"])

    def test_a_group_that_lacks_a_part(self):
        lone = {"what": "alternative group of which no structure is drawn", "count": 1, "how": "left-out"}
        # (no words, or none that say anything, or hidden ones: nothing to put the mark on)
        for words in ("", "<t/>", '<t id="21"><s> </s></t>', self.NAME.replace("<t ", '<t Visible="no" ')):
            with self.subTest(words):
                d, notes = self.drawn(self.group(words + self.one(30, 0, 60)))
                self.assertEqual(([a["el"] for a in d["atoms"]], d.get("captions"), notes), (["C", "*"], None, [self.AS_STRUCTURES]))
        # (no structures: the name alone)
        for structures in ("", "<fragment/>", self.one(30, 0, 60).replace("<fragment ", '<fragment Visible="no" ')):
            with self.subTest(structures):
                d, notes = self.drawn(self.group(self.NAME + structures))
                self.assertEqual((d["atoms"], [c["text"] for c in d["captions"]], notes), ([], ["R1"], [{**lone, "on": {"captions": [1]}}]))
        d, notes = self.drawn(self.group(self.NAME + '<fragment><n id="31"/></fragment>'))
        self.assertEqual((d["atoms"], [n["what"] for n in notes]), ([], ["structure with an atom that has no place", lone["what"]]))
        # (the name goes over the topmost of those that are drawn; and it is the first words that show)
        nowhere, hidden = '<fragment><n id="31"/></fragment>', self.NAME.replace("<t ", '<t Visible="no" ').replace("R1", "Xx")
        d, notes = self.drawn(self.group(hidden + self.NAME + nowhere + self.one(40, 0, 60), ""))
        self.assertEqual((len(d["atoms"]), [(c["text"], c["x"]) for c in d["captions"]]), (2, [("R1", 0)]))
        self.assertEqual([n["what"] for n in notes], ["structure with an atom that has no place", "piece of text whose box the file does not give", "alternative group"])
        # (neither, and a name with nothing to go over)
        self.assertEqual(self.drawn(LeftOut.WORDS + self.group("", ""))[1], [lone])
        d, notes = self.drawn(LeftOut.WORDS + self.group(self.NAME, ""))
        self.assertEqual((len(d["captions"]), notes), (1, [{"what": "piece of text with no place", "count": 1, "how": "damaged"}, lone]))
        # (one that is hidden is not there)
        self.assertEqual(self.drawn(LeftOut.WORDS + self.group(self.NAME + self.one(30, 0, 60), 'Visible="no"')), self.drawn(LeftOut.WORDS))

    def test_several_groups_are_counted_and_marked_on_each_name(self):
        other = self.group(self.NAME.replace("R1", "G") + self.one(130, 0, 160), 'TextFrame="0 120 70 130"').replace('id="20"', 'id="120"')
        d, notes = self.drawn(LeftOut.WORDS + self.group(self.NAME + self.one(30, 0, 60)) + other)
        self.assertEqual(notes, [{"what": "alternative groups", "count": 2, "how": "nearly", "as": "separate structures", "on": {"captions": [2, 3]}}])

    def test_alternatives_that_stand_in_groups_of_their_own(self):
        d, notes = self.drawn(self.group(self.NAME + f"<group>{self.one(30, 0, 60)}</group>" + f"<group>{self.one(40, 50, 60)}{self.one(50, 50, 80)}</group>"))
        self.assertEqual(([a["el"] for a in d["atoms"]], [n["what"] for n in notes]), (["C", "*"] * 3, ["alternative group"]))

    def test_a_way_out_with_a_label_keeps_it(self):
        labelled = self.one(30, 0, 60).replace('NodeType="ExternalConnectionPoint"/>', 'NodeType="ExternalConnectionPoint"><t><s>Xx</s></t></n>')
        self.assertEqual([a["el"] for a in self.drawn(self.group(self.NAME + labelled))[0]["atoms"]], ["C", "Xx"])

    def test_a_way_out_in_no_group_is_as_it_was(self):
        d, notes = self.drawn(self.one(30, 0, 60))
        self.assertEqual(([a["el"] for a in d["atoms"]], [n["what"] for n in notes]), (["C", "?"], ["point with no label"]))

    def test_an_atom_that_holds_its_alternatives_keeps_its_label_and_they_are_said(self):
        for count, what in ((1, "alternative behind a label"), (3, "alternatives behind labels")):
            for label in ("Xy", "R1"):
                held = f"<s>{label}</s></t>" + "".join(self.one(10 * n, 0, 60) for n in range(3, 3 + count)) + "<t>"
                self.assertEqual(self.named(held, kind="AnonymousAlternativeGroup"), ({"el": label}, [{"what": what, "count": count, "how": "left-out", "on": {"atoms": [2]}}]))

    def test_brackets_round_a_group_are_round_its_structures(self):
        pair = '<graphic id="70" GraphicType="Bracket" BracketType="SquarePair" BoundingBox="-10 10 80 70"/><bracketedgroup BracketedObjectIDs="20"><bracketattachment GraphicID="70"/></bracketedgroup>'
        d, notes = self.drawn(self.group(self.NAME + self.one(30, 0, 60)) + pair)
        self.assertEqual(d["shapes"][0]["around"], [1, 2])
        self.assertEqual([(n["what"], n["count"]) for n in notes], [("word or shape that brackets hold", 1), ("alternative group", 1)])

    def test_a_name_too_far_out_is_left_out_and_the_structures_kept(self):
        d, notes = self.drawn(self.group(self.NAME + self.one(30, 0, 60) + self.one(40, 50, 60), 'TextFrame="900000 0 900010 10"'))
        self.assertEqual((len(d["atoms"]), d.get("captions")), (4, None))
        self.assertEqual([(n["what"], n.get("on")) for n in notes], [("piece of text, line or shape placed too far out", None), ("alternative group", None)])

    def test_a_group_on_a_later_page_has_its_name_there(self):
        # (the second page begins three usual bonds, 60 points, below the first: its name's middle is 15 points lower than
        # its top and 35 higher than its atoms, or 3.15)
        page = self.group(self.NAME + self.one(30, 0, 60))
        d, _ = self.taken(paper(f'{page}</page><page id="901">{page}', 'BondLength="20"'))
        self.assertEqual([round(c["y"] - a["y"], 6) for c, a in zip(d["captions"], d["atoms"][::2])], [3.15, 3.15])
        self.assertGreater(d["atoms"][0]["y"], d["captions"][1]["y"])


class NewerArrows(Reading):
    ENDS = 'Head3D="36 0 0" Tail3D="0 0 0"'
    PLAIN = {"id": 1, "x": 0, "y": 0, "angle": 0, "length": 3.6}
    NOT_TOLD = {"what": "arrow whose kind is not told", "count": 1, "how": "nearly", "as": "a plain arrow", "on": {"arrows": [1]}}

    def arrows(self, inside):
        d, notes = self.read(inside, 'BondLength="18"')
        return d.get("arrows"), notes

    def test_it_is_a_plain_arrow_from_its_tail_to_its_head(self):
        self.assertEqual(self.arrows(f"<arrow {self.ENDS}/>"), ([self.PLAIN], [self.NOT_TOLD]))
        # (from the right to the left; and straight up the page)
        self.assertAlmostEqual(abs(self.arrows('<arrow Head3D="0 0 0" Tail3D="36 0 0"/>')[0][0]["angle"]), math.pi)
        self.assertAlmostEqual(self.arrows('<arrow Head3D="0 0 0" Tail3D="0 36 0"/>')[0][0]["angle"], math.pi / 2)

    def test_its_line_is_as_the_file_says(self):
        self.assertEqual(self.arrows(f'<arrow LineType="Dashed Bold" {self.ENDS}/>')[0], [{**self.PLAIN, "dash": True, "weight": "thick"}])
        self.assertEqual([n["what"] for n in self.arrows(f'<arrow LineType="Wavy" {self.ENDS}/>')[1]], ["wavy line", "arrow whose kind is not told"])

    def test_a_dipole_s_is_told_and_a_crossed_out_one_is_said(self):
        crossed = {"what": "arrow that may be crossed out", "count": 1, "how": "nearly", "as": "an arrow with no cross", "on": {"arrows": [1]}}
        self.assertEqual(self.arrows(f'<arrow Dipole="yes" {self.ENDS}/>'), ([{**self.PLAIN, "kind": "dipole"}], []))
        self.assertEqual(self.arrows(f'<arrow NoGo="2" {self.ENDS}/>'), ([self.PLAIN], [crossed]))
        self.assertEqual(self.arrows(f'<arrow NoGo="2" Dipole="yes" {self.ENDS}/>'), ([{**self.PLAIN, "kind": "dipole"}], [crossed]))
        self.assertEqual(self.arrows(f'<arrow NoGo="0" Dipole="no" {self.ENDS}/>'), ([self.PLAIN], [self.NOT_TOLD]))

    def test_one_that_cannot_be_drawn_is_said(self):
        for more, what, how in (
            ('Head3D="9 0 0"', "arrow whose ends the file does not give", "left-out"),
            ('Head3D="9 0 0" Tail3D="9 0 0"', "line of no length", "damaged"),
            (f'AngularSize="120" {self.ENDS}', "curved arrow", "left-out"),
        ):
            with self.subTest(what):
                self.assertEqual(self.arrows(f"{LeftOut.WORDS}<arrow {more}/>"), (None, [{"what": what, "count": 1, "how": how}]))
        self.assertEqual(self.arrows(f'{LeftOut.WORDS}<arrow Visible="no" {self.ENDS}/>'), (None, []))

    def test_one_a_file_gives_in_both_forms_is_drawn_once(self):
        line = '<graphic id="1" GraphicType="Line" ArrowType="{}" BoundingBox="0 0 36 0" SupersededBy="2"/>'
        # (the older form tells the kind, and the newer one which end is the head)
        for inside in (line.format("Resonance") + "{}", "{}" + line.format("Resonance")):
            self.assertEqual(self.arrows(inside.format('<arrow id="2"/>')), ([{**self.PLAIN, "heads": 2}], []))
        arrows, notes = self.arrows(line.format("FullHead") + '<arrow id="2" Head3D="0 0 0" Tail3D="36 0 0"/>')
        self.assertEqual((len(arrows), abs(arrows[0]["angle"]), notes), (1, math.pi, []))
        # (one of no place, or of two points that are one, has it from the newer form)
        for box in ("", 'BoundingBox="5 5 5 5"'):
            self.assertEqual(self.arrows(f'<graphic id="1" GraphicType="Line" ArrowType="FullHead" {box} SupersededBy="2"/><arrow id="2" {self.ENDS}/>'), ([self.PLAIN], [self.NOT_TOLD]))
        # (and one that the newer form says is curved is not drawn straight)
        self.assertEqual(self.arrows(LeftOut.WORDS + line.format("FullHead") + f'<arrow id="2" AngularSize="90" {self.ENDS}/>'), (None, [{"what": "curved arrow", "count": 1, "how": "left-out"}]))
        self.assertEqual(self.arrows(LeftOut.WORDS + line.format("FullHead") + '<curve id="2" CurveType="8"/>'), (None, [{"what": "curved arrow", "count": 1, "how": "left-out"}]))
        self.assertEqual(self.arrows(LeftOut.WORDS + f'<graphic id="1" GraphicType="Arc" ArrowType="FullHead" SupersededBy="2"/><arrow id="2" {self.ENDS}/>'), (None, [{"what": "curved arrow", "count": 1, "how": "left-out"}]))

    def test_one_in_both_forms_is_one_thing_in_brackets_too(self):
        _, notes = self.read(
            '<fragment><n id="5" p="10 0"/></fragment><graphic id="1" GraphicType="Line" ArrowType="FullHead" BoundingBox="0 9 36 9" SupersededBy="2"/><arrow id="2"/>'
            '<graphic id="3" GraphicType="Bracket" BracketType="SquarePair" BoundingBox="-5 -5 40 15"/><bracketedgroup BracketedObjectIDs="5 1 2"><bracketattachment GraphicID="3"/></bracketedgroup>'
        )
        self.assertEqual([(n["what"], n["count"]) for n in notes], [("word or shape that brackets hold", 1)])

    def test_one_too_short_for_a_drawing_has_no_length(self):
        # (0.0045 of a unit, and 0.0009)
        self.assertEqual(len(self.arrows('<arrow Head3D="0.045 0 0" Tail3D="0 0 0"/>')[0]), 1)
        self.assertEqual(self.arrows(LeftOut.WORDS + '<arrow Head3D="0.009 0 0" Tail3D="0 0 0"/>'), (None, [{"what": "line of no length", "count": 1, "how": "damaged"}]))


class CurvesAndPictures(Reading):
    """Each is left out whole, counted once and said in its own words."""

    def left(self, inside):
        d, notes = self.read(LeftOut.WORDS + inside)
        self.assertEqual([k for k in ("arrows", "shapes", "pluses") if k in d] + d["atoms"], [])
        self.assertEqual({n["how"] for n in notes}, {"left-out"})
        return {n["what"]: n["count"] for n in notes}

    def test_a_curve_with_a_head_at_either_end_is_a_curved_arrow(self):
        points = 'CurvePoints="0 0 0 0 9 9 20 9 30 0 30 0"'
        # (8 and 16 are heads at its end and its start, 32 and 64 half ones, 2 and 4 dashes and bold)
        for kind, what in (("0", "curve"), ("6", "curve"), ("903", "curve"), ("8", "curved arrow"), ("18", "curved arrow"), ("32", "curved arrow"), ("68", "curved arrow")):
            with self.subTest(kind):
                self.assertEqual(self.left(f'<curve id="2" CurveType="{kind}" {points}/>'), {what: 1})
        self.assertEqual(self.left(f"<curve {points}/><group><curve CurveType='8'/></group><fragment><curve CurveType='16'/></fragment>"), {"curve": 1, "curved arrows": 2})

    def test_an_arc_with_a_head_is_a_curved_arrow(self):
        arc = '<graphic id="1" GraphicType="Arc" AngularSize="90" BoundingBox="0 0 9 9" {}/>'
        self.assertEqual(self.left(arc.format("") + arc.format('ArrowType="HalfHead"')), {"arc": 1, "curved arrow": 1})
        # (in both forms: once)
        for newer in ('<arrow id="2" AngularSize="90" Head3D="9 9 0" Tail3D="0 0 0"/>', '<arrow id="2" Head3D="9 9 0" Tail3D="0 0 0"/>', '<curve id="2" CurveType="8"/>'):
            with self.subTest(newer):
                self.assertEqual(self.left(arc.format('ArrowType="FullHead" SupersededBy="2"') + newer), {"curved arrow": 1})

    def test_a_picture_is_said_once_whatever_it_is_held_as(self):
        self.assertEqual(self.left('<embeddedobject BoundingBox="0 0 9 9" PNG="00" MacPICT="00"/>'), {"picture or other embedded object": 1})
        self.assertEqual(self.left('<embeddedobject GIF="00"/><embeddedobject/>'), {"pictures and other embedded objects": 2})

    def test_those_behind_a_label_are_said_and_the_structure_kept(self):
        beside = '<curve CurveType="8"/><graphic id="70" GraphicType="Line" SupersededBy="71"/><arrow id="71"/><arrow/><curve Visible="no"/>'
        d, notes = self.read(f'<fragment><n id="2" p="100 100"/><n id="3" p="120 100" NodeType="Nickname"><t><s>Xy</s></t><fragment>{Structures.INNER}{beside}</fragment></n><b B="2" E="3"/></fragment>')
        self.assertIn("abbrev", d["atoms"][1])
        self.assertEqual({n["what"]: n["count"] for n in notes}, {"curved arrow": 1, "lines and shapes behind labels": 2})


class Pages(Reading):
    def pages(self, *insides, document='BondLength="20"'):
        return self.taken(f"{HEAD}<CDXML {document}>" + "".join(f"<page>{i}</page>" for i in insides) + "</CDXML>")

    # two atoms 50 points down the page, 20 apart, and a step that says they are one
    PAIR = '<fragment id="1"><n id="2" p="0 50"/><n id="3" p="20 50"/><b id="4" B="2" E="3"/></fragment><step ReactionStepAtomMap="2 3"/>'

    def test_each_page_stands_below_the_one_before(self):
        d, notes = self.pages(self.PAIR, "", '<t id="9" BoundingBox="0 30 20 40"><s>Xx</s></t>' + self.PAIR)
        # (a point is 0.09. The last page's top, at 30, goes three bonds of 20 below the first one's foot, at 50: all of
        # it 80 further down. The whole runs from 50 to 130, and the empty page takes no room and is not spoken of)
        self.assertEqual([(a["id"], a["x"], a["y"]) for a in d["atoms"]], [(1, -0.9, 3.6), (2, 0.9, 3.6), (3, -0.9, -3.6), (4, 0.9, -3.6)])
        self.assertEqual([(b["id"], b["a"], b["b"]) for b in d["bonds"]], [(1, 1, 2), (2, 3, 4)])
        self.assertEqual(([(c["x"], c["y"]) for c in d["captions"]], notes), ([(0, -2.25)], []))
        # (atoms of two pages are not one, whatever their ids)
        self.assertEqual([a["map"] for a in d["atoms"]], [1, 1, 2, 2])

    def test_pages_keep_their_left_edge(self):
        d, _ = self.pages(self.PAIR, self.PAIR.replace('p="0 50"', 'p="40 50"').replace('p="20 50"', 'p="60 50"'))
        self.assertEqual([a["x"] for a in d["atoms"]], [-2.7, -0.9, 0.9, 2.7])

    def test_what_a_page_names_is_on_it(self):
        # (the bond's second atom is on the page before)
        d, notes = self.pages(self.PAIR, '<fragment><n id="7" p="0 0"/><b B="7" E="3"/></fragment>')
        self.assertEqual((len(d["bonds"]), notes), (1, [{"what": "bond that does not join two atoms of its own", "count": 1, "how": "damaged"}]))

    def test_words_and_circles_with_no_box_of_their_own_keep_the_pages_apart(self):
        # (three lines of 10 points, 36 high, from 9 above their place; a circle of 30 about its middle)
        for inside, top, foot in (('<t p="0 9"><s size="10">a\nb\nc</s></t>', 0, 36), ('<graphic GraphicType="Oval" OvalType="Circle" BoundingBox="0 0 30 0"/>', -30, 30)):
            with self.subTest(inside):
                d, _ = self.pages(inside, self.PAIR)
                self.assertAlmostEqual(d["atoms"][0]["y"], -0.09 * (foot + 60 - top) / 2)

    def test_the_scale_and_the_size_of_labels_are_one_for_all_pages(self):
        long = '<fragment id="1"><n id="2" p="0 0"/><n id="3" p="30 0"/><n id="4" p="60 0"/><b B="2" E="3"/><b B="3" E="4"/></fragment>'
        self.assertEqual(self.pages(long, long)[0]["bondPt"], 30)
        d, _ = self.taken(f'{HEAD}<CDXML CaptionSize="12"><page LabelSize="10">{self.WORDS}</page><page LabelSize="12">{self.WORDS}</page></CDXML>')
        self.assertEqual((d["labelPt"], [c["size"] for c in d["captions"]]), (10, [12, 12]))

    WORDS = '<t id="1" p="0 0" BoundingBox="0 0 9 9"><s>Xx</s></t>'

    def test_a_ground_is_said_for_each_page_that_has_one_and_once_for_the_file(self):
        table = '<colortable><color r="1" g="1" b="1"/><color r="0" g="0" b="0"/><color r="0" g="0" b="1"/></colortable>'
        for document, page, count in (('bgcolor="4"', "", [1]), ("", 'bgcolor="4"', [2]), ('bgcolor="4"', 'bgcolor="1"', [])):
            _, notes = self.taken(f"{HEAD}<CDXML {document}>{table}<page {page}>{self.WORDS}</page><page {page}>{self.WORDS}</page></CDXML>")
            self.assertEqual([n["count"] for n in notes], count)
        # (the first colour of the table is the ground where none is named)
        _, notes = self.taken(f'{HEAD}<CDXML>{table.replace("1", "0", 1)}<page>{self.WORDS}</page><page>{self.WORDS}</page></CDXML>')
        self.assertEqual([n["count"] for n in notes], [1])


class FarOut(Reading):
    """No place in a drawing is further than 5000 from its middle: at a usual bond of 1.8 points, 5000 points."""
    PAIR = '<fragment><n id="{0}1" p="{1} 0"/><n id="{0}2" p="{1} 1.8"/><b B="{0}1" E="{0}2"/></fragment>'
    FAR = CONTRACT["fields"]["atoms"]["must"]["x"]["most"]

    def spread(self, inside, pages=()):
        d, notes = self.taken(paper(inside, 'BondLength="1.8"').replace("</page>", "</page>" + "".join(f"<page>{p}</page>" for p in pages)))
        return d, {n["what"]: n["count"] for n in notes}

    def test_what_a_drawing_just_holds_is_all_there(self):
        self.assertEqual(self.FAR, to_record.FAR)
        d, said = self.spread(self.PAIR.format(1, 0) + self.PAIR.format(2, 10000))
        self.assertEqual(([a["x"] for a in d["atoms"]], said), ([-5000, -5000, 5000, 5000], {}))

    def test_what_is_far_from_the_rest_is_left_out_and_the_rest_kept(self):
        near = self.PAIR.format(1, 0) + self.PAIR.format(2, 30)
        far = "structure placed too far out for a drawing"
        for x in (10031, -99999, 1e9, 1e308, -1e308):
            with self.subTest(x):
                d, said = self.spread(near + self.PAIR.format(3, x))
                self.assertEqual(([a["x"] for a in d["atoms"]], said), ([-15, -15, 15, 15], {far: 1}))
        other = "piece of text, line or shape placed too far out"
        for thing in (
            '<t BoundingBox="0 90000 9 90009"><s>Xx</s></t>', '<t p="90000 0"><s>Xx</s></t>', '<t p="90000 0" BoundingBox="0 0 9 9"><s>Xx</s></t>', '<t p="0 0"><s size="1e308">Xxxxxxxxxxxxx</s></t>',
            '<graphic GraphicType="Line" BoundingBox="0 0 90000 0"/>', '<graphic GraphicType="Oval" OvalType="Circle" BoundingBox="0 0 6000 0"/>', '<arrow Head3D="0 1e308 0" Tail3D="0 -1e308 0"/>',
        ):
            with self.subTest(thing):
                d, said = self.spread(near + thing)
                self.assertEqual((len(d["atoms"]), said), (4, {other: 1}))
                self.assertEqual([k for k in ("captions", "arrows", "shapes") if k in d], [])

    def test_a_structure_too_large_is_left_out_whole_and_where_nothing_is_left_the_file_is_refused(self):
        long = '<fragment><n id="1" p="0 0"/><n id="2" p="10001 0"/><b B="1" E="2"/></fragment>'
        d, said = self.spread(LeftOut.WORDS + long)
        self.assertEqual((d["atoms"], len(d["captions"]), said), ([], 1, {"structure placed too far out for a drawing": 1}))
        self.assertEqual(answer(paper(long, 'BondLength="1.8"'))["error"], "The file holds no drawing that is read here. Left out: 1 structure placed too far out for a drawing.")

    def test_places_near_the_largest_number_are_places(self):
        # (their sum is past it)
        for inside, said in ((self.PAIR.format(1, 1e308), {}), (LeftOut.WORDS + self.PAIR.format(1, 1e308) + self.PAIR.format(2, 1e308), {"piece of text, line or shape placed too far out": 1})):
            d, notes = self.spread(inside)
            self.assertEqual(([a["y"] for a in d["atoms"]][:2], {a["x"] for a in d["atoms"]}, notes), ([0.9, -0.9], {0}, said))

    def test_an_arrow_from_corner_to_corner_may_be_too_long(self):
        d, said = self.spread(LeftOut.WORDS + '<arrow Head3D="0 0 0" Tail3D="9000 9000 0"/>')
        self.assertEqual((d.get("arrows"), said), (None, {"piece of text, line or shape placed too far out": 1}))

    def test_pages_there_is_no_room_for_are_said(self):
        # (each is 1.8 high and 5.4 below the one before: 1389 of them are 9995.4 high, and one more is past 10000)
        d, said = self.spread(self.PAIR.format(1, 0), [self.PAIR.format(1, 0)] * 1390)
        self.assertEqual((len(d["atoms"]), said), (2 * 1389, {"pages past the last that a drawing has room for": 2}))

    def test_a_structure_behind_a_label_is_measured_from_the_label(self):
        inner = '<n id="12" p="{0} 0" Element="8"/><n id="14" p="4000 5" NodeType="ExternalConnectionPoint"/><b B="12" E="14"/>'
        whole = '<fragment><n id="1" p="0 0"/></fragment><fragment><n id="3" p="4000 0" NodeType="Fragment"><t><s>Xy</s></t><fragment>' + inner + "</fragment></n></fragment>"
        for x, there, notes in ((4100, True, {}), (9000, True, {}), (9001, False, {"structure behind an abbreviation": 1}), (-1e308, False, {"structure behind an abbreviation": 1})):
            with self.subTest(x):
                d, said = self.spread(whole.format(x))
                self.assertEqual(("abbrev" in d["atoms"][1], said), (there, notes))


class LeftOut(Reading):
    WORDS = '<t id="1" p="0 0" BoundingBox="0 0 9 9"><s>Xx</s></t>'

    def test_things_of_kinds_not_read_are_counted_in_words(self):
        _, notes = self.read(self.WORDS + "<spectrum/><spectrum/><embeddedobject/><curve/><arrow Head3D='9 0 0'/><tlcplate><tlclane/></tlcplate><graphic GraphicType='Orbital' BoundingBox='0 0 1 1'/>")
        self.assertEqual({n["what"]: n["count"] for n in notes}, {"spectra": 2, "picture or other embedded object": 1, "curve": 1, "arrow whose ends the file does not give": 1, "TLC plate": 1, "orbital": 1})
        self.assertEqual({n["how"] for n in notes}, {"left-out"})

    def test_what_the_specification_does_not_list_is_passed_over_and_named(self):
        _, notes = self.read(self.WORDS + '<madeup><page/><n id="7" p="1 1"/></madeup><group Unheard="1"/>')
        self.assertEqual(notes, [{"what": "thing named madeup", "count": 1, "how": "left-out"}, {"what": "property named Unheard", "count": 1, "how": "left-out"}])

    def test_properties_with_no_place_are_said_on_their_atom(self):
        _, notes = self.pair(first='AtomNumber="7" AS="R" RxnStereo="Unspecified"')
        self.assertEqual(notes, [{"what": "atom number", "count": 1, "how": "left-out", "on": {"atoms": [1]}}])

    def test_each_property_that_is_not_carried_is_said_in_its_words(self):
        node, bond = {
            'HDot="yes"': "wedged hydrogen shown as a dot", 'HDash="yes"': "hashed hydrogen shown as a dash",
            'ImplicitHydrogens="yes"': "limit on hydrogens", 'FreeSites="0"': "limit on free sites",
            'RingBondCount="NoRingBonds"': "limit on ring bonds", 'RingBondCount="0"': "limit on ring bonds",
            'UnsaturatedBonds="MustBePresent"': "limit on unsaturation", 'SubstituentsUpTo="0"': "limit on substituents",
            'SubstituentsExactly="2"': "limit on substituents", 'Translation="Broad"': "limit on translation",
            'RxnChange="yes"': "mark of a reaction's change", 'RxnStereo="Inversion"': "mark of a reaction's stereochemistry",
            'AtomNumber="7"': "atom number", 'GenericList="Zz"': "list of generic groups",
            'IsotopicAbundance="Enriched"': "isotopic abundance",
        }, {'Topology="Ring"': "limit on a bond's ring", 'RxnParticipation="MakeOrBreak"': "mark of a reaction's bonds"}
        for given, on, table in ((node, "atoms", "first"), (bond, "bonds", "bond")):
            for more, what in given.items():
                with self.subTest(more):
                    self.assertEqual(self.pair(**{table: more})[1], [{"what": what, "count": 1, "how": "left-out", "on": {on: [1]}}])

    def test_values_that_limit_nothing_are_not_said(self):
        self.assertEqual(self.pair('Topology="Unspecified" RxnParticipation="0"', first='HDot="no" ImplicitHydrogens="no" RingBondCount="-1" UnsaturatedBonds="0" Translation="Equal" EnhancedStereoType="None"')[1], [])

    def test_a_molecule_s_marks_are_said(self):
        for name, what in (("Racemic", "mark of a racemate"), ("Absolute", "mark of absolute configuration"), ("Relative", "mark of relative configuration")):
            self.assertEqual(self.read(f'<fragment {name}="yes"><n p="0 0"/></fragment>')[1], [{"what": what, "count": 1, "how": "left-out"}])
            self.assertEqual(self.read(f'<fragment {name}="no"><n p="0 0"/></fragment>')[1], [])

    def test_each_kind_of_thing_not_read_is_said_in_its_words(self):
        for name, row in tables.OBJECTS.items():
            if row.said and name not in ("arrow", "curve"):
                with self.subTest(name):
                    self.assertEqual(self.read(f"{self.WORDS}<{name}/>")[1], [{"what": tables.ONE[row.said], "count": 1, "how": "left-out"}])

    def test_no_more_kinds_are_said_than_meno_reads(self):
        _, notes = self.read(self.WORDS + "".join(f"<made{i}/>" for i in range(300)))
        self.assertEqual((len(notes), sum(n["count"] for n in notes)), (200, 300))


class Damage(Reading):
    def test_a_value_that_does_not_read_is_counted_and_the_rest_kept(self):
        d, notes = self.pair('Order="1" Z="high"', first='Charge="nan"')
        self.assertEqual(len(d["bonds"]), 1)
        self.assertEqual(notes, [{"what": "values that do not read", "count": 2, "how": "damaged"}])

    def test_a_file_cut_anywhere_never_fails_but_in_words(self):
        whole = paper('<fragment id="1"><n id="2" p="0 0"/>\n<n id="3" p="0 20"/>\n<b id="4" B="2" E="3"/></fragment>\n' + LeftOut.WORDS)
        for n in range(len(whole)):
            a = answer(whole[:n])
            if a["ok"]:
                self.assertEqual(a["result"]["notCarried"][-1]["how"], "damaged", n)
            else:
                self.assertRegex(a["error"], r"^The file ", n)

    def test_an_entity_a_file_declares_is_refused(self):
        a = answer('<!DOCTYPE CDXML [<!ENTITY a "aa">]><CDXML><page/></CDXML>')
        self.assertEqual((a["ok"], a["error"]), (False, "The file declares an entity of its own, which is not read."))

    def test_entities_inside_entities_and_ones_from_outside_are_refused(self):
        for inside in ('<!ENTITY a "aa"><!ENTITY b "&a;&a;&a;">', '<!ENTITY a SYSTEM "file:///nowhere">', '<!ENTITY % a "aa">'):
            a = answer(f"<!DOCTYPE CDXML [{inside}]><CDXML><page><t p='0 0'><s>&b;</s></t></page></CDXML>")
            self.assertEqual((a["ok"], a["error"]), (False, "The file declares an entity of its own, which is not read."))

    def test_a_document_type_is_not_fetched_and_what_only_it_could_say_is_damage(self):
        # (a server that does not exist: were it asked, the reading would fail)
        d, notes = self.taken('<!DOCTYPE CDXML SYSTEM "http://nowhere.invalid/none.dtd"><CDXML><page><t p="0 0" BoundingBox="0 0 9 9"><s>a&far;b</s></t></page></CDXML>')
        self.assertEqual((d["captions"][0]["text"], notes), ("ab", [{"what": "value that does not read", "count": 1, "how": "damaged"}]))

    def test_an_element_left_open_gives_what_was_read_and_says_where(self):
        _, notes = self.taken(HEAD + "<CDXML><page>" + LeftOut.WORDS + "\n<group>")
        self.assertEqual(notes, [{"what": "rest of the file, from line 4", "count": 1, "how": "damaged"}])
        a = answer(HEAD + "<CDXML>")
        self.assertEqual(a["error"], "The file breaks off at line 3, before a page of it.")
        self.assertEqual(answer("no drawing")["error"], "The file is no XML that reads: line 1.")

    def test_more_atoms_than_a_drawing_holds_are_refused(self):
        def many(n):
            return paper('<fragment id="1">' + "".join(f'<n p="{i % 150 * 9} {i // 150 * 9}"/>' for i in range(n)) + "</fragment>")

        self.assertEqual(answer(many(20_001))["error"], "The file holds 20001 atoms, and a drawing holds 20000 at most.")
        self.assertTrue(answer(many(20_000))["ok"])

    def test_letters_that_are_none_are_refused(self):
        self.assertEqual(answer("<CDXML>\ud800</CDXML>")["error"], "The file's text holds letters that are none.")

    def test_depth_has_a_limit_and_another_document_is_refused(self):
        self.assertIn("64 deep", answer(paper("<group>" * 80 + "</group>" * 80))["error"])
        self.assertIn("no CDXML", answer("<svg/>")["error"])
        self.assertIn("no page", answer("<CDXML/>")["error"])


if __name__ == "__main__":
    unittest.main()
