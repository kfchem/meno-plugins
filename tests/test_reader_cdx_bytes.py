"""Tests for the CDX plugin (plugins/cdx) and the format's form in bytes: files built here from the published rules of how
its items follow one another, with made-up content, and what each must become, worked out by hand. No program wrote any
of them. Python alone.

A drawing written in both forms must give one record, and the same words of what is not carried.
"""

import base64
import json
import math
import pathlib
import random
import struct
import subprocess
import sys
import unittest
import zlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
try:
    from test_reader_cdx import CONTRACT, FOLDER, Reading, paper, tables, worker
finally:
    sys.path.pop(0)

import decode
import from_bytes
import model
import to_record

HEADER = bytes.fromhex("566A434430313030 04030201") + bytes(16)
END = b"\0\0"

# objects
PAGE, GROUP, FRAGMENT, NODE, BOND, TEXT, GRAPHIC, STEP, SPECTRUM = 0x8001, 0x8002, 0x8003, 0x8004, 0x8005, 0x8006, 0x8007, 0x800E, 0x8010
# made up, of no object that the specification lists
MADE_UP, OTHER = 0xC001, 0x8ABC


def i8(n):
    return struct.pack("<b", n)


def i16(n):
    return struct.pack("<h", n)


def u16(*ns):
    return struct.pack(f"<{len(ns)}H", *ns)


def u32(*ns):
    return struct.pack(f"<{len(ns)}I", *ns)


def coord(*points):
    """Points as they are held: 65536ths of one."""
    return struct.pack(f"<{len(points)}i", *(round(p * 65536) for p in points))


def prop(tag, data=b""):
    # (a length that two bytes do not hold has four, after two with every bit set)
    return (u16(tag, len(data)) if len(data) < 0xFFFF else u16(tag, 0xFFFF) + u32(len(data))) + data


def obj(tag, i, *items):
    return u16(tag) + u32(i) + b"".join(items) + END


def file(*items, document=b""):
    return HEADER + obj(0x8000, 0, document, obj(PAGE, 900, *items)) + END


def place(x, y):
    """(the way down the page comes first)"""
    return prop(0x0200, coord(y, x))


def box(left, top, right, bottom):
    return prop(0x0204, coord(top, left, bottom, right))


def words(*pieces):
    """A text of `(letters, font, face, size in points, colour)`."""
    runs, letters = b"", b""
    for piece, font, face, size, colour in pieces:
        runs += u16(len(letters), font, face, round(size * 20), colour)
        letters += piece
    return prop(0x0700, u16(len(pieces)) + runs + letters)


def plain(letters):
    return prop(0x0700, u16(0) + letters)


def fonts(*held):
    return prop(0x0100, u16(1, len(held)) + b"".join(u16(i, charset, len(name)) + name for i, charset, name in held))


def colours(*held):
    return prop(0x0300, u16(len(held)) + b"".join(u16(*c) for c in held))


def ends(a, b):
    return prop(0x0604, u32(a)) + prop(0x0605, u32(b))


BOND_LENGTH = prop(0x0805, coord(20))
XX = obj(TEXT, 1, place(0, 0), box(0, 0, 9, 9), plain(b"Xx"))

TABLES = (
    fonts((3, 1252, b"Madeup Sans"), (4, 1252, b"Madeup Serif"))
    + colours((65535, 65535, 65535), (0, 0, 0), (65535, 0, 0), (0, 0, 65535))
    + prop(0x081A, i16(3)) + prop(0x081B, i16(3)) + prop(0x081C, i16(200)) + prop(0x081D, i16(240)) + BOND_LENGTH
)
XML_TABLES = (
    '<fonttable><font id="3" charset="iso-8859-1" name="Madeup Sans"/><font id="4" charset="iso-8859-1" name="Madeup Serif"/></fonttable>'
    '<colortable><color r="1" g="1" b="1"/><color r="0" g="0" b="0"/><color r="1" g="0" b="0"/><color r="0" g="0" b="1"/></colortable>'
)
XML_SETTINGS = 'LabelFont="3" CaptionFont="3" LabelSize="10" CaptionSize="12" BondLength="20"'


# Drawings in both forms: the bytes, the XML in a page, and what else of the document it needs

HEX = [(100, 80), (117.25, 90), (117.25, 110), (100, 120), (82.75, 110), (82.75, 90)]


def ring():
    """Six atoms, one a charged nitrogen, double bonds with their second lines on either side, a wedge and a chlorine."""
    more = {1: prop(0x0402, i16(7)) + prop(0x0421, i8(1)) + prop(0x042B, u16(1))}
    held = [obj(NODE, i, place(x, y), more.get(i, b"")) for i, (x, y) in enumerate(HEX, 1)]
    held.append(obj(NODE, 7, place(134.5, 80), prop(0x0402, i16(17)), prop(0x0420, i16(37))))
    held += [
        obj(BOND, 11, ends(1, 2), prop(0x0600, i16(2)), prop(0x0603, i16(257))),
        obj(BOND, 12, ends(2, 3)),
        obj(BOND, 13, ends(3, 4), prop(0x0600, i16(2)), prop(0x0603, i16(258))),
        obj(BOND, 14, ends(4, 5)),
        obj(BOND, 15, ends(5, 6)),
        obj(BOND, 16, ends(6, 1)),
        obj(BOND, 17, ends(2, 7), prop(0x0601, i16(6)), prop(0x0301, u16(4))),
    ]
    more = {1: 'Element="7" Charge="1" NumHydrogens="1"'}
    xml = "".join(f'<n id="{i}" p="{x} {y}" {more.get(i, "")}/>' for i, (x, y) in enumerate(HEX, 1))
    xml += '<n id="7" p="134.5 80" Element="17" Isotope="37"/>'
    xml += '<b id="11" B="1" E="2" Order="2" DoublePosition="Right"/><b id="12" B="2" E="3"/><b id="13" B="3" E="4" Order="2" DoublePosition="Left"/>'
    xml += '<b id="14" B="4" E="5"/><b id="15" B="5" E="6"/><b id="16" B="6" E="1"/><b id="17" B="2" E="7" Display="WedgeBegin" color="4"/>'
    return obj(FRAGMENT, 50, *held), f'<fragment id="50">{xml}</fragment>'


def pair(i, x):
    return obj(FRAGMENT, i, obj(NODE, i + 1, place(x, 50)), obj(NODE, i + 2, place(x + 20, 50)), obj(BOND, i + 3, ends(i + 1, i + 2))), (
        f'<fragment id="{i}"><n id="{i + 1}" p="{x} 50"/><n id="{i + 2}" p="{x + 20} 50"/><b id="{i + 3}" B="{i + 1}" E="{i + 2}"/></fragment>'
    )


def scheme():
    """Two structures, a plus, an arrow with words of several looks over it, a turned text, and the step that names them."""
    (a, a_xml), (b, b_xml), (c, c_xml) = pair(20, 0), pair(30, 60), pair(40, 160)
    held = [
        a, b, c,
        obj(TEXT, 5, place(36, 53), box(36, 45, 44, 55), words((b"+", 3, 0, 12, 3))),
        obj(GRAPHIC, 6, box(100, 50, 150, 50), prop(0x0A00, i16(1)), prop(0x0A02, i16(8)), prop(0x0A01, i16(1))),
        obj(TEXT, 7, place(105, 40), box(105, 20, 145, 44), prop(0x080C, i8(1)), prop(0x0703, i16(40)), words((b"Qq", 3, 1, 12, 3), (b"2", 3, 32, 12, 3), (b"\r\xb5x", 4, 2, 12, 5))),
        obj(TEXT, 8, box(105, 60, 145, 70), prop(0x0205, coord(90)), prop(0x0701, i8(-1)), plain(b"yy")),
        obj(STEP, 9, prop(0x0C01, u32(20, 30)), prop(0x0C02, u32(40)), prop(0x0C03, u32(5)), prop(0x0C04, u32(6)), prop(0x0C00, u32(21, 41))),
    ]
    xml = (
        f'{a_xml}{b_xml}{c_xml}<t id="5" p="36 53" BoundingBox="36 45 44 55"><s font="3" face="0" size="12" color="3">+</s></t>'
        '<graphic id="6" BoundingBox="100 50 150 50" GraphicType="Line" ArrowType="Equilibrium" LineType="Dashed"/>'
        '<t id="7" p="105 40" BoundingBox="105 20 145 44" CaptionJustification="Center" WordWrapWidth="40"><s font="3" face="1" size="12" color="3">Qq</s>'
        '<s font="3" face="32" size="12" color="3">2</s><s font="4" face="2" size="12" color="5">\n\u00b5x</s></t>'
        '<t id="8" BoundingBox="105 60 145 70" RotationAngle="90" Justification="Right"><s>yy</s></t>'
        '<step id="9" ReactionStepReactants="20 30" ReactionStepProducts="40" ReactionStepPlusses="5" ReactionStepArrows="6" ReactionStepAtomMap="21 41"/>'
    )
    return b"".join(held), xml


def shapes():
    """Lines, arrows, rectangles, circles and brackets, and some that are only read nearly or not at all."""
    rows = [
        (0x0A01, 2, 'GraphicType="Line" LineType="Bold"', 1),
        (0x0A02, 2, 'GraphicType="Line" ArrowType="FullHead"', 1),
        (0x0A02, 4, 'GraphicType="Line" ArrowType="Resonance"', 1),
        (0x0A02, 17, 'GraphicType="Line" ArrowType="HalfHead Hollow"', 1),
        (0x0A02, 128, 'GraphicType="Line" ArrowType="Dipole"', 1),
        (0x0A03, 1, 'GraphicType="Rectangle" RectangleType="RoundEdge"', 3),
        (0x0A03, 24, 'GraphicType="Rectangle" RectangleType="Filled Dashed" color="4"', 3),
        (0x0A04, 9, 'GraphicType="Oval" OvalType="Circle Dashed"', 4),
        (0x0A04, 0, 'GraphicType="Oval"', 4),
        (0x0A06, 0, 'GraphicType="Bracket" BracketType="RoundPair"', 6),
        (0x0A06, 2, 'GraphicType="Bracket" BracketType="CurlyPair"', 6),
        (0x0A06, 5, 'GraphicType="Bracket" BracketType="Round"', 6),
        (0x0A07, 1, 'GraphicType="Symbol" SymbolType="Electron"', 7),
        (0x0A07, 7, 'GraphicType="Symbol" SymbolType="DoubleDagger" color="4"', 7),
    ]
    held, xml = [], ""
    for n, (tag, value, text, kind) in enumerate(rows):
        at = (n * 30, 10.5, n * 30 + 20, 30.25)
        more = prop(0x0301, u16(4)) if "color" in text else b""
        held.append(obj(GRAPHIC, n + 1, box(*at), prop(0x0A00, i16(kind)), prop(tag, i16(value)), more))
        xml += f'<graphic id="{n + 1}" BoundingBox="{at[0]} {at[1]} {at[2]} {at[3]}" {text}/>'
    held.append(obj(GRAPHIC, 40, box(0, 60, 50, 60), prop(0x0A00, i16(1)), prop(0x0A02, i16(2)), prop(0x0207, coord(0, 60, 0)), prop(0x0208, coord(50, 60, 0))))
    xml += '<graphic id="40" BoundingBox="0 60 50 60" GraphicType="Line" ArrowType="FullHead" Head3D="0 60 0" Tail3D="50 60 0"/>'
    return b"".join(held), xml


def query():
    """A list of elements, one of elements not meant, a group's label, limits, a bond to any of three atoms, and bonds
    of several orders; in a group."""
    held = [
        obj(NODE, 1, place(0, 0), prop(0x0400, i16(2)), prop(0x0403, i16(-2) + u16(9, 17)), prop(0x0425, i8(0)), prop(0x0438, i8(0))),
        obj(NODE, 2, place(20, 0), prop(0x0400, i16(5)), obj(TEXT, 3, place(18, 3), box(18, -5, 40, 5), words((b"Zz", 3, 0, 10, 4), (b"3", 3, 32, 10, 4)))),
        obj(NODE, 4, place(0, 20), prop(0x0400, i16(2)), prop(0x0403, i16(3) + u16(7, 8, 16)), prop(0x0424), prop(0x0446, i8(4)), prop(0x0447, u16(1)), prop(0x0441, i16(1) + u16(4) + u16(0) + b"Xq")),
        obj(NODE, 5, place(20, 20), prop(0x0422, i8(2)), prop(0x0439, u16(0) + b"4"), prop(0x043F, i8(3)), prop(0x0423, i8(0))),
        obj(NODE, 6, place(20, 40), prop(0x0400, i16(11)), prop(0x0432, u16(3) + u32(1, 4, 5))),
        obj(NODE, 7, place(40, 40)),
        obj(BOND, 11, ends(1, 2), prop(0x0600, i16(3)), prop(0x0606, i8(1))),
        obj(BOND, 12, ends(1, 4), prop(0x0600, i16(0x1000)), prop(0x0607, i8(0))),
        obj(BOND, 13, ends(4, 5), prop(0x0600, i16(5))),
        obj(BOND, 14, ends(6, 7), prop(0x0601, i16(9))),
        obj(BOND, 15, ends(5, 2), prop(0x0600, i16(-1))),
        prop(0x0500, i8(1)), prop(0x0501, i8(0)),
    ]
    xml = (
        '<n id="1" p="0 0" NodeType="ElementList" ElementList="NOT 9 17" RingBondCount="NoRingBonds" Translation="Equal"/>'
        '<n id="2" p="20 0" NodeType="Fragment"><t id="3" p="18 3" BoundingBox="18 -5 40 5"><s font="3" face="0" size="10" color="4">Zz</s><s font="3" face="32" size="10" color="4">3</s></t></n>'
        '<n id="4" p="0 20" NodeType="ElementList" ElementList="7 8 16" ImplicitHydrogens="yes" EnhancedStereoType="And" EnhancedStereoGroupNum="1" GenericList="Xq"/>'
        '<n id="5" p="20 20" Radical="Doublet" AtomNumber="4" IsotopicAbundance="Enriched" FreeSites="0"/>'
        '<n id="6" p="20 40" NodeType="VariableAttachment" Attachments="1 4 5"/><n id="7" p="40 40"/>'
        '<b id="11" B="1" E="2" Order="1 2" Topology="Ring"/><b id="12" B="1" E="4" Order="dative" RxnParticipation="Unspecified"/>'
        '<b id="13" B="4" E="5" Order="1 3"/><b id="14" B="6" E="7" Display="HollowWedgeBegin"/><b id="15" B="5" E="2"/>'
    )
    return obj(GROUP, 90, obj(FRAGMENT, 80, *held)), f'<group id="90"><fragment id="80" Racemic="yes" Absolute="no">{xml}</fragment></group>'


