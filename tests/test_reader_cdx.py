"""Tests for the CDX plugin (plugins/cdx): files written here by hand from the format's published specification, with
made-up content, and what each must become, worked out by hand. No program wrote any of them. Python alone.

Every drawing is held to Meno's own table of what a drawing may hold: tests/drawing-contract.json, a copy of
src/lib/io/testdata/drawingContract.json in Meno.
"""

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
        a = answer(text)
        self.assertTrue(a["ok"], a)
        d = a["result"]["drawing"]
        self.assertEqual((d["format"], d["version"]), (CONTRACT["format"], CONTRACT["form"]))
        for name, field in CONTRACT["fields"].items():
            things = d.get(name, [])
            self.assertEqual(len({t["id"] for t in things}), len(things))
            for thing in things:
                self.assertTrue(fits(field, thing), f"{name}: {thing}")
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
        self.assertEqual(d["atoms"][0]["el"], "O")
        self.assertEqual(self.said(notes, "hydrogen counts set on atoms")["on"], {"atoms": [1]})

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
        self.assertEqual({n["what"] for n in notes}, {f"{w} the labels do not show" for w in ("charges", "isotopes", "radicals")})

    def test_a_label_s_colour_and_weight(self):
        table = '<colortable><color r="1" g="1" b="1"/><color r="0" g="0" b="0"/><color r="1" g="0" b="0"/></colortable>'
        text = '<fragment id="1"><n id="2" p="10 10"><t id="3">{}</t></n></fragment>'
        d, notes = self.read(text.format('<s color="4" face="1">Xx</s>'), before=table)
        self.assertEqual((d["atoms"][0]["color"], d["atoms"][0]["weight"], notes), ("#ff0000", "bold", []))
        d, notes = self.read(text.format('<s color="4">X</s><s color="3">x</s>'), before=table)
        self.assertNotIn("color", d["atoms"][0])
        self.assertEqual(self.said(notes, "labels in several colours or weights")["how"], "nearly")

    def test_a_structure_behind_a_label_is_said_and_not_drawn(self):
        d, notes = self.read('<fragment id="1"><n id="2" p="1 1" NodeType="Fragment"><t id="5"><s>Xy</s></t><fragment id="3"><n id="4" p="1 1"/></fragment></n></fragment>')
        self.assertEqual([a["el"] for a in d["atoms"]], ["Xy"])
        self.assertEqual(self.said(notes, "structures behind abbreviations")["count"], 1)

    def test_each_order_of_a_bond(self):
        for order, looks in {
            "1": {"order": 1}, "2": {"order": 2}, "3": {"order": 3}, "4": {"order": 3, "quadruple": True},
            "dative": {"order": 1, "dative": True}, "hydrogen": {"order": 1, "hydrogen": True},
            "1 2": {"order": 1, "query": "single-or-double"}, "2 1.5": {"order": 2, "query": "double-or-aromatic"},
        }.items():
            with self.subTest(order):
                d, notes = self.pair(f'Order="{order}"')
                self.assertEqual(d["bonds"], [{"id": 1, "a": 1, "b": 2, **looks}])
                self.assertEqual(notes, [])
        for order, what in {"1.5": "aromatic bonds", "0.5": "bonds of order 0.5", "ionic": "ionic bonds", "threecenter": "three-centre bonds", "2 3": "bonds of several orders"}.items():
            with self.subTest(order):
                d, notes = self.pair(f'Order="{order}"')
                self.assertEqual(d["bonds"][0]["order"], 1)
                self.assertEqual(notes, [{"what": what, "count": 1, "how": "nearly", "as": "single bonds", "on": {"bonds": [1]}}])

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
        self.assertEqual(self.said(notes, "structures with atoms that have no place")["how"], "damaged")
        a = answer(paper(fragment))
        self.assertFalse(a["ok"])
        self.assertIn("structures with atoms that have no place", a["error"])