def thing(tag, name, i, given, *inside):
    """One object in both forms: `given`, its properties, each a tag, its bytes, its XML name and its XML text."""
    held = obj(tag, i, *(prop(t, data) for t, data, _, _ in given), *(b for b, _ in inside))
    says = " ".join(f'{n}="{text}"' for _, _, n, text in given)
    return held, f'<{name} id="{i}" {says}>' + "".join(x for _, x in inside) + f"</{name}>"


def atom(i, x, y, *given, inside=()):
    return thing(NODE, "n", i, [(0x0200, coord(y, x), "p", f"{x} {y}"), *given], *inside)


def link(i, a, b, *given):
    return thing(BOND, "b", i, [(0x0604, u32(a), "B", a), (0x0605, u32(b), "E", b), *given])


def id_list(tag, name, *held):
    return tag, u32(*held), name, " ".join(map(str, held))


def shown(i, letters):
    return obj(TEXT, i, plain(letters.encode())), f'<t id="{i}"><s>{letters}</s></t>'


def together(*things):
    return b"".join(b for b, _ in things), "".join(x for _, x in things)


A_FRAGMENT, A_NICKNAME, A_WAY_OUT = ((0x0400, i16(n), "NodeType", name) for n, name in ((5, "Fragment"), (4, "Nickname"), (12, "ExternalConnectionPoint")))


def behind():
    """A label between two atoms, and behind it a chain whose ways out are named from the right to the left, with a label
    of its own that stands for two atoms and a wedge; and a label whose structure tells no way out. In a structure of its own
    a label with a charge that the atom behind it has, and one of an R with a raised number beside another letter."""
    deeper = thing(
        FRAGMENT, "fragment", 60, [], atom(61, 120, 80, (0x0402, i16(16), "Element", 16)), atom(62, 120, 60, (0x0402, i16(9), "Element", 9)),
        atom(63, 120, 100, A_WAY_OUT), link(64, 61, 63), link(65, 61, 62, (0x0601, i16(6), "Display", "WedgeBegin")),
    )
    chain = thing(
        FRAGMENT, "fragment", 40, [id_list(0x0505, "ConnectionOrder", 45, 44)],
        atom(41, 110, 100), atom(42, 130, 100, (0x0402, i16(8), "Element", 8)), atom(43, 120, 80, A_NICKNAME, inside=(shown(46, "Zz"), deeper)),
        atom(44, 90, 100, A_WAY_OUT), atom(45, 150, 100, A_WAY_OUT), link(51, 44, 41), link(52, 41, 42), link(53, 42, 45), link(54, 41, 43),
    )
    lost = thing(FRAGMENT, "fragment", 70, [], atom(71, 0, 0))
    charge = 0x0421, i8(-1), "Charge", -1
    ion = thing(FRAGMENT, "fragment", 84, [], atom(85, 110, 140, (0x0402, i16(8), "Element", 8), charge), atom(86, 90, 140, A_WAY_OUT), link(87, 85, 86))
    raised = obj(TEXT, 89, words(*((letters, 3, face, 10, 3) for letters, face in ((b"R", 0), (b"2", 64), (b"N", 0))))), '<t id="89"><s face="0">R</s><s face="64">2</s><s face="0">N</s></t>'
    other = thing(
        FRAGMENT, "fragment", 80, [], atom(81, 90, 140), atom(82, 110, 140, A_FRAGMENT, charge, inside=(shown(83, "Yy"), ion)), atom(88, 90, 160, A_NICKNAME, inside=(raised,)),
        link(90, 81, 82), link(91, 81, 88),
    )
    return together(thing(
        FRAGMENT, "fragment", 1, [], atom(2, 90, 100), atom(3, 120, 100, A_FRAGMENT, id_list(0x0431, "BondOrdering", 6, 5), inside=(shown(7, "Xy"), chain)), atom(4, 150, 100),
        link(5, 2, 3), link(6, 3, 4), atom(8, 150, 80, A_FRAGMENT, inside=(shown(9, "Qq"), lost)), link(10, 4, 8),
    ), other)


def bracket(i, sort, name, left, top, right, bottom, *given, inside=()):
    place = (0x0204, coord(top, left, bottom, right), "BoundingBox", f"{left} {top} {right} {bottom}")
    return thing(GRAPHIC, "graphic", i, [place, (0x0A00, i16(6), "GraphicType", "Bracket"), (0x0A06, i16(sort), "BracketType", name), *given], *inside)


def use(n):
    """What brackets are for, by its number."""
    return 0x0A24, i8(n), "BracketUsage", USES[n]


def bracketed(i, held, use, *graphics, inside=()):
    ends = [thing(0x8018, "bracketattachment", i + n, [(0x0A2B, u32(g), "GraphicID", g)]) for n, g in enumerate(graphics, 1)]
    return thing(0x8017, "bracketedgroup", i, [id_list(0x0A27, "BracketedObjectIDs", *held), *use], *ends, *inside)


# (in the order of their numbers, 0 to 18)
USES = (
    "Unspecified Unused1 Unused2 SRU Monomer Mer Copolymer CopolymerAlternating CopolymerRandom CopolymerBlock Crosslink Graft Modification Component "
    "MixtureUnordered MixtureOrdered MultipleGroup Generic Anypolymer"
).split()


def label(words):
    return 0x0A2A, plain(words.encode())[4:], "SRULabel", words


def uses():
    """Two atoms in a group for each use there is, whose brackets are nowhere; and round the same two, brackets that say of
    a repeating unit what the groups they are of do not: head to head, turned, and either way, with a label, or with none
    and the letter n in a tag of theirs; a part there one and a half times; and the second part of a mixture."""
    pattern = [(0x0A25, i8(n), "PolymerRepeatPattern", name) for n, name in enumerate(("HeadToTail", "HeadToHead", "EitherUnknown"))]
    tag = thing(0x8011, "objecttag", 90, [(0x0008, plain(b"x")[4:], "Name", "x")], shown(91, "n"))
    return together(
        thing(FRAGMENT, "fragment", 1, [], atom(2, 40, 0), atom(3, 60, 0), link(4, 2, 3)),
        *(bracketed(100 + n, (2, 3), [use(n)]) for n in range(19)),
        bracket(21, 1, "SquarePair", 30, -10, 70, 10, use(3), pattern[1], (0x0A26, i8(2), "PolymerFlipType", "Flip"), inside=[tag]),
        bracket(22, 0, "RoundPair", 30, -10, 70, 10, use(3), pattern[2]),
        bracketed(40, (2, 3), [], 21), bracketed(50, (2, 3), [label("m"), pattern[0]], 22),
        bracketed(60, (2, 3), [use(16), (0x0A28, struct.pack("<d", 1.5), "RepeatCount", "1.5")]),
        bracketed(70, (2, 3), [use(13), (0x0A29, i16(2), "ComponentOrder", "2")]),
    )


def brackets():
    """A row of four atoms: the middle two in a pair of brackets, there three times; all of them in two single ones, a
    polymer's unit; and a group whose brackets are nowhere."""
    times = [(0x0A24, i8(16), "BracketUsage", "MultipleGroup"), (0x0A28, struct.pack("<d", 3), "RepeatCount", "3")]
    row = thing(FRAGMENT, "fragment", 1, [], *(atom(n, 20 * n, 0) for n in (2, 3, 4, 5)), *(link(n + 10, n, n + 1) for n in (2, 3, 4)))
    inner = bracketed(30, (3, 4), times, 21, 21)
    return together(
        row, bracket(21, 1, "SquarePair", 50, -10, 90, 10),
        bracket(22, 5, "Round", 30, -20, 30, 20, (0x0A24, i8(3), "BracketUsage", "SRU")), bracket(23, 5, "Round", 110, -20, 110, 20),
        bracketed(40, (1,), [], 22, 23, inside=[inner]), bracketed(50, (2,), []),
    )


def alternatives():
    """An atom named R1, and in a group the box of what that may be: a name in a frame, and two structures. An atom named
    G, which names no box; one that holds two alternatives itself; and a box of a structure with two ways out, whose name
    has no frame."""
    def kind(n, name):
        return 0x0400, i16(n), "NodeType", name

    def one(i, x, y, *more):
        return thing(FRAGMENT, "fragment", i, [], atom(i + 1, x, y), atom(i + 2, x + 20, y, A_WAY_OUT), link(i + 3, i + 1, i + 2), *more)

    frame = (0x0B00, coord(20, 0, 30, 70), "TextFrame", "0 20 70 30")
    first = thing(0x800A, "altgroup", 20, [frame, (0x0B02, i16(1), "Valence", 1)], shown(21, "R1"), one(30, 0, 60), one(40, 50, 60))
    second = thing(0x800A, "altgroup", 50, [(0x0B02, i16(2), "Valence", 2)], shown(51, "G"), one(60, 100, 60, atom(65, 80, 60, A_WAY_OUT), link(66, 61, 65)))
    held = atom(8, 60, 0, kind(8, "AnonymousAlternativeGroup"), inside=(shown(9, "Xy"), one(70, 60, 0), one(80, 60, 0)))
    chain = thing(
        FRAGMENT, "fragment", 1, [], atom(2, 0, 0), atom(3, 20, 0, kind(9, "NamedAlternativeGroup"), (0x0434, u32(20), "AltGroupID", 20), inside=(shown(4, "R1"),)), link(5, 2, 3),
        atom(6, 40, 0, kind(9, "NamedAlternativeGroup"), (0x0434, u32(99), "AltGroupID", 99), inside=(shown(7, "G"),)), link(10, 3, 6), held, link(11, 6, 8),
    )
    return together(chain, thing(GROUP, "group", 12, [], first), second)


def pages():
    """Three pages, the middle one with nothing on it: a mapped pair of atoms on each of the others, by the same ids, and on
    the last a line of words above it. (Whoever takes this puts the first page's start before it, and an end after.)"""
    (a, a_xml), step = pair(20, 0), thing(STEP, "step", 9, [id_list(0x0C00, "ReactionStepAtomMap", 21, 22)])
    above = obj(TEXT, 5, box(0, 30, 20, 40), plain(b"Xx")), '<t id="5" BoundingBox="0 30 20 40"><s>Xx</s></t>'
    between = END + u16(PAGE) + u32(901) + END + u16(PAGE) + u32(902), '</page><page id="901"></page><page id="902">'
    return together((a, a_xml), step, between, above, (a, a_xml), step)


def newer():
    """Arrows of the newer kind: one alone, a dashed one of a dipole, one that may be crossed out, one given in both forms,
    a curved one and one with no tail; curves with a head and with none; a picture; and an arc given as a curve too."""
    def ends(x, y, z=0):
        return (0x0207, coord(x + 30, y, z), "Head3D", f"{x + 30} {y} {z}"), (0x0208, coord(x, y, z), "Tail3D", f"{x} {y} {z}")

    def arrow(i, *given):
        return thing(0x8027, "arrow", i, given)

    def graphic(i, box, *given):
        left, top, right, bottom = box
        return thing(GRAPHIC, "graphic", i, [(0x0204, coord(top, left, bottom, right), "BoundingBox", " ".join(map(str, box))), *given])

    line, arc = ((0x0A00, i16(n), "GraphicType", name) for n, name in ((1, "Line"), (2, "Arc")))
    equilibrium, whole = ((0x0A02, i16(n), "ArrowType", name) for n, name in ((8, "Equilibrium"), (2, "FullHead")))
    points = struct.pack("<h", 3) + coord(0, 0, 9, 9, 0, 18)
    return together(
        arrow(1, *ends(0, 0, 5)), arrow(2, *ends(40, 0), (0x0A3A, i8(1), "Dipole", "yes"), (0x0A01, i16(1), "LineType", "Dashed")),
        arrow(3, *ends(80, 0), (0x0A3B, i8(2), "NoGo", "2"), (0x0A35, i16(2), "ArrowheadHead", "Full")),
        graphic(4, (0, 40, 30, 40), line, equilibrium, (0x0012, u32(5), "SupersededBy", 5)), arrow(5, *ends(0, 40)),
        arrow(6, *ends(40, 40), (0x0A21, i16(900), "AngularSize", 90)), arrow(7, ends(80, 40)[0]),
        *(thing(0x8008, "curve", i, [(0x0A08, i16(kind), "CurveType", kind), (0x0A23, points, "CurvePoints", "0 0 9 9 18 0")]) for i, kind in ((8, 9), (9, 2))),
        thing(0x8009, "embeddedobject", 10, [(0x0204, coord(0, 0, 9, 9), "BoundingBox", "0 0 9 9"), (0x0A70, b"made up", "PNG", "6d616465207570")]),
        graphic(11, (0, 60, 30, 60), arc, whole, (0x0012, u32(12), "SupersededBy", 12)), thing(0x8008, "curve", 12, [(0x0A08, i16(8), "CurveType", 8)]),
    )


def by_what_they_hold():
    """Arrows in objects of made-up numbers, and in one of a kind that is not read: their heads at either end, one in a group,
    one that a line names as its newer form, one that a line has the ends of. Two lines on the same ends; and an object that
    shows nothing. In XML, where a thing has a name, each arrow is called one."""
    def ends(head, tail, y):
        return (0x0207, coord(head, y, 0), "Head3D", f"{head} {y} 0"), (0x0208, coord(tail, y, 0), "Tail3D", f"{tail} {y} 0")

    def line(i, y, *given):
        return thing(GRAPHIC, "graphic", i, [(0x0A00, i16(1), "GraphicType", "Line"), (0x0204, coord(y, 0, y, 30), "BoundingBox", f"0 {y} 30 {y}"), *given])

    whole, equilibrium = ((0x0A02, i16(n), "ArrowType", name) for n, name in ((2, "FullHead"), (8, "Equilibrium")))
    dipole, dashed = (0x0A3A, i8(1), "Dipole", "yes"), (0x0A01, i16(1), "LineType", "Dashed")
    return together(
        thing(MADE_UP, "arrow", 1, [*ends(30, 0, 0), dipole, dashed]), thing(OTHER, "arrow", 2, [(0x0301, u16(4), "color", 4), *ends(0, 30, 20)]), thing(SPECTRUM, "arrow", 3, [*ends(30, 0, 40), dipole]),
        line(4, 60, whole, (0x0012, u32(5), "SupersededBy", 5)), thing(MADE_UP, "arrow", 5, ends(0, 30, 60)), thing(OTHER, "arrow", 7, ends(30.005, 0, 80)), line(6, 80, equilibrium),
        line(8, 100), line(9, 100), thing(OTHER, "madeup", 10, [], thing(MADE_UP, "other", 11, [(0x0009, u16(0) + b"a", "Comment", "a")])),
        thing(GROUP, "group", 12, [], thing(OTHER, "arrow", 13, ends(0, 30, 120))),
    )


def curve(i, kind, at, *more):
    return thing(0x8008, "curve", i, [(0x0A08, i16(kind), "CurveType", kind), (0x0A23, u16(len(at)) + coord(*(n for x, y in at for n in (y, x))), "CurvePoints", " ".join(f"{x} {y}" for x, y in at)), *more])


def curves():
    """Curves of each kind that is put down, and of some that are not; and arcs with a head, whose ends are given and not.
    Beside two atoms that make the middle of the page the drawing's."""
    def arc(i, *more):
        return thing(GRAPHIC, "graphic", i, [(0x0A00, i16(2), "GraphicType", "Arc"), (0x0A02, i16(2), "ArrowType", "FullHead"), (0x0204, coord(0, 0, 0, 30), "BoundingBox", "0 0 30 0"), *more])

    arch, ends = [(0, 0), (0, -40), (60, -40.5), (60, 0)], ((0x0207, coord(30, 0, 0), "Head3D", "30 0 0"), (0x0208, coord(0, -30, 0), "Tail3D", "0 -30 0"))
    return together(
        thing(FRAGMENT, "fragment", 1, [], atom(2, -100, -100), atom(3, 100, 100)), curve(4, 0, arch, (0x0301, u16(4), "color", 4)), curve(5, 6, arch + [(60, 9), (30, 9.25), (0, 0)]),
        curve(6, 1, arch), curve(7, 8, arch, (0x0301, u16(5), "color", 5)), curve(8, 64, arch), curve(9, 26, arch), curve(10, 12, arch + arch[2::-1]),
        curve(11, 128, arch), curve(12, 9, arch), curve(13, 0, arch[:3]), curve(14, 0, arch, (0x0A37, i16(2), "FillType", 2), (0x0A35, i16(1), "ArrowheadHead", "None")), curve(15, 72, arch),
        arc(16, *ends, (0x0A21, i16(900), "AngularSize", 90)), arc(17),
    )


def far_out():
    """A chain of bonds 2 points long, and a structure, a line and words 30000 points from it, one way or another; and a
    structure beside the chain with one atom as far away."""
    chain = thing(FRAGMENT, "fragment", 1, [], *(atom(n, 2 * n, 0) for n in (2, 3, 4, 5)), *(link(n + 10, n, n + 1) for n in (2, 3, 4)))
    line = (0x0204, coord(0, 0, -30000, 0), "BoundingBox", "0 0 0 -30000"), (0x0A00, i16(1), "GraphicType", "Line")
    words = obj(TEXT, 40, box(0, 30000, 9, 30009), plain(b"Xx")), '<t id="40" BoundingBox="0 30000 9 30009"><s>Xx</s></t>'
    stretched = thing(FRAGMENT, "fragment", 50, [], atom(51, 4, 4), atom(52, 6, 4), atom(53, 30000, 4), link(54, 51, 52), link(55, 52, 53))
    return together(chain, thing(FRAGMENT, "fragment", 20, [], atom(21, 30000, 0)), stretched, thing(GRAPHIC, "graphic", 30, line), words)


def ordinary():
    """A small scheme as one is usually drawn: a methoxy group on a bold bond, with its structure, whose way out is bold too;
    R with a number; two double bonds, one with its side set by hand; an arrow the older form gives as a line, with its
    head at the newer one's tail; one known by its two points alone; one with no head; and words with a formula in them."""
    bold, double = (0x0601, i16(5), "Display", "Bold"), (0x0600, i16(2), "Order", "2")
    label = thing(TEXT, "t", 30, [(0x0705, i8(1), "LabelAlignment", "Left")], (plain(b"OMe"), "<s>OMe</s>"))
    methoxy = thing(
        FRAGMENT, "fragment", 31, [], atom(32, 0, 0, A_WAY_OUT), atom(33, 20, 0, (0x0402, i16(8), "Element", 8)), atom(34, 40, 0), link(35, 32, 33, bold), link(36, 33, 34),
    )
    generic = (0x0400, i16(7), "NodeType", "GenericNickname"), (0x0433, u16(0) + b"R", "GenericNickname", "R")

    def line(i, y, *given):
        return thing(GRAPHIC, "graphic", i, [(0x0A00, i16(1), "GraphicType", "Line"), (0x0204, coord(y, 60, y, 100), "BoundingBox", f"60 {y} 100 {y}"), *given])

    def arrow(i, y, *given):
        return thing(0x8027, "arrow", i, [(0x0207, coord(60, y, 0), "Head3D", f"60 {y} 0"), (0x0208, coord(100, y, 0), "Tail3D", f"100 {y} 0"), *given])

    return together(
        thing(
            FRAGMENT, "fragment", 1, [], atom(2, 0, 0), atom(3, 20, 0, A_FRAGMENT, inside=(label, methoxy)), atom(4, 0, 20, *generic, inside=(shown(37, "R2"),)), atom(5, 0, -20),
            link(6, 2, 3, bold), link(7, 2, 4, double, (0x0603, i16(1), "DoublePosition", 1)), link(8, 2, 5, double, (0x0603, i16(258), "DoublePosition", "Left")),
        ),
        line(10, 0, (0x0012, u32(11), "SupersededBy", 11)), arrow(11, 0, (0x0A35, i16(1), "ArrowheadHead", "None"), (0x0A36, i16(2), "ArrowheadTail", "Full")),
        line(12, 20, (0x0A02, i16(2), "ArrowType", "FullHead")), arrow(13, -20, (0x0A35, i16(1), "ArrowheadHead", "None")),
        thing(TEXT, "t", 14, [(0x0200, coord(20, 0), "p", "0 20")], (words((b"R = N", 3, 0, 12, 3), (b"3", 3, 96, 12, 3)), '<s font="3" size="12" face="0" color="3">R = N</s><s font="3" size="12" face="96" color="3">3</s>')),
    )


def sides():
    """Words set to each side, of one line and of two, with a box and without, turned ones, and some set as is best or
    automatically; 100 points by 100."""
    left, right, centre, full, best, auto = (
        [(0x080C, i8(n), "CaptionJustification", name)] for n, name in ((0, "Left"), (-1, "Right"), (1, "Center"), (2, "Full"), (6, "Best"), (5, "Auto"))
    )
    turned = [*left, (0x0205, coord(90), "RotationAngle", 90 * 65536)]

    def piece(i, x, y, letters, side, *box):
        at = [(0x0204, coord(box[1], box[0], box[3], box[2]), "BoundingBox", " ".join(map(str, box)))] if box else []
        return thing(TEXT, "t", i, [(0x0200, coord(y, x), "p", f"{x} {y}"), *at, *side], (plain(letters.encode().replace(b"\n", b"\r")), f"<s>{letters}</s>"))

    return together(
        piece(1, 0, 10, "ab", left, 0, 0, 40, 12), piece(2, 0, 30, "ab\ncdef", left, 0, 20, 40, 44), piece(3, 20, 60, "ab\ncdef", centre, 0, 50, 40, 74),
        piece(4, 100, 10, "ab\ncdef", right, 60, 0, 100, 24), piece(5, 60, 40, "abcd", left), piece(6, 80, 60, "abcd", centre),
        piece(7, 60, 64, "ab", turned, 60, 64, 100, 100), piece(8, 0, 90, "ab\ncdef", full, 0, 84, 40, 100), piece(9, 100, 60, "ab\ncd", right),
        piece(10, 45, 90, "ab\ncd", best, 44, 80, 58, 100), piece(11, 60, 80, "ab\ncd", auto), piece(12, 80, 95, "ab", best, 80, 84, 94, 98),
    )


DRAWINGS = {"words to each side": sides, "newer arrows": newer, "arrows told by what they hold": by_what_they_hold, "curves": curves, "far out": far_out, "an ordinary scheme": ordinary, "a ring": ring, "pages": pages, "a scheme": scheme, "shapes": shapes, "a query": query, "behind labels": behind, "brackets": brackets, "uses of brackets": uses, "alternatives": alternatives}


def to_xml(text):
    return decode.decode("points", text)


def raw(data, kind="cdx"):
    return worker.answer(json.dumps({"id": 1, "op": "read", "kind": kind, "name": "a.cdx", "bytes": base64.b64encode(data).decode()}))


class Bytes(Reading):
    def taken(self, data):
        """(the same look at a drawing, by Meno's table of what one may hold, whichever form it came in)"""
        if isinstance(data, str):
            return super().taken(data)
        self.answered = raw(data)
        self.assertTrue(self.answered["ok"], self.answered)
        given, was = self.answered, worker.answer
        worker.answer = lambda _: given
        try:
            return super().taken("")
        finally:
            worker.answer = was

    def page(self, *items, document=BOND_LENGTH):
        return self.taken(file(*items, document=document))

    def model(self, *items, document=b""):
        return from_bytes.read(file(*items, document=document))

    def props(self, *properties):
        """What a node with these properties holds in the model."""
        return self.model(obj(NODE, 1, *properties)).document.children[0].children[0].props


class Protocol(Bytes):
    def test_probe_tells_the_kind_by_its_signature(self):
        def yes(head):
            return worker.answer(json.dumps({"id": 1, "op": "probe", "kind": "cdx", "bytes": base64.b64encode(head).decode()}))["result"]["yes"]

        self.assertTrue(yes(file()[:64]))
        self.assertTrue(yes(HEADER))
        self.assertFalse(yes(HEADER[1:]))
        self.assertFalse(yes(b""))

    def test_the_manifest_s_mark_is_the_signature(self):
        kinds = {k["id"]: k for k in json.loads((FOLDER / "manifest.json").read_text(encoding="utf-8"))["kinds"]}
        self.assertEqual((kinds["cdx"]["bytes"], kinds["cdx"]["gives"]), (True, "drawing"))
        self.assertEqual([m["text"].encode() for m in kinds["cdx"]["marks"]], [HEADER[:8]])
        self.assertEqual(from_bytes.SIGNATURE, HEADER[:8])

    def test_what_is_no_such_file_is_refused_in_words(self):
        for data, error in ((b"", "The file is empty."), (b"<CDXML/>", "The file is no CDX document."), (HEADER + END, "The file is no CDX document."), (HEADER + prop(0x4001, b"no"), "The file is no CDX document."),
            (HEADER + obj(0x8ABC, 1), "The file is no CDX document."), (HEADER, "The file breaks off at byte 28, before a page of it."), (HEADER + obj(0x8000, 0) + END, "The file holds no page.")):
            self.assertEqual(raw(data)["error"], error)
        a = worker.answer(json.dumps({"id": 1, "op": "read", "kind": "cdx", "bytes": "no!"}))
        self.assertEqual(a["error"], "The file's bytes did not come as base64.")