class Words(Reading):
    def test_words_stand_at_the_middle_of_their_box_with_their_runs(self):
        fonts = '<fonttable><font id="3" charset="iso-8859-1" name="Made Sans"/><font id="4" charset="iso-8859-1" name="Made Serif"/></fonttable>'
        d, notes = self.read(
            '<t id="1" p="0 10" BoundingBox="0 0 40 20" CaptionJustification="Center"><s font="3" size="12">\U0001d6fc in </s>'
            '<s font="3" size="12" face="3">Xx</s><s font="3" size="12" face="32">2</s><s font="3" size="12" face="64">+</s><s font="4" size="12">\nb</s><s font="3" size="12" face="96">H2</s></t>'
            '<t id="2" p="0 40" BoundingBox="0 20 40 40"><s>low</s></t>',
            'BondLength="18" LabelSize="10" CaptionSize="12" CaptionFont="3"', fonts,
        )
        first, second = d["captions"]
        self.assertEqual((first["x"], first["y"], second["y"]), (0, 1, -1))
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

    def test_words_with_no_box_are_put_about_their_place_and_it_is_said(self):
        # (four letters of 10 points taken as 20 wide, the line's middle 3 above its foot)
        d, notes = self.read('<t id="1" p="0 3"><s size="10">Xxxx</s></t><graphic id="2" GraphicType="Line" BoundingBox="-10 -10 10 10"/>', 'BondLength="18"')
        self.assertEqual((d["captions"][0]["x"], d["captions"][0]["y"]), (1, 0))
        self.assertEqual(self.said(notes, "words whose box the file does not give")["on"], {"captions": [1]})

    def test_what_words_cannot_hold_is_said(self):
        _, notes = self.read('<t id="1" p="0 0" BoundingBox="0 0 9 9" RotationAngle="90"><s size="10" face="4">a</s><s size="12">bc</s></t>')
        self.assertEqual([(n["what"], n["how"]) for n in notes], [(w, "nearly") for w in ("words in several sizes", "underlined, outlined or shadowed words", "turned words")])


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

    def test_a_reaction_step_tells_an_arrow_s_direction(self):
        sides = '<fragment id="5"><n id="6" p="-20 0"/></fragment><fragment id="7"><n id="8" p="60 0"/></fragment><scheme id="9"><step id="10" ReactionStepReactants="{}" ReactionStepProducts="{}" ReactionStepArrows="1"/></scheme>'
        for before, after, angle in (("5", "7", 0), ("7", "5", math.pi)):
            d, notes = self.graphic('GraphicType="Line" ArrowType="FullHead"', around=sides.format(before, after))
            self.assertAlmostEqual(abs(d["arrows"][0]["angle"]), angle)
            self.assertEqual(notes, [])

    def test_an_arrow_whose_direction_is_not_told_is_a_line_and_it_is_said(self):
        d, notes = self.graphic('GraphicType="Line" ArrowType="FullHead"')
        self.assertNotIn("arrows", d)
        self.assertEqual(notes, [{"what": "arrows whose direction the file does not tell", "count": 1, "how": "nearly", "as": "lines", "on": {"shapes": [1]}}])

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
        d, notes = self.graphic('GraphicType="Oval"', box)
        self.assertEqual((d["shapes"][0]["kind"], len(notes)), ("ellipse", 1))

    def test_a_plus_a_step_names_is_a_plus_and_another_stays_words(self):
        plus = '<t id="3" p="0 0" BoundingBox="0 0 9 9"><s>+</s></t>'
        d, _ = self.read(plus + '<step id="4" ReactionStepPlusses="3"/>')
        self.assertEqual((d["pluses"], d.get("captions")), ([{"id": 1, "x": 0, "y": 0}], None))
        self.assertEqual(self.read(plus)[0]["captions"][0]["text"], "+")


class LeftOut(Reading):
    WORDS = '<t id="1" p="0 0" BoundingBox="0 0 9 9"><s>Xx</s></t>'

    def test_things_of_kinds_not_read_are_counted_in_words(self):
        _, notes = self.read(self.WORDS + "<spectrum/><spectrum/><embeddedobject/><curve/><arrow/><tlcplate><tlclane/></tlcplate><graphic GraphicType='Orbital' BoundingBox='0 0 1 1'/>")
        self.assertEqual({n["what"]: n["count"] for n in notes}, {"spectra": 2, "pictures and other embedded objects": 1, "curves": 1, "arrows of the newer kind": 1, "TLC plates": 1, "orbitals": 1})
        self.assertEqual({n["how"] for n in notes}, {"left-out"})

    def test_an_arrow_that_is_a_graphic_again_is_not_counted(self):
        _, notes = self.read('<graphic id="1" GraphicType="Line" ArrowType="Resonance" BoundingBox="0 0 9 0" SupersededBy="2"/><arrow id="2"/>')
        self.assertEqual(notes, [])

    def test_what_the_specification_does_not_list_is_passed_over_and_named(self):
        _, notes = self.read(self.WORDS + '<madeup><page/><n id="7" p="1 1"/></madeup><group Unheard="1"/>')
        self.assertEqual(notes, [{"what": "things named madeup", "count": 1, "how": "left-out"}, {"what": "properties named Unheard", "count": 1, "how": "left-out"}])

    def test_properties_with_no_place_are_said_on_their_atom(self):
        _, notes = self.pair(first='EnhancedStereoType="And" AS="R" RxnStereo="Unspecified"')
        self.assertEqual(notes, [{"what": "enhanced stereo groups", "count": 1, "how": "left-out", "on": {"atoms": [1]}}])

    def test_further_pages_are_counted(self):
        d, notes = self.taken(paper(self.WORDS).replace("</page>", "</page><page/><page/>"))
        self.assertEqual((len(d["captions"]), notes), (1, [{"what": "further pages", "count": 2, "how": "left-out"}]))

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

    def test_depth_has_a_limit_and_another_document_is_refused(self):
        self.assertIn("64 deep", answer(paper("<group>" * 80 + "</group>" * 80))["error"])
        self.assertIn("no CDXML", answer("<svg/>")["error"])
        self.assertIn("no page", answer("<CDXML/>")["error"])


if __name__ == "__main__":
    unittest.main()