class BothForms(Bytes):
    def test_one_drawing_in_both_forms_is_one_record_and_one_account(self):
        for name, drawing in DRAWINGS.items():
            with self.subTest(name):
                held, xml = drawing()
                d, notes = self.taken(file(held, document=TABLES))
                other, others = self.taken(paper(xml, XML_SETTINGS, XML_TABLES))
                self.assertEqual(d, other)
                self.assertEqual(notes, others)

    def test_the_ring_as_worked_out_by_hand(self):
        d, notes = self.taken(file(ring()[0], document=TABLES))
        self.assertEqual((notes, len(d["atoms"]), len(d["bonds"])), ([], 7, 7))
        # (five of its bonds are 17.25 along and 10 down, two 20 down)
        self.assertAlmostEqual(d["bondPt"], (17.25**2 + 10**2) ** 0.5)
        nitrogen, chlorine = d["atoms"][0], d["atoms"][6]
        self.assertEqual((nitrogen["el"], nitrogen["charge"], nitrogen["hydrogens"]), ("N", 1, 1))
        self.assertEqual((chlorine["el"], chlorine["isotope"]), ("Cl", 37))
        self.assertEqual([b.get("doubleMode") for b in d["bonds"]], ["right", None, "left", None, None, None, None])
        self.assertEqual(d["bonds"][6], {"id": 7, "a": 2, "b": 7, "order": 1, "stereo": "up", "narrow": 2, "color": "#ff0000"})

    def test_the_ordinary_scheme_as_worked_out_by_hand(self):
        held, _ = ordinary()
        d, notes = self.taken(file(held, document=TABLES))
        # (nothing of it is lost, and nothing is said)
        self.assertEqual(notes, [])
        self.assertEqual([(a["el"], a.get("labelSide"), a.get("rgroups")) for a in d["atoms"]], [("C", None, None), ("OMe", "right", None), ("R#", None, [2]), ("C", None, None)])
        self.assertEqual([a["el"] for a in d["atoms"][1]["abbrev"]["atoms"]], ["O", "C"])
        self.assertEqual(d["atoms"][1]["abbrev"]["attach"], [0])
        self.assertEqual([(b["order"], b.get("display"), b.get("doubleMode")) for b in d["bonds"]], [(1, "bold", None), (2, None, None), (2, None, "left")])
        # (to its tail, at the right; and to its first point, at the left)
        self.assertEqual([(a["angle"], a["length"], a.get("heads")) for a in d["arrows"]], [(0, 3.6, None), (math.pi, 3.6, None)])
        self.assertEqual([s["kind"] for s in d["shapes"]], ["line"])
        self.assertEqual([(c["text"], c["marks"]) for c in d["captions"]], [("R = N3", [{"from": 5, "to": 6, "script": "sub"}])])
        # (the same where the document's own tag does not come first)
        for head in (HEADER, HEADER[:22] + u16(0x8000) + u32(1)):
            self.assertEqual(self.taken(head + TABLES + obj(PAGE, 900, held) + END), (d, notes))

    def test_the_scheme_s_mapped_atoms(self):
        d, _ = self.taken(file(scheme()[0], document=TABLES))
        self.assertEqual([a.get("map") for a in d["atoms"]], [1, None, None, None, 1, None])

    def test_the_query_s_group_of_enhanced_stereo(self):
        d, _ = self.taken(file(query()[0], document=TABLES))
        self.assertEqual([a.get("stereoGroup") for a in d["atoms"]], [None, None, {"kind": "and", "n": 1}, None, None, None])

    def test_the_groups_in_brackets_as_worked_out_by_hand(self):
        d, notes = self.taken(file(brackets()[0], document=TABLES))
        self.assertEqual([(s["x0"], s["x1"], s.get("round"), s["around"]) for s in d["shapes"]], [(-1.8, 1.8, None, [2, 3]), (-3.6, 3.6, True, [1, 2, 3, 4])])
        self.assertEqual(d["groups"], [
            {"id": 1, "atoms": [1, 2, 3, 4], "kind": "unit", "count": "n", "round": True, "shapes": [2]}, {"id": 2, "atoms": [2, 3], "kind": "times", "count": "3", "in": 1, "shapes": [1]},
        ])
        self.assertEqual([(n["what"], n["count"], n.get("on")) for n in notes], [("group whose brackets are not drawn", 1, None)])

    def test_the_uses_of_brackets_as_worked_out_by_hand(self):
        d, notes = self.taken(file(uses()[0], document=TABLES))
        self.assertTrue(all(g["atoms"] == [1, 2] for g in d["groups"]))
        self.assertEqual([g["id"] for g in d["groups"]], list(range(1, 21)))
        kinds = [{**g, "id": 0, "atoms": []} for g in d["groups"]]
        self.assertEqual([k["kind"] for k in kinds[:16]], [
            "unit", "monomer", "mer", "copolymer", "alternating", "random", "block", "crosslink", "graft", "modification", "component", "mixture", "formulation", "times", "generic", "anyPolymer",
        ])
        self.assertEqual([k.get("count") for k in kinds[:16]], ["n", *[None] * 15])
        bare = {"id": 0, "atoms": []}
        self.assertEqual(kinds[16:], [
            {**bare, "kind": "unit", "count": "n", "joined": "head-to-head", "shapes": [1]}, {**bare, "kind": "unit", "count": "m", "joined": "either", "round": True, "shapes": [2]},
            {**bare, "kind": "times", "count": "1.5"}, {**bare, "kind": "component", "order": 2},
        ])
        self.assertEqual([(n["what"], n["count"], n.get("on")) for n in notes], [
            ("groups whose brackets are not drawn", 3, None), ("how the units of a ladder polymer are turned", 1, {"shapes": [1]}), ("group in brackets whose count the file does not give", 1, {"atoms": [1]}),
        ])

    def test_the_pages_as_worked_out_by_hand(self):
        d, notes = self.taken(file(pages()[0], document=TABLES))
        self.assertEqual(([(a["x"], a["y"], a["map"]) for a in d["atoms"]], notes), ([(-0.9, 3.6, 1), (0.9, 3.6, 1), (-0.9, -3.6, 2), (0.9, -3.6, 2)], []))

    def test_the_words_to_each_side_as_worked_out_by_hand(self):
        d, notes = self.taken(file(sides()[0], document=TABLES))
        # (a point is 0.09, and the drawing's middle 50 along and 50 down)
        self.assertEqual([(c["start"]["x"], c["start"]["y"]) if "start" in c else None for c in d["captions"]], [(-4.5, 3.6), (-4.5, 1.8), None, None, (0.9, 0.9), None, None, None, None, None, (0.9, -2.7), None])
        # (without a box: letters of 12 points taken as 6 wide, a line's middle 3.6 above its foot, two lines' 3.6 below the first's)
        self.assertEqual([(c["x"], c["y"]) for c in d["captions"] if "x" in c], [(-2.7, -1.08), (2.7, 3.42), (2.7, -0.576), (2.7, -2.88), (-2.7, -3.78), (3.96, -1.224), (0.09, -3.6), (3.33, -3.69)])
        self.assertEqual([c.get("align") for c in d["captions"]], ["left", "left", None, "right", "left", None, "left", "justify", "right", "left", "left", "left"])
        # (of words set as is best their two lines may have been set another way; one line looks the same)
        self.assertEqual([(n["what"], n["count"], n["on"]) for n in notes], [("words whose exact place the file does not give", 2, {"captions": [6, 9]}), ("turned piece of text", 1, {"captions": [7]}), ("piece of text in lines whose alignment is not told", 1, {"captions": [10]})])

    def test_what_is_far_out_as_worked_out_by_hand(self):
        d, notes = self.taken(file(far_out()[0], document=TABLES))
        self.assertEqual(([a["x"] for a in d["atoms"]], "shapes" in d, "captions" in d), ([-2.7, -0.9, 0.9, 2.7], False, False))
        self.assertEqual([(n["what"], n["count"], n["how"]) for n in notes], [("structure placed too far out for a drawing", 1, "left-out"), ("structure with atoms too far apart for a drawing", 1, "left-out"), ("words, lines and shapes placed too far out for a drawing", 2, "left-out")])

    def test_the_newer_arrows_as_worked_out_by_hand(self):
        d, notes = self.taken(file(newer()[0], document=TABLES))
        self.assertEqual(([a["length"] for a in d["arrows"]], len(d.get("shapes", []))), ([2.7] * 4, 0))
        self.assertEqual([(a.get("kind"), a.get("dash")) for a in d["arrows"]], [("equilibrium", None), (None, None), ("dipole", True), (None, None)])
        self.assertEqual({n["what"]: (n["count"], n.get("on")) for n in notes}, {
            "arrow whose kind is not told": (1, {"arrows": [2]}), "arrow that may be crossed out": (1, {"arrows": [4]}),
            "curved arrow": (1, None), "line or shape with no place": (1, None), "curve whose points do not make whole pieces": (1, None),
            "curved arrow that is closed, filled, shaded or doubled": (1, None),
            "arrow whose ends the file does not give": (1, None), "picture or other embedded object": (1, None),
        })

    def test_the_arrows_told_by_what_they_hold_as_worked_out_by_hand(self):
        d, notes = self.taken(file(by_what_they_hold()[0], document=TABLES))
        self.assertEqual([(a.get("kind"), a.get("dash"), a.get("color")) for a in d["arrows"]], [(None, None, None), ("equilibrium", None, None), ("dipole", True, None), (None, None, "#ff0000"), ("dipole", None, None), (None, None, None)])
        # (each on its line of the page, and to the end its head is at)
        self.assertEqual([(a["length"], round(a["y"], 6)) for a in d["arrows"]], [(2.7, y) for y in (0, -1.8, 5.4, 3.6, 1.8, -5.4)])
        for a, back in zip(d["arrows"], (True, False, False, True, False, True)):
            self.assertAlmostEqual(abs(a["angle"]), math.pi * back)
        self.assertEqual([(s["kind"], round(s["y0"], 6)) for s in d["shapes"]], [("line", -3.6)] * 2)
        self.assertEqual(notes, [{"what": "arrows whose kind is not told", "count": 2, "how": "nearly", "as": "plain arrows", "on": {"arrows": [4, 6]}}])

    def test_a_curve_whose_points_come_in_threes_is_the_one_between_the_first_and_the_last(self):
        arch = [(0, 0), (0, -40), (60, -40.5), (60, 0)]
        for kind in (0, 8):
            for at in (arch, arch + [(60, 9), (30, 9.25), (0, 0)]):
                with self.subTest((kind, len(at))):
                    one, other = (self.taken(file(together(
                        thing(FRAGMENT, "fragment", 1, [], atom(2, -100, -100), atom(3, 100, 100)), curve(4, kind, points),
                    )[0], document=TABLES)) for points in (at, [(-7, 31), *at, (99, -12)]))
                    self.assertEqual(one, other)
                    self.assertTrue(one[0].get("curvedArrows" if kind else "inks"))

    def test_the_curves_as_worked_out_by_hand(self):
        d, notes = self.taken(file(curves()[0], document=TABLES))
        # (a point is 0.09, and halfway along the arch 30 across and 30.1875 up; on the one of two pieces, their knot)
        a, b, top = {"x": 0, "y": 0}, {"x": 5.4, "y": 0}, {"x": 2.7, "y": 2.716875}
        self.assertEqual([{k: v for k, v in c.items() if k != "id"} for c in d["curvedArrows"]], [
            {"from": {"x": 0, "y": 2.7}, "to": {"x": 2.7, "y": 0}, "through": {"x": 1.909188, "y": 1.909188}},
            {"from": a, "to": b, "through": top, "color": "#0000ff"}, {"from": b, "to": a, "through": top, "half": True},
            {"from": a, "to": b, "through": top, "heads": [True, True], "dash": True}, {"from": a, "to": a, "through": b},
        ])
        self.assertEqual([(k.get("width"), k.get("color"), k["strokes"][0]["points"][:3], k["strokes"][0]["points"][-3:]) for k in d["inks"]], [
            (None, "#ff0000", [0, 0, 0.5], [5.4, 0, 0.5]), (1, None, [0, 0, 0.5], [0, 0, 0.5]), (None, None, [0, 0, 0.5], [0, 0, 0.5]), (None, None, [0, 0, 0.5], [5.4, 0, 0.5]),
        ])
        self.assertEqual({n["what"]: (n["count"], n["how"], n.get("on")) for n in notes}, {
            "curves": (2, "nearly", {"inks": [1, 3]}), "dashed curve": (1, "nearly", {"inks": [2]}), "curve that may have a head or a fill": (1, "nearly", {"inks": [4]}),
            "bold curved arrow": (1, "nearly", None), "filled, shaded or doubled curve": (1, "left-out", None), "curved arrow that is closed, filled, shaded or doubled": (1, "left-out", None),
            "curve whose points do not make whole pieces": (1, "left-out", None), "curved arrow with a whole head and a half one": (1, "left-out", None), "curved arrow": (1, "left-out", None),
        })

    def test_the_alternatives_as_worked_out_by_hand(self):
        # (all of it goes from 0 to 120 and from 0 to 60: its middle is at 60, 30, and 20 points are 1.8. The first name
        # is in the middle of its frame, 35, 25; the second over its structure, whose middle is at 100, its foot 10 above
        # it: words of 12 points are 14.4 high, so its own middle is at 42.8)
        d, notes = self.taken(file(alternatives()[0], document=TABLES))
        self.assertEqual([(a["el"], a.get("rgroups"), a["x"], a["y"]) for a in d["atoms"]], [
            ("C", None, -5.4, 2.7), ("R#", [1], -3.6, 2.7), ("G", None, -1.8, 2.7), ("Xy", None, 0, 2.7),
            ("C", None, -5.4, -2.7), ("*", None, -3.6, -2.7), ("C", None, -0.9, -2.7), ("*", None, 0.9, -2.7),
            ("C", None, 3.6, -2.7), ("*", None, 5.4, -2.7), ("*", None, 1.8, -2.7),
        ])
        self.assertEqual([(b["a"], b["b"]) for b in d["bonds"]], [(1, 2), (2, 3), (3, 4), (5, 6), (7, 8), (9, 10), (9, 11)])
        self.assertEqual([(c["text"], c["x"], c["y"]) for c in d["captions"]], [("R1", -2.25, 0.45), ("G", 3.6, -1.152)])
        self.assertEqual(notes, [
            {"what": "alternatives behind labels", "count": 2, "how": "left-out", "on": {"atoms": [4]}},
            {"what": "piece of text whose exact place the file does not give", "count": 1, "how": "nearly", "as": "words at about their place", "on": {"captions": [2]}},
            {"what": "alternative groups", "count": 2, "how": "nearly", "as": "separate structures", "on": {"captions": [1, 2]}},
        ])

    def test_what_stands_behind_the_labels_as_worked_out_by_hand(self):
        d, notes = self.taken(file(behind()[0], document=TABLES))
        self.assertEqual([a["el"] for a in d["atoms"]], ["C", "Xy", "C", "Qq", "C", "Yy", "R^2N"])
        # (the charge is the oxygen's, and nothing is said of it on the label)
        self.assertEqual(d["atoms"][5]["abbrev"]["atoms"], [{"el": "O", "charge": -1, "x": 0, "y": 0}])
        held = d["atoms"][1]["abbrev"]
        self.assertEqual([(a["el"], a["x"], a["y"]) for a in held["atoms"]], [("C", -0.9, 0), ("O", 0.9, 0), ("S", 0, 1.8), ("F", 0, 3.6)])
        # (the label's bonds are named the right one first, and so are the ways out: the left bond goes to the carbon)
        self.assertEqual((held["attach"], held["toward"]), ([0, 1], {"x": -2.7, "y": 0}))
        self.assertEqual([(b["a1"], b["a2"], b.get("narrow")) for b in held["bonds"]], [(2, 3, 2), (0, 1, None), (0, 2, None)])
        self.assertEqual(notes, [{"what": "structure behind an abbreviation", "count": 1, "how": "left-out", "on": {"atoms": [4]}}])

    def test_what_the_other_drawings_say_is_not_nothing(self):
        # (two empty accounts would be the same as well)
        for name, some in (("a scheme", {"turned piece of text"}), ("shapes", {"half-headed arrow", "single bracket", "bold line"}), ("a query", {"hollow wedge", "mark of a racemate", "list of generic groups"})):
            notes = self.taken(file(DRAWINGS[name]()[0], document=TABLES))[1]
            self.assertLessEqual(some, {n["what"] for n in notes})


def png():
    """A picture of one grey pixel, made here."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(b"\0\x80")) + chunk(b"IEND", b"")


ONE_PIXEL = png()
# (the reader does not look into it: a JPEG's first bytes, and nothing of one after them)
PHOTO = bytes.fromhex("ffd8ffe0") + b"made up, no picture" * 3
FORMS = {
    "MacPICT": 0x0A62, "WindowsMetafile": 0x0A63, "OLEObject": 0x0A64, "EnhancedMetafile": 0x0A65, "GIF": 0x0A6E, "TIFF": 0x0A6F, "BMP": 0x0A72,
    "PNG": 0x0A70, "JPEG": 0x0A71, "Edition": 0x0A60, "EditionAlias": 0x0A61,
}
TAKES = {"one": 1000, "all": 1500, "part": 40}


def picture(i, box, *given, **held):
    """An embedded object in both forms: its box, and its bytes in each form named."""
    at = [(0x0204, coord(box[1], box[0], box[3], box[2]), "BoundingBox", " ".join(map(str, box)))] if box else []
    return thing(0x8009, "embeddedobject", i, [*at, *given, *((FORMS[name], data, name, data.hex()) for name, data in held.items())])


class Pictures(Bytes):
    """What is handed over of a file's pictures: a drawing 20 points a bond, so a point is 0.09 units."""

    A, B = (100, 100, 200, 150), (100, 200, 140, 220)

    def ask(self, sent, takes=TAKES):
        """A question's answer, and the lines written before it."""
        lines = []
        kind, held = ("cdxml", {"text": sent}) if isinstance(sent, str) else ("cdx", {"bytes": base64.b64encode(sent).decode()})
        told = {} if takes is None else {"takes": {"pictures": takes}}
        return worker.answer(json.dumps({"id": 7, "op": "read", "kind": kind, "name": "a", **told, **held}), lines.append), lines

    def joined(self, lines, part=TAKES["part"]):
        """The bytes of each picture, its parts held to what Meno asks of them."""
        out = {}
        for line in lines:
            self.assertEqual(list(line), ["event", "of", "picture", "at", "bytes"])
            self.assertEqual((line["event"], line["of"]), ("part", 7))
            self.assertLessEqual(len(line["bytes"]), part)
            parts = out.setdefault(line["picture"], [])
            self.assertEqual(line["at"], len(parts))
            parts.append(base64.b64decode(line["bytes"], validate=True))
        return {i: b"".join(parts) for i, parts in out.items()}

    def both(self, *things, takes=TAKES):
        """The pictures, their bytes and what is said, `{what: (count, how, as)}`: the same from both forms."""
        held, xml = together((XX, '<t id="1" p="0 0" BoundingBox="0 0 9 9"><s>Xx</s></t>'), *things)
        got = [self.ask(sent, takes) for sent in (file(held, document=BOND_LENGTH), paper(xml, 'BondLength="20"'))]
        self.assertEqual(got[0], got[1])
        a, lines = got[0]
        d, notes = self.holds(a)
        pictures, bytes_ = d.get("pictures", []), self.joined(lines, takes["part"] if takes else 0)
        self.assertEqual({p["id"]: p["bytes"] for p in pictures}, {i: len(data) for i, data in bytes_.items()})
        return pictures, bytes_, {n["what"]: (n["count"], n["how"], n.get("as")) for n in notes}

    def test_a_png_alone_as_worked_out_by_hand(self):
        # (nothing else on the page: its middle is the drawing's)
        held, xml = picture(2, self.A, PNG=ONE_PIXEL)
        for sent in (file(held, document=BOND_LENGTH), paper(xml, 'BondLength="20"')):
            a, lines = self.ask(sent)
            d, notes = self.holds(a)
            self.assertEqual((d["atoms"], notes), ([], []))
            self.assertEqual(d["pictures"], [{"id": 1, "x": 0, "y": 0, "w": 9, "h": 4.5, "media": "image/png", "bytes": len(ONE_PIXEL)}])
            self.assertEqual(self.joined(lines), {1: ONE_PIXEL})
            # (40 letters are 30 bytes)
            self.assertEqual(len(lines), -(-len(ONE_PIXEL) // 30))

    def test_a_jpeg_alone(self):
        pictures, held, notes = self.both(picture(2, self.A, JPEG=PHOTO))
        self.assertEqual(([p["media"] for p in pictures], held, notes), (["image/jpeg"], {1: PHOTO}, {}))

    def test_a_picture_longer_than_two_bytes_can_say(self):
        data = bytes(range(256)) * 300
        self.assertEqual(self.both(picture(2, self.A, PNG=data), takes={"one": 100_000, "all": 100_000, "part": 4096})[1:], ({1: data}, {}))

    def test_of_both_the_png_whichever_comes_first(self):
        for forms in ({"JPEG": PHOTO, "PNG": ONE_PIXEL}, {"PNG": ONE_PIXEL, "JPEG": PHOTO, "BMP": b"BM"}):
            pictures, held, notes = self.both(picture(2, self.A, **forms))
            self.assertEqual(([p["media"] for p in pictures], held, notes), (["image/png"], {1: ONE_PIXEL}, {}))
        # (one of no bytes is none)
        self.assertEqual(self.both(picture(2, self.A, PNG=b"", JPEG=PHOTO))[1], {1: PHOTO})

    def test_two_pictures_in_order_each_at_its_place(self):
        held, xml = together(picture(2, self.A, PNG=ONE_PIXEL), picture(3, self.B, JPEG=PHOTO))
        for sent in (file(held, document=BOND_LENGTH), paper(xml, 'BondLength="20"')):
            a, lines = self.ask(sent)
            d, _ = self.holds(a)
            # (the box round both is 100 to 200 along and 100 to 220 down: its middle is 150, 160)
            self.assertEqual([(p["id"], p["x"], p["y"], p["w"], p["h"]) for p in d["pictures"]], [(1, 0, 3.15, 9, 4.5), (2, -2.7, -4.5, 3.6, 1.8)])
            self.assertEqual(self.joined(lines), {1: ONE_PIXEL, 2: PHOTO})
            self.assertEqual([line["picture"] for line in lines], sorted(line["picture"] for line in lines))

    def test_every_other_form_is_said_and_takes_no_room(self):
        for name in ("MacPICT", "WindowsMetafile", "OLEObject", "EnhancedMetafile", "GIF", "TIFF", "BMP"):
            with self.subTest(name):
                self.assertEqual(self.both(picture(2, self.A, **{name: b"made up"})), ([], {}, {"picture that is not PNG or JPEG": (1, "left-out", None)}))
        two = picture(2, self.A, GIF=b"a", TIFF=b"b"), picture(3, self.A, BMP=b"c", Edition=b"d")
        self.assertEqual(self.both(*two)[2], {"pictures that are not PNG or JPEG": (2, "left-out", None)})
        d, _ = self.holds(self.ask(file(XX, two[0][0], document=BOND_LENGTH))[0])
        self.assertEqual([(c["start"]["x"], c["start"]["y"]) for c in d["captions"]], [(-0.405, 0.405)])

    def test_an_object_with_no_picture_in_it_is_said(self):
        self.assertEqual(self.both(picture(2, self.A)), ([], {}, {"embedded object with no picture in it": (1, "left-out", None)}))
        self.assertEqual(self.both(picture(2, self.A, PNG=b""), picture(3, self.A, Edition=b"a", EditionAlias=b"b"))[2], {"embedded objects with no picture in them": (2, "left-out", None)})

    def test_bad_hex_is_a_damaged_picture(self):
        def told(forms):
            a, lines = self.ask(paper(f'<t id="1" p="0 0"><s>Xx</s></t><embeddedobject id="2" BoundingBox="100 100 200 150" {forms}/>'))
            return self.joined(lines), [(n["what"], n["count"], n["how"]) for n in self.holds(a)[1]]

        for bad in ("8950zz", "895", "89 5 0", "\u0661\u0662"):
            with self.subTest(bad):
                self.assertEqual(told(f'PNG="{bad}"'), ({}, [("picture that does not read", 1, "damaged")]))
        # (another form that reads is the picture; the value is still said)
        self.assertEqual(told(f'PNG="zz" JPEG="{PHOTO.hex()}"'), ({1: PHOTO}, [("value that does not read", 1, "damaged")]))
        self.assertEqual(told(f'PNG="{ONE_PIXEL.hex()}" JPEG="zz"'), ({1: ONE_PIXEL}, [("value that does not read", 1, "damaged")]))
        # (letters of either case, and lines broken between bytes)
        self.assertEqual(told(f'JPEG="{PHOTO[:9].hex().upper()}\n {PHOTO[9:].hex()}"'), ({1: PHOTO}, []))

    def test_what_meno_does_not_take_is_said(self):
        large = "picture too large for Meno"
        self.assertEqual(self.both(picture(2, self.A, PNG=bytes(1000)))[1:], ({1: bytes(1000)}, {}))
        self.assertEqual(self.both(picture(2, self.A, PNG=bytes(1001)))[1:], ({}, {large: (1, "left-out", None)}))
        # (1500 in all: the second would pass that, the third fills it to the last byte)
        three = [picture(i, self.A, PNG=bytes(size)) for i, size in ((2, 1000), (3, 501), (4, 500))]
        self.assertEqual(self.both(*three)[1:], ({1: bytes(1000), 2: bytes(500)}, {large: (1, "left-out", None)}))

    def test_no_more_pictures_than_a_drawing_holds(self):
        most = CONTRACT["pictures"]["limits"]["count"]
        pictures, _, notes = self.both(*(picture(i, self.A, PNG=b"a") for i in range(2, most + 4)))
        self.assertEqual((len(pictures), notes), (most, {"pictures past the 200th": (2, "left-out", None)}))

    def test_told_nothing_it_hands_nothing_over_and_says_so(self):
        things = picture(2, self.A, PNG=ONE_PIXEL), picture(3, self.B, GIF=b"a"), picture(4, self.B)
        for takes in (None, {}, [], {**TAKES, "part": 3}, {**TAKES, "one": "1000"}, {"one": 1, "all": 1}):
            with self.subTest(takes):
                a, lines = self.ask(file(XX, *(b for b, _ in things)), takes)
                self.assertEqual((lines, "pictures" in a["result"]["drawing"]), ([], False))
                self.assertEqual(a["result"]["notCarried"], [{"what": "pictures and other embedded objects", "count": 3, "how": "left-out"}])
        self.assertEqual(self.both(*things, takes=None)[2], {"pictures and other embedded objects": (3, "left-out", None)})
        alone = self.ask(file(things[0][0]), None)[0]
        self.assertEqual(alone["error"], "The file holds no drawing that is read here. Left out: 1 picture or other embedded object.")

    def test_a_turned_picture_stays_upright_and_is_said(self):
        turned = 0x0205, coord(90), "RotationAngle", 90 * 65536
        pictures, _, notes = self.both(picture(2, self.A, turned, PNG=ONE_PIXEL))
        self.assertEqual([(p["w"], p["h"], "turn" in p) for p in pictures], [(9, 4.5, False)])
        self.assertEqual(notes, {"turned picture": (1, "nearly", "an upright picture")})

    def test_a_picture_with_no_place_or_no_size_or_too_far_out(self):
        self.assertEqual(self.both(picture(2, None, PNG=ONE_PIXEL))[1:], ({}, {"picture with no place": (1, "damaged", None)}))
        self.assertEqual(self.both(picture(2, (0, 5, 9, 5), PNG=ONE_PIXEL))[1:], ({}, {"picture of no size": (1, "left-out", None)}))
        chain = far_out()
        far = picture(50, (0, 30000, 9, 30009), PNG=ONE_PIXEL)
        held, xml = together(chain, far)
        for sent in (file(held), paper(xml)):
            a, lines = self.ask(sent)
            self.assertEqual(lines, [])
            self.assertIn({"what": "picture placed too far out for a drawing", "count": 1, "how": "left-out"}, self.holds(a)[1])

    def test_one_page_s_picture_stands_below_the_page_before(self):
        pages = [obj(PAGE, n, picture(2, self.A, PNG=ONE_PIXEL)[0]) for n in (1, 2)]
        d, _ = self.holds(self.ask(HEADER + obj(0x8000, 0, BOND_LENGTH, *pages) + END)[0])
        # (4.5 high each, three bonds of 1.8 between)
        self.assertEqual([p["y"] for p in d["pictures"]], [4.95, -4.95])

    def test_the_parts_are_lines_before_the_answer(self):
        asked = {"id": 7, "op": "read", "kind": "cdx", "takes": {"pictures": TAKES}, "bytes": base64.b64encode(file(picture(2, self.A, PNG=ONE_PIXEL)[0])).decode()}
        out = subprocess.run([sys.executable, "-B", str(FOLDER / "worker.py")], input=json.dumps(asked), capture_output=True, text=True, check=True).stdout.splitlines()
        ready, *parts, last = map(json.loads, out)
        self.assertEqual((ready["event"], last["id"], last["ok"]), ("ready", 7, True))
        self.assertEqual(self.joined(parts), {1: ONE_PIXEL})

    def test_a_file_that_is_refused_hands_nothing_over(self):
        was, to_record.MOST["captions"] = to_record.MOST["captions"], 0
        try:
            a, lines = self.ask(file(XX, picture(2, self.A, PNG=ONE_PIXEL)[0]))
        finally:
            to_record.MOST["captions"] = was
        self.assertEqual((a["ok"], lines), (False, []))

    def test_a_picture_s_bytes_are_held_once(self):
        data = file(picture(2, self.A, PNG=ONE_PIXEL)[0])
        held = from_bytes.read(data).document.children[0].children[0].props["PNG"]
        self.assertIs(held.obj, data)

    def test_damage_never_fails_but_in_words(self):
        chance = random.Random(11)
        held, xml = together((XX, '<t id="1" p="0 0"><s>Xx</s></t>'), picture(2, self.A, PNG=ONE_PIXEL, JPEG=PHOTO), picture(3, self.B, JPEG=PHOTO))
        whole, text = file(held), paper(xml)
        given = [whole[:n] for n in range(len(whole))] + [text[:n] for n in range(len(text))]
        for _ in range(1500):
            data, letters = bytearray(whole), list(text)
            for _ in range(chance.randint(1, 4)):
                data[chance.randrange(28, len(data))] = chance.choice((0, 1, 0x80, 0xFF, chance.randrange(256)))
                letters[chance.randrange(150, len(letters))] = chance.choice("0123456789 -.")
            given += [bytes(data), "".join(letters)]
        for sent in given:
            a, lines = self.ask(sent)
            if not a["ok"]:
                self.assertRegex(a["error"], r"^The file ")
                continue
            d, _ = self.holds(a)
            self.assertEqual({p["id"]: p["bytes"] for p in d.get("pictures", [])}, {i: len(b) for i, b in self.joined(lines).items()})


class Symbols(Bytes):
    """Symbols in both forms, each 20 points right of the middle of a line that is 100 by 100, a point 0.09."""

    LETTER = {"what": "dagger, plus or minus sign", "count": 1, "how": "nearly", "as": "a letter of the usual size", "on": {"captions": [1]}}
    LEFT = {"what": "symbol (a charge, an electron or the like)", "count": 1, "how": "left-out"}
    # every value there is, its name, and its letter where it is one
    VALUES = (
        (0, "LonePair", None), (1, "Electron", None), (2, "RadicalCation", None), (3, "RadicalAnion", None), (4, "CirclePlus", None),
        (5, "CircleMinus", None), (6, "Dagger", "\u2020"), (7, "DoubleDagger", "\u2021"), (8, "Plus", "+"), (9, "Minus", "\u2212"),
        (10, "Racemic", None), (11, "Absolute", None), (12, "Relative", None), (13, "LonePair", None),
    )

    def both(self, *given, at=(70, 50, 74, 56), beside=(b"", "")):
        """The captions and what is said, which both forms must give alike."""
        def graphic(i, box, *more):
            left, top, right, bottom = box
            return thing(GRAPHIC, "graphic", i, [(0x0204, coord(top, left, bottom, right), "BoundingBox", " ".join(map(str, box))), *more])

        kind = (0x0A00, i16(7), "GraphicType", "Symbol")
        symbol = graphic(2, at, kind, *given) if at else thing(GRAPHIC, "graphic", 2, [kind, *given])
        held, xml = together(graphic(1, (0, 0, 100, 100), (0x0A00, i16(1), "GraphicType", "Line")), symbol, beside)
        d, notes = self.taken(file(held, document=TABLES))
        self.assertEqual(self.taken(paper(xml, XML_SETTINGS, XML_TABLES)), (d, notes))
        return d.get("captions"), notes

    def test_each_value_as_two_bytes_as_one_and_as_a_name(self):
        for value, name, letter in self.VALUES:
            for held in (i16(value), i8(value)):
                with self.subTest(name, value=value, length=len(held)):
                    made = ([{"id": 1, "x": 1.8, "y": 0, "text": letter}], [self.LETTER]) if letter else (None, [self.LEFT])
                    self.assertEqual(self.both((0x0A07, held, "SymbolType", name)), made)

    def test_one_with_no_type_is_a_lone_pair(self):
        self.assertEqual(self.both(), (None, [self.LEFT]))

    def test_a_value_there_is_none_of_is_no_letter(self):
        self.assertEqual(self.both((0x0A07, i16(14), "SymbolType", "14")), (None, [self.LEFT, {"what": "value that does not read", "count": 1, "how": "damaged"}]))

    def test_its_colour_and_its_size(self):
        dagger = (0x0A07, i16(6), "SymbolType", "Dagger")
        made = {"id": 1, "x": 1.8, "y": 0, "text": "\u2020"}
        self.assertEqual(self.both(dagger, (0x0301, u16(4), "color", 4)), ([{**made, "marks": [{"from": 0, "to": 1, "color": "#ff0000"}]}], [self.LETTER]))
        # (the second point is how large it is, in a measure that is not told: the letter is the same)
        self.assertEqual(self.both(dagger, at=(70, 50, 90, 80)), ([made], [self.LETTER]))

    def test_one_with_no_place_is_said(self):
        self.assertEqual(self.both((0x0A07, i16(6), "SymbolType", "Dagger"), at=None), (None, [{"what": "line or shape with no place", "count": 1, "how": "damaged"}]))

    def test_one_that_stands_for_another_thing_s_property_is_not_put_down_beside_it(self):
        plus = obj(GRAPHIC, 2, box(70, 50, 74, 56), prop(0x0A00, i16(7)), prop(0x0A07, i16(8)), prop(0x000E, b"made up"))
        xml = '<graphic id="2" BoundingBox="70 50 74 56" GraphicType="Symbol" SymbolType="Plus"><represent/></graphic>'
        for data in (file(XX, plus, document=TABLES), paper('<t id="1" p="0 0" BoundingBox="0 0 9 9"><s>Xx</s></t>' + xml, XML_SETTINGS, XML_TABLES)):
            d, notes = self.taken(data)
            self.assertEqual([c["text"] for c in d["captions"]], ["Xx"])
            self.assertEqual(notes, [self.LEFT])

    def test_what_was_not_said_is_said_alike_in_both_forms(self):
        plus = thing(TEXT, "t", 3, [(0x0200, coord(50, 20), "p", "20 50")], (plain(b"+"), "<s>+</s>"))
        step = thing(STEP, "step", 4, [id_list(0x0C03, "ReactionStepPlusses", 3)])
        for value, name in ((3, "Above"), (4, "Below"), (6, "Best")):
            words = thing(TEXT, "t", 5, [(0x0204, coord(20, 20, 40, 60), "BoundingBox", "20 20 60 40"), (0x080C, i8(value), "CaptionJustification", name)], (plain(b"Xx\rX"), "<s>Xx\nX</s>"))
            made, notes = self.both((0x0A07, i16(9), "SymbolType", "Minus"), beside=together(plus, step, words))
            # (the box's middle is 10 points left of the drawing's and 20 above it)
            self.assertEqual(made, [{"id": 1, "x": 1.8, "y": 0, "text": "\u2212"}, {"id": 2, "x": -0.9, "y": 1.8, "text": "Xx\nX", "align": "left", "size": 12}])
            self.assertEqual(notes, [
                self.LETTER,
                {"what": "plus sign whose exact place the file does not give", "count": 1, "how": "nearly", "as": "a plus sign at about its place"},
                {"what": "piece of text in lines whose alignment is not told", "count": 1, "how": "nearly", "as": "words set to the left", "on": {"captions": [2]}},
            ])


class Framing(Bytes):
    def test_an_object_holds_what_stands_before_its_end(self):
        page = self.model(obj(GROUP, 5, obj(FRAGMENT, 6, obj(NODE, 7), obj(NODE, 8)), obj(TEXT, 9)), obj(TEXT, 10)).document.children[0]
        self.assertEqual([(o.kind, o.id) for o in page.walk()], [("page", 900), ("group", 5), ("fragment", 6), ("n", 7), ("n", 8), ("t", 9), ("t", 10)])
        # (28 bytes of header, 6 of the document's start, 6 of the page's)
        self.assertEqual(page.children[0].where, "byte 40")

    def test_an_id_of_0_is_none(self):
        self.assertIsNone(self.model(obj(NODE, 0)).document.children[0].children[0].id)

    def test_what_follows_the_header_is_in_the_document_whether_or_not_its_tag_comes_first(self):
        page = obj(PAGE, 900, obj(FRAGMENT, 1, obj(NODE, 2, place(0, 0)), obj(NODE, 3, place(20, 0)), obj(BOND, 4, prop(0x0604, u32(2)), prop(0x0605, u32(3)))))
        noise = HEADER[:8] + bytes(range(1, 21))
        inside = HEADER[:22] + u16(0x8000) + u32(77)
        given = self.taken(HEADER + obj(0x8000, 0, BOND_LENGTH, page) + END)
        self.assertEqual((len(given[0]["atoms"]), given[1]), (2, []))
        # (a page first, or a property of the document first: the document has one end, and the file's may follow it)
        for name, data in (
            ("its tag first, after other bytes", noise + obj(0x8000, 0, BOND_LENGTH, page) + END), ("its tag first", inside + obj(0x8000, 0, BOND_LENGTH, page) + END),
            ("a property first", HEADER + BOND_LENGTH + page + END), ("a page first", HEADER + page + BOND_LENGTH + END), ("a property first, after other bytes", noise + BOND_LENGTH + page + END),
            ("a property first, and two ends", inside + BOND_LENGTH + page + END + END), ("a page first, and one end", inside + page + BOND_LENGTH + END), ("a property first, and the file's end", HEADER + BOND_LENGTH + page + END + END),
        ):
            with self.subTest(name):
                self.assertEqual(self.taken(data), given)
        self.assertEqual((from_bytes.read(inside + page + END).document.id, from_bytes.read(HEADER + page + END).document.id), (77, None))
        # (one that lacks an end, or has more after it, says so)
        for head in (HEADER, inside):
            cut = head + BOND_LENGTH + page
            self.assertEqual([n["what"] for n in self.taken(cut)[1]], [f"rest of the file, from byte {len(cut)}"])
            self.assertEqual([n["what"] for n in self.taken(cut + END + b"more")[1]], [f"rest of the file, from byte {len(cut) + 2}"])
        for head in (HEADER, inside):
            for n in range(28, len(head + page)):
                self.assertIn("ok", raw((head + page)[:n]))

    def test_a_length_of_every_bit_is_followed_by_one_of_four_bytes(self):
        letters = b"a" * 70_000
        long = u16(0x0700, 0xFFFF) + u32(len(letters) + 2) + u16(0) + letters
        d, notes = self.page(obj(TEXT, 1, box(0, 0, 9, 9), long))
        self.assertEqual((len(d["captions"][0]["text"]), notes), (70_000, []))
        # (also for a short one)
        self.assertEqual(self.props(u16(0x0421, 0xFFFF) + u32(1) + i8(-1)), {"Charge": -1})

    def test_items_not_listed_are_passed_over_whole_and_named(self):
        # (bit 14: a user's own; the object holds what would be things of the page elsewhere)
        own = obj(0xC001, 5, prop(0x0200, b"?"), obj(TEXT, 6, plain(b"no")), obj(0xC002, 7)) + obj(0x8ABC, 8, place(0, 0))
        d, notes = self.page(XX, own, obj(GROUP, 9, prop(0x4001, b"abc"), prop(0x4001), prop(0x0A38, i8(1))))
        self.assertEqual(len(d["captions"]), 1)
        self.assertEqual([(n["what"], n["count"], n["how"]) for n in notes], [("thing named 0xC001", 1, "left-out"), ("thing named 0x8ABC", 1, "left-out"), ("settings this reader does not know", 2, "left-out")])
        # (those of the document and of a page are not said)
        self.assertEqual(self.page(XX, prop(0x4001), document=BOND_LENGTH + prop(0x4002, b"x"))[1], [])

    HEAD, TAIL = prop(0x0207, coord(36, 0, 0)), prop(0x0208, coord(0, 0, 0))

    def test_an_arrow_is_told_by_its_head_and_its_tail_whatever_its_number(self):
        back = prop(0x0207, coord(0, 0, 0)) + prop(0x0208, coord(36, 0, 0))
        inside = prop(0x4001, b"a") + obj(0x8011, 3, prop(0x0D00, i16(1)))
        for given in (self.HEAD + self.TAIL, self.TAIL + self.HEAD, back, self.HEAD + prop(0x0A01, i16(3)) + prop(0x4002) + self.TAIL + prop(0x0301, u16(9)), inside + back, prop(0x0011, i8(0)) + back):
            wanted = self.page(XX, obj(0x8027, 2, given))
            for tag in (MADE_UP, OTHER, SPECTRUM, 0x8016):
                with self.subTest((tag, given)):
                    self.assertEqual(self.page(XX, obj(tag, 2, given)), wanted)
        self.assertEqual([len(self.page(XX, obj(OTHER, 2, given))[0]["arrows"]) for given in (self.HEAD + self.TAIL, back)], [1, 1])

    def test_with_one_of_the_two_it_is_no_arrow(self):
        # (nor with one that does not read, nor with one of them on a thing in it)
        for given in (self.HEAD, self.TAIL, self.HEAD + prop(0x0208, b"?"), prop(0x0207) + self.TAIL, self.HEAD + obj(TEXT, 3, self.TAIL), self.HEAD + place(0, 0)):
            for tag, what in ((MADE_UP, "thing named 0xC001"), (OTHER, "thing named 0x8ABC")):
                with self.subTest((tag, given)):
                    d, notes = self.page(XX, obj(tag, 2, given))
                    self.assertEqual((d.get("arrows"), notes), (None, [{"what": what, "count": 1, "how": "left-out"}]))
        # (nor is an embedded object one, whose pictures are read)
        d, notes = self.page(XX, obj(0x8009, 2, self.HEAD, self.TAIL))
        self.assertEqual((d.get("arrows"), [n["what"] for n in notes]), (None, ["picture or other embedded object"]))
        d, notes = self.page(XX, obj(SPECTRUM, 2, self.HEAD))
        self.assertEqual((d.get("arrows"), notes), (None, [{"what": "spectrum", "count": 1, "how": "left-out"}]))

    def test_an_arrow_is_told_where_arrows_are_read_and_said_elsewhere(self):
        arrow, said = obj(OTHER, 2, self.HEAD, self.TAIL), [{"what": "thing named 0x8ABC", "count": 1, "how": "left-out"}]
        for where in (obj(GROUP, 3, arrow), obj(FRAGMENT, 3, arrow), obj(0x800D, 3, obj(STEP, 4, arrow)), obj(GRAPHIC, 3, prop(0x0011, i8(1)), arrow), obj(0x800A, 3, arrow)):
            self.assertEqual(len(self.page(XX, where)[0]["arrows"]), 1)
        # (in an atom, in an arrow, in a thing that is passed over itself, and in the document beside its pages)
        for where, notes in ((obj(FRAGMENT, 3, obj(NODE, 4, place(0, 0), arrow)), said), (obj(MADE_UP, 3, arrow), [{**said[0], "what": "thing named 0xC001"}])):
            d, told = self.page(XX, where)
            self.assertEqual((d.get("arrows"), told), (None, notes))
        d, told = self.page(XX, obj(0x8027, 3, self.HEAD, self.TAIL, prop(0x0A3A, i8(1)), arrow))
        self.assertEqual((len(d["arrows"]), told), (1, said))
        self.assertEqual(self.page(XX, document=BOND_LENGTH + arrow)[1], said)

    def test_what_is_not_listed_and_has_no_place_on_the_page_is_not_said(self):
        said = [{"what": "thing named 0x8ABC", "count": 1, "how": "left-out"}]
        # (a point, in two ways; boxes; an arrow's ends; corners; a curve's points; frames; and how far a tag is from its thing)
        for tag in (0x0200, 0x0201, 0x0204, 0x0206, *range(0x0207, 0x0210), 0x0A23, 0x0A2E, 0x0B00, 0x0B01, 0x0D07, 0x0D08):
            for held in (prop(tag), obj(TEXT, 3, prop(tag)), obj(MADE_UP, 3, obj(MADE_UP, 4, prop(tag)), obj(MADE_UP, 5))):
                with self.subTest((tag, held)):
                    self.assertEqual(self.page(XX, obj(OTHER, 2, held))[1], said)
        for held in (b"", plain(b"no"), prop(0x0008, b"a"), prop(0x0202, coord(9, 9)), prop(0x0205, u32(9)), prop(0x4001, b"abc"), obj(TEXT, 3, plain(b"no")), obj(MADE_UP, 3) * 2):
            with self.subTest(held):
                self.assertEqual(self.page(XX, obj(OTHER, 2, held), obj(MADE_UP, 9))[1], [])
        # (what stands after it, or round it, is not in it)
        self.assertEqual(self.page(XX, obj(GROUP, 3, place(0, 0), obj(OTHER, 2), obj(TEXT, 4, place(0, 0))))[1], [])

    def test_a_thing_the_file_breaks_off_in_is_told_by_what_it_held_by_then(self):
        whole = file(XX)[:-6]
        head = u16(OTHER) + u32(2)
        # (an arrow is left with the rest of the file, as a listed one is; any other is said where it has a place)
        for held, at, what in (
            (self.HEAD + self.TAIL + self.HEAD[:-1], 0, []), (self.HEAD + self.TAIL[:-1], 22, ["thing named 0x8ABC"]), (self.HEAD[:-1], 6, []), (b"", 6, []), (u16(TEXT) + u32(3) + self.HEAD, 28, ["thing named 0x8ABC"]),
        ):
            with self.subTest(held):
                self.assertEqual([n["what"] for n in self.taken(whole + head + held)[1]], [*what, f"rest of the file, from byte {len(whole) + at}"])

    def test_what_nothing_is_said_of_is_not_looked_into(self):
        self.assertEqual(self.page(XX, obj(GROUP, 2, prop(0x0008, b"\1"), prop(0x0504, b"xyz")))[1], [])
        self.assertEqual(self.page(XX, obj(SPECTRUM, 2, prop(0x0A86, bytes(24))))[1], [{"what": "spectrum", "count": 1, "how": "left-out"}])

    def test_an_id_given_twice_means_the_nearer_one(self):
        # (both molecules number their atoms 1 and 2)
        def molecule(i, x):
            return obj(FRAGMENT, i, obj(NODE, 1, place(x, 0)), obj(BOND, 3, ends(1, 2)), obj(NODE, 2, place(x + 20, 0)))

        d, notes = self.page(molecule(10, 0), molecule(11, 100))
        self.assertEqual(([(b["a"], b["b"]) for b in d["bonds"]], notes), ([(1, 2), (3, 4)], []))


class Values(Bytes):
    def test_places(self):
        # (0x00100000 is 16 points, and the way down the page comes first)
        self.assertEqual(self.props(prop(0x0200, bytes.fromhex("00001000 00008000"))), {"p": [128, 16]})
        self.assertEqual(self.props(prop(0x0200, coord(-0.5, 1.25))), {"p": [1.25, -0.5]})
        # (from the third to the first)
        self.assertEqual(self.props(prop(0x0207, coord(1, 2, 3))), {"Head3D": [1, 2, 3]})
        # (top, left, bottom, right)
        self.assertEqual(self.props(prop(0x0204, coord(1, 2, 3, 4))), {"BoundingBox": [2, 1, 4, 3]})
        self.assertEqual(self.props(prop(0x0205, struct.pack("<i", -90 * 65536))), {"RotationAngle": -90})

    def test_the_points_of_a_curve(self):
        def held(data):
            read = self.model(obj(0x8008, 1, prop(0x0A23, data)))
            return read.document.children[0].children[0].get("CurvePoints"), read.damaged

        # (a count of two bytes, then of each place how far down it is, and how far along)
        self.assertEqual(held(bytes.fromhex("0200 00004800 00009000 00800000 000000ff".replace(" ", ""))), ([[144, 72], [-256, 0.5]], 0))
        self.assertEqual(held(u16(0)), ([], 0))
        for bad in (b"", b"\x01", u16(2) + coord(1, 2), u16(1) + coord(1, 2, 3), u16(1) + coord(1, 2)[:-1], u16(0xFFFF)):
            self.assertEqual(held(bad), (None, 1), bad)
        self.assertEqual([to_xml(text) for text in ("72 144 0.5 -256", "", " 1  2 ")], [[[72, 144], [0.5, -256]], [], [[1, 2]]])
        for bad in ("1", "1 2 3", "1 a", "1 nan"):
            with self.assertRaises(ValueError):
                to_xml(bad)

    def test_the_drawing_runs_up_where_the_page_runs_down(self):
        d, _ = self.page(obj(FRAGMENT, 1, obj(NODE, 2, place(100, 100)), obj(NODE, 3, place(100, 120)), obj(BOND, 4, ends(2, 3))))
        self.assertEqual([(a["x"], a["y"]) for a in d["atoms"]], [(0, 0.9), (0, -0.9)])

    def test_yes_and_no(self):
        self.assertEqual(self.props(prop(0x0011, i8(0))), {"Visible": False})
        self.assertEqual(self.props(prop(0x0011, i8(1))), {"Visible": True})
        # (one that is there means yes, and holds nothing)
        self.assertEqual(self.props(prop(0x042E)), {"HDot": True})
        self.assertEqual(self.props(), {})

    def test_whole_numbers_are_read_at_the_length_they_have(self):
        for data in (i8(1), i16(1), u32(1)):
            self.assertEqual(self.props(prop(0x0A00, data)), {"GraphicType": "Line"})
        self.assertEqual(self.props(prop(0x0A02, b"\x80")), {"ArrowType": frozenset({"Dipole"})})
        self.assertEqual(self.model(obj(NODE, 1, prop(0x0A00, b"\1\0\0"))).damaged, 1)

    def test_named_values(self):
        for tag, name, values in (
            (0x0400, "NodeType", {0: "Unspecified", 1: "Element", 4: "Nickname", 10: "MultiAttachment", 13: "LinkNode"}),
            (0x0601, "Display", {0: "Solid", 1: "Dash", 2: "Hash", 3: "WedgedHashBegin", 4: "WedgedHashEnd", 5: "Bold", 6: "WedgeBegin", 7: "WedgeEnd", 8: "Wavy", 14: "DashDot"}),
            (0x0603, "DoublePosition", {256: "Center", 257: "Right", 258: "Left"}),
            (0x0701, "Justification", {-1: "Right", 0: "Left", 1: "Center", 2: "Full", 6: "Best"}),
            (0x0A06, "BracketType", {0: "RoundPair", 1: "SquarePair", 5: "Round"}),
            (0x0A24, "BracketUsage", dict(enumerate(USES))),
            (0x0A25, "PolymerRepeatPattern", {0: "HeadToTail", 1: "HeadToHead", 2: "EitherUnknown"}),
            (0x0A26, "PolymerFlipType", {0: "Unspecified", 1: "NoFlip", 2: "Flip"}),
        ):
            for n, value in values.items():
                self.assertEqual(self.props(prop(tag, i16(n))), {name: value})
        # (a side that was not set by hand is none, and a value there is)
        for n in range(3):
            held = self.model(obj(NODE, 1, prop(0x0603, i16(n))))
            self.assertEqual((held.document.children[0].children[0].props, held.damaged), ({}, 0))
        self.assertEqual((self.model(obj(NODE, 1, prop(0x0601, i16(15)))).damaged, self.props(prop(0x0601, i16(15)))), (1, {}))

    def test_a_count_is_a_number_of_eight_bytes(self):
        for v in (3.0, 1.5, -1.0):
            self.assertEqual(self.props(prop(0x0A28, struct.pack("<d", v))), {"RepeatCount": v})
        for bad in (struct.pack("<f", 3), struct.pack("<d", float("inf")), struct.pack("<d", float("nan")), b""):
            self.assertEqual((self.model(obj(NODE, 1, prop(0x0A28, bad))).damaged, self.props(prop(0x0A28, bad))), (1, {}))
        self.assertEqual(self.props(prop(0x0A29, i16(2))), {"ComponentOrder": 2})

    def test_a_label_that_does_not_read_is_no_label_left_out(self):
        row = obj(FRAGMENT, 1, obj(NODE, 2, place(0, 0)))
        for given, count, said in ((b"", "n", []), (prop(0x0A2A, u16(0) + b"m"), "m", []), (prop(0x0A2A, b"m"), None, ["value that does not read", "group in brackets whose count the file does not give"])):
            d, notes = self.page(row, obj(0x8017, 3, prop(0x0A27, u32(2)), prop(0x0A24, i8(3)), given))
            self.assertEqual((d["groups"][0].get("count"), [n["what"] for n in notes]), (count, said))

    def test_bond_orders_are_bits(self):
        for bits, orders in ((1, "1"), (2, "2"), (4, "3"), (8, "4"), (0x40, "0.5"), (0x80, "1.5"), (3, "1 2"), (0x1000, "dative"), (0x4000, "hydrogen"), (0x8000, "threecenter")):
            self.assertEqual(self.props(prop(0x0600, u16(bits))), {"Order": frozenset(orders.split())})
        # (every bit: the order is not told)
        self.assertEqual(self.props(prop(0x0600, u16(0xFFFF))), {})

    def test_pairs_of_ids(self):
        def held(data):
            read = self.model(obj(STEP, 1, prop(0x0C00, data)))
            return read.document.children[0].children[0].get("ReactionStepAtomMap"), read.damaged

        self.assertEqual(held(u32(5, 6, 0, 7)), ([(5, 6), (None, 7)], 0))
        self.assertEqual(held(u32(5, 6, 7)), (None, 1))
        self.assertEqual(held(u32(5, 6)[:-1]), (None, 1))

    def test_lists(self):
        self.assertEqual(self.props(prop(0x0C01, u32(7, 0, 9))), {"ReactionStepReactants": [7, 9]})
        self.assertEqual(self.props(prop(0x0432, u16(2) + u32(7, 9))), {"Attachments": [7, 9]})
        self.assertEqual(self.props(prop(0x0403, i16(-1) + u16(17))), {"ElementList": {"not": True, "symbols": ["Cl"]}})
        for bad in (prop(0x0C01, b"abc"), prop(0x0432, u16(3) + u32(7)), prop(0x0432), prop(0x0403, i16(2) + u16(8)), prop(0x0403, i16(1) + u16(300))):
            self.assertEqual(self.model(obj(NODE, 1, bad)).damaged, 1)


class Words(Bytes):
    def caption(self, *items, document=TABLES):
        d, notes = self.page(obj(TEXT, 1, box(0, 0, 9, 9), *items), document=document)
        return d["captions"][0], notes

    def test_two_runs(self):
        made, notes = self.caption(words((b"ab", 3, 1, 12, 3), (b"cde", 4, 0x42, 12, 4)))
        # (the typeface of most of its letters is the whole text's)
        self.assertEqual((made["text"], made["font"], notes), ("abcde", "Madeup Serif", []))
        self.assertEqual(made["marks"], [{"from": 0, "to": 2, "bold": True, "font": "Madeup Sans"}, {"from": 2, "to": 5, "italic": True, "script": "sup", "color": "#ff0000"}])

    def test_sizes_are_in_twentieths_of_a_point(self):
        self.assertEqual(self.caption(words((b"ab", 3, 0, 7.5, 3)))[0]["size"], 7.5)
        self.assertEqual(self.taken(file(XX, document=prop(0x081C, i16(150))))[0]["labelPt"], 7.5)

    def test_the_tables_may_stand_after_what_names_them(self):
        page = obj(PAGE, 900, obj(TEXT, 1, box(0, 0, 9, 9), words((b"ab", 4, 0, 12, 5))))
        made = self.taken(HEADER + obj(0x8000, 0, page, TABLES) + END)[0]["captions"][0]
        self.assertEqual((made["font"], made["marks"]), ("Madeup Serif", [{"from": 0, "to": 2, "color": "#0000ff"}]))

    def test_the_older_way_of_the_styles_and_the_newer_before_it(self):
        # (a font, a face, a size and a colour in one; a value with every bit set is not told)
        old = prop(0x080A, u16(3, 1, 180, 3))
        self.assertEqual(self.taken(file(XX, document=old))[0]["labelPt"], 9)
        self.assertEqual(self.taken(file(XX, document=prop(0x081C, i16(240)) + old))[0]["labelPt"], 12)
        self.assertNotIn("labelPt", self.taken(file(XX, document=prop(0x080A, u16(3, 1, 0xFFFF, 3))))[0])

    def test_words_without_a_run_are_latin_letters(self):
        made, notes = self.caption(plain(b"\xe9t\xe9 25 \xb0C\rx"))
        self.assertEqual((made["text"], notes), ("\u00e9t\u00e9 25 \u00b0C\nx", []))

    def test_letters_of_a_set_that_is_not_told_are_said(self):
        made, notes = self.caption(words((b"ab\xe9", 6, 0, 12, 3)), document=TABLES.replace(u16(4, 1252), u16(6, 1251)))
        self.assertEqual(made["text"], "ab\u00e9")
        self.assertEqual(notes, [{"what": "piece of text in letters of a set that is not known", "count": 1, "how": "nearly", "as": "Latin letters", "on": {"captions": [1]}}])
        # (nor is a byte that is no letter lost without a word)
        made, notes = self.caption(plain(b"a\x93b"))
        self.assertEqual((made["text"], len(notes)), ("a\ufffdb", 1))

    def test_a_label_of_such_letters_is_said_on_its_atom(self):
        label = obj(TEXT, 3, words((b"Z\xe9", 6, 0, 10, 3)))
        _, notes = self.page(obj(FRAGMENT, 1, obj(NODE, 2, place(0, 0), prop(0x0400, i16(0)), label)), document=fonts((6, 2, b"Madeup")))
        self.assertEqual(notes, [{"what": "label in letters of a set that is not known", "count": 1, "how": "nearly", "as": "Latin letters", "on": {"atoms": [1]}}])

    def test_letters_below_128_read_the_same_in_every_set_and_nothing_is_said(self):
        # (a set whose number is not told: the letters every set has are taken as they are)
        made, notes = self.caption(words((b"ab 25", 6, 0, 12, 3)), document=TABLES.replace(u16(4, 1252), u16(6, 1251)))
        self.assertEqual((made["text"], notes), ("ab 25", []))
        label = obj(TEXT, 3, words((b"Zz", 6, 0, 10, 3)))
        _, notes = self.page(obj(FRAGMENT, 1, obj(NODE, 2, place(0, 0), prop(0x0400, i16(0)), label)), document=fonts((6, 2, b"Madeup")))
        self.assertEqual(notes, [])

    def test_a_typeface_s_name_in_letters_that_are_not_told_is_no_name(self):
        _, notes = self.caption(words((b"ab", 6, 0, 12, 3)), document=fonts((6, 1251, b"\xc0\xc1")))
        self.assertIn("typeface of a name that does not read", {n["what"] for n in notes})

    def test_styles_that_do_not_read_leave_the_words_plain(self):
        made, notes = self.caption(prop(0x0700, u16(1) + u16(9, 3, 1, 240, 3) + b"ab"))
        self.assertEqual((made["text"], "marks" in made, notes), ("ab", False, [{"what": "value that does not read", "count": 1, "how": "damaged"}]))

    def test_colours_start_at_2(self):
        self.assertEqual(self.model(document=TABLES).colours, {2: (1, 1, 1), 3: (0, 0, 0), 4: (1, 0, 0), 5: (0, 0, 1)})

    def test_tables_that_break_off_keep_what_reads(self):
        held = self.model(document=prop(0x0300, u16(3, 65535, 0, 0, 1)) + prop(0x0100, u16(1, 2, 3, 1252, 2) + b"Ab" + u16(4, 1252, 9) + b"C"))
        self.assertEqual((held.colours, held.fonts, held.damaged), ({2: (1, 0, 0)}, {3: "Ab"}, 2))


class Damage(Bytes):
    def test_a_file_cut_anywhere_never_fails_but_in_words(self):
        for name, drawing in DRAWINGS.items():
            whole = file(drawing()[0], document=TABLES)
            for n in range(len(whole)):
                a = raw(whole[:n])
                if a["ok"]:
                    note = next((note for note in a["result"]["notCarried"] if note["what"].startswith("rest")), {"what": "nothing"})
                    self.assertRegex(note["what"], r"^rest of the file, from byte \d+$", (name, n))
                    self.assertLessEqual(int(note["what"].split()[-1]), n)
                else:
                    self.assertRegex(a["error"], r"^The file (is empty|is no CDX document|breaks off at byte \d+, before a page of it|holds no drawing that is read here)\.", (name, n))

    def test_the_xml_form_cut_anywhere_or_changed_never_fails_but_in_words(self):
        chance = random.Random(5)
        for name, drawing in DRAWINGS.items():
            whole = paper(drawing()[1], XML_SETTINGS, XML_TABLES)
            given = [whole[:n] for n in range(len(whole))]
            for _ in range(300):
                letters = list(whole)
                for _ in range(chance.randint(1, 4)):
                    letters[chance.randrange(150, len(letters))] = chance.choice("0123456789 -.")
                given.append("".join(letters))
            for text in given:
                a = worker.answer(json.dumps({"id": 1, "op": "read", "kind": "cdxml", "name": "a.cdxml", "text": text}))
                if not a["ok"]:
                    self.assertRegex(a["error"], r"^The file ", name)
                    continue
                self.holds(a)
                atoms = a["result"]["drawing"]["atoms"]
                for held in (atom["abbrev"] for atom in atoms if "abbrev" in atom):
                    places = [*held["attach"], *(b[end] for b in held["bonds"] for end in ("a1", "a2"))]
                    self.assertLess(max(places), len(held["atoms"]))
                for shape in a["result"]["drawing"].get("shapes", []):
                    self.assertLessEqual(set(shape.get("around", [])), {atom["id"] for atom in atoms})

    def test_an_atom_or_bond_the_file_breaks_off_in_is_not_made_up(self):
        # (without its element it would be a carbon; without its order, single)
        first = obj(NODE, 2, place(0, 0)) + obj(NODE, 3, place(20, 0))
        whole = HEADER + u16(0x8000) + u32(0) + u16(PAGE) + u32(1) + u16(FRAGMENT) + u32(4) + first
        for item in (obj(NODE, 5, place(40, 0), prop(0x0402, i16(8))), obj(BOND, 6, ends(2, 3), prop(0x0600, i16(2)))):
            d, notes = self.taken(whole + item[:-4])
            self.assertEqual((len(d["atoms"]), d["bonds"]), (2, []))
            self.assertEqual(notes, [{"what": f"rest of the file, from byte {len(whole)}", "count": 1, "how": "damaged"}])

    def test_a_length_past_the_file_s_end_is_not_followed(self):
        for bad in (u16(0x0700, 500), u16(0x0700, 0xFFFF) + u32(0xFFFFFFFF), u16(0x0700, 0xFFFF)):
            whole = file(XX, obj(GROUP, 3))[:-8] + bad
            notes = self.taken(whole)[1]
            self.assertEqual(notes[-1]["what"], f"rest of the file, from byte {len(whole) - len(bad)}")

    def test_bytes_changed_at_random_never_fail_but_in_words(self):
        chance = random.Random(7)
        for name, drawing in DRAWINGS.items():
            whole = file(drawing()[0], document=TABLES)
            for turn in range(1500):
                data = bytearray(whole)
                for _ in range(chance.randint(1, 6)):
                    data[chance.randrange(28, len(data))] = chance.choice((0, 1, 0x80, 0xFF, chance.randrange(256)))
                a = raw(bytes(data))
                if a["ok"]:
                    self.holds(a)
                else:
                    self.assertRegex(a["error"], r"^The file ", (name, turn))

    def test_depth_and_number_have_limits(self):
        self.assertIn("64 deep", raw(HEADER + u16(0x8000) + u32(0) + (u16(GROUP) + u32(1)) * 80)["error"])
        # (what is passed over is not held, so it may be deeper)
        for held, notes in ((b"", []), (place(0, 0), [{"what": "thing named 0xC001", "count": 1, "how": "left-out"}])):
            self.assertEqual(self.page(XX, (u16(0xC001) + u32(1)) * 5000 + held + END * 5000)[1], notes)
        was = from_bytes.ITEMS_MOST
        self.assertEqual(was, model.ITEMS_MOST)
        from_bytes.ITEMS_MOST = 100
        try:
            self.assertEqual(raw(file(obj(GROUP, 1) * 200))["error"], "The file holds more than 100 things, the most that is read.")
        finally:
            from_bytes.ITEMS_MOST = was


class Tables(unittest.TestCase):
    def test_every_property_read_or_said_has_a_type_in_bytes(self):
        for name in tables.PROPERTY_TAGS.values():
            row = tables.PROPERTIES[name]
            if row.then != "quiet":
                with self.subTest(name):
                    kind = tables.IN_BYTES.get(name, row.type)
                    self.assertIn(kind, decode.BYTES)
                    self.assertNotEqual(kind, "string")
        self.assertLessEqual(set(tables.IN_BYTES), set(tables.PROPERTIES))

    def test_a_tag_printed_for_two_properties_is_neither(self):
        self.assertNotIn(0x0A38, tables.PROPERTY_TAGS)
        # (and one name with three tags has all of them)
        self.assertEqual([tables.PROPERTY_TAGS[t] for t in (0x020D, 0x020E, 0x020F)], ["Center3D"] * 3)


if __name__ == "__main__":
    unittest.main()
