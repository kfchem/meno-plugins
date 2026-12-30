"""The model of a file (model.py) as a drawing in the form of Meno's record, and what of the file it does not carry
(Meno's docs/PLUGINS.md, *A reader that gives a drawing*).

The file's points run down the page and Meno's units up it; one scale is taken for the whole file, its usual bond
made 1.8 units long. What the drawing cannot hold, or this plugin does not read yet, is counted and said in words,
never guessed at: no label is read for its chemistry, and nothing is moved.
"""

import itertools
import math
import re
import statistics
import unicodedata
from dataclasses import dataclass, field
from decimal import Decimal

import tables
from model import NotRead, Obj

FORM = 6
BOND = 1.8
# a bond's length in points where the file does not tell one
BOND_POINTS = 14.4
SAID_MOST = 200
WORDS_MOST = 60
FOREGROUND = 3
ARROW_KINDS = {"Equilibrium": "equilibrium", "RetroSynthetic": "retrosynthetic", "NoGo": "noReaction", "Dipole": "dipole"}
# wedges and lines: how Meno draws each, and - where that is only near it - what it is and what it is drawn as
DISPLAYS = {
    "Dash": ({"display": "dashed"}, None),
    "Hash": ({"display": "hashed"}, None),
    "Bold": ({"display": "bold"}, None),
    "Wavy": ({"stereo": "wavy"}, None),
    "Dot": ({"display": "dashed"}, ("dotted bonds", "dashed bonds")),
    "DashDot": ({"display": "dashed"}, ("dash-dotted bonds", "dashed bonds")),
    "Wedge": ({"stereo": "up"}, None),
    "WedgedHash": ({"stereo": "down"}, None),
    "HollowWedge": ({"stereo": "up"}, ("hollow wedges", "wedges")),
    "WavyWedge": ({"stereo": "wavy"}, ("wavy wedges", "wavy bonds")),
}
QUERIES = {
    frozenset("12"): "single-or-double",
    frozenset(("1", "1.5")): "single-or-aromatic",
    frozenset(("2", "1.5")): "double-or-aromatic",
    frozenset(("1", "2", "3", "1.5")): "any",
}
# values that say nothing, of the properties that are not carried; of a few a value of its own says so, and 0 is a limit
NOTHING = (None, False, "", "0", "no", "None", "Unspecified")
NOTHING_OF = {
    **dict.fromkeys(("FreeSites", "SubstituentsUpTo", "SubstituentsExactly"), (None, "")),
    "RingBondCount": (None, "", "Unspecified", "-1"),
    "Translation": (*NOTHING, "Equal"),
}
# the pairs of atoms that a reaction step says are one: each may stand in more than one of these
ATOM_MAPS = ("ReactionStepAtomMap", "ReactionStepAtomMapManual", "ReactionStepAtomMapAuto")
MAPS_MOST = 9999
# what a group in brackets is, which plain brackets do not say: every use but these is a polymer's
BRACKET_USES = {
    **dict.fromkeys(("Unspecified", "Unused1", "Unused2"), None),
    "MultipleGroup": "groups in brackets there a number of times",
    **dict.fromkeys(("Component", "MixtureUnordered", "MixtureOrdered"), "mixtures and their parts in brackets"),
}
POLYMER = "polymer units in brackets"
# what a group is to Meno, by its use; one of any other use is its brackets alone
GROUP_KINDS = {
    "SRU": "unit", "MultipleGroup": "times", "Monomer": "monomer", "Mer": "mer", "Copolymer": "copolymer", "CopolymerAlternating": "alternating",
    "CopolymerRandom": "random", "CopolymerBlock": "block", "Crosslink": "crosslink", "Graft": "graft", "Modification": "modification",
    "Component": "component", "MixtureUnordered": "mixture", "MixtureOrdered": "formulation", "Generic": "generic", "Anypolymer": "anyPolymer",
}
# how its copies are joined, where that is not head to tail
JOINED = {"HeadToHead": "head-to-head", "EitherUnknown": "either"}
# the most groups Meno takes in one drawing, and the most atoms in all of them, one in several counted in each: past either it
# refuses the whole drawing; how many lie in one another; the longest count, the last place of a component, the most brackets
GROUPS_MOST, GROUPED_MOST, GROUPS_DEEP = 500, 100_000, 16
COUNT_MOST, ORDER_MOST, SHAPES_MOST = 20, 999, 8
# the symbols that are a letter
LETTERS = {"Dagger": "\u2020", "DoubleDagger": "\u2021", "Plus": "+", "Minus": "\u2212"}
# the ways words are set that do not tell how their lines are aligned
NO_SIDES = ("Above", "Below", "Best")
# what in a label's words shows a charge
SIGN = re.compile("[+\u207a\u207b\u2212\u2295\u2296-]")
# an R alone with its number, or its numbers
R_ALONE = re.compile("R[0-9]+(?:,[0-9]+)*")
# what gives a curve a head, whole or half: at its start, and at its end
CURVE_HEADS = (frozenset(("HeadAtStart", "HalfHeadAtStart")), frozenset(("HeadAtEnd", "HalfHeadAtEnd")))
# what a curve is besides that a pen's stroke is not, nor a curved arrow
NO_STROKES = frozenset(("Filled", "Shaded", "Doubled"))
# the furthest a stroke along a curve is from the curve, in a drawing's units: a 3600th of a usual bond, so that it has no
# corners to be seen on a page looked at closely
STROKE_WITHIN = 0.0005
# how hard a pen presses that does not say
PRESSED = 0.5
# the most points Meno takes in one stroke, and in all the strokes of a drawing
STROKE_MOST, STROKES_MOST = 100_000, 200_000
# the kinds of arrow an arc may be that a curved arrow is: which ends have a head, and whether it is half a head
ARC_HEADS = {frozenset(("HalfHead",)): (False, True), frozenset(("FullHead",)): (False, False), frozenset(("Resonance",)): (True, False)}
STEREO_KINDS = {"Absolute": "abs", "Or": "or", "And": "and"}
STEREO_MOST = 9999
# how deep in one another the structures behind labels are read, and the most atoms, bonds and ways out behind one
BEHIND_DEEP = 8
BEHIND_ATOMS, BEHIND_BONDS, BEHIND_WAYS = 500, 1000, 24
# how a bond is drawn that says nothing of either end (`drawn_from`)
EVEN = ("Solid", None), ("Bold", None), ("Hash", None)
# how a word or a number of an arrow's newer properties is read, of what there is at an end of it: a word with "half" in it is
# half a head, and any that is not here is not told
HEADS_GIVEN = {**dict.fromkeys(("", "none", "unspecified", "0", "1"), "none"), **dict.fromkeys(("full", "2"), "whole")}
# the side of its atom a label runs to, by how the file says it is aligned there: one aligned at its left end runs to the
# right
LABEL_SIDES = {"Left": "right", "Right": "left", "Above": "above", "Below": "below"}
# both bits of a run's face at once: a formula
FORMULA = tables.LOW | tables.HIGH
# how far apart, in points, the ends of a line and of an arrow may be that are the same ends
SAME_END = 0.01
# how far from the middle a drawing goes
FAR = 5000
# the shortest an arrow is, and the least width of words
SHORT = 0.001
# how many usual bonds a page stands below what is on the one before it
PAGES_APART = 3
# how many pairs of bonds are looked at for which of two is in front
PAIRS_MOST = 3_000_000
# the most of each kind of thing that Meno takes in one drawing
# (a picture past the last is left out alone)
MOST = {"atoms": 20_000, "bonds": 40_000, "captions": 10_000, "arrows": 10_000, "pluses": 10_000, "shapes": 10_000, "inks": 10_000, "curvedArrows": 10_000, "groups": GROUPS_MOST, "pictures": 200}


def drawing_of(file, takes=None, hand=None):
    """`{drawing, notCarried}` of a file; NotRead where it holds no drawing. `takes` is how many bytes Meno takes of one
    picture (`one`) and of all of them (`all`), none where it takes none; each picture of the drawing is given to `hand`,
    its id and its bytes, once nothing can be refused any more."""
    walk = _Walk(file, takes)
    out = walk.answer()
    for made, data in zip(walk.pictures, walk.handed):
        hand(made["id"], data)
    return out


def utf16(text):
    """How long `text` is as Meno counts it."""
    return len(text.encode("utf-16-le")) // 2


def clean(text):
    """`text` with one kind of line end, and without the letters that are no letters."""
    text = re.sub("\r\n?|[\u2028\u2029\x0b\x0c]", "\n", text)
    return re.sub("[\x00-\x08\x0e-\x1f\x7f-\x9f]", "", text)


def _around(boxes):
    """The box round boxes, each left, top, right and bottom; none round none."""
    sides = list(zip(*boxes))
    return (min(sides[0]), min(sides[1]), max(sides[2]), max(sides[3])) if sides else None


def _ends(arrow):
    """An arrow's tail and head, where it gives both; else none."""
    head, tail = arrow.get("Head3D"), arrow.get("Tail3D")
    return (tail[:2], head[:2]) if head and tail else None


def _same(ends, others):
    """Whether two pairs of ends are the same places, the first of each and the second."""
    return all(round(math.dist(p, q), 6) <= SAME_END for p, q in zip(ends, others))


def _taken_at(ends, free):
    """The arrow with these ends, taken out of `free`; none where that has none."""
    for spot in itertools.product(*(sorted({math.floor(v - 2 * SAME_END), math.floor(v + 2 * SAME_END)}) for p in ends for v in p)):
        held = free.get(spot, [])
        for n, (others, arrow) in enumerate(held):
            if _same(ends, others):
                del held[n]
                return arrow
    return None


def _given_twice(graphics, newer):
    """The graphics that the file gives in the newer form as well, each with that form: the thing it names as such; else,
    of a line, a straight arrow with the same two ends, whichever way round, that no graphic names. An arrow is so taken
    for one line."""
    by_id = {thing.id: thing for thing in newer if thing.id is not None}
    pairs = [(graphic, later) for graphic in graphics if (later := by_id.get(graphic.get("SupersededBy")))]
    named = {id(thing) for pair in pairs for thing in pair}
    # (by the whole points its ends are in: an arrow is looked for where a line has its ends)
    free = {}
    for arrow in newer:
        if arrow.kind == "arrow" and id(arrow) not in named and not arrow.get("AngularSize") and (ends := _ends(arrow)):
            free.setdefault(tuple(math.floor(v) for p in ends for v in p), []).append((ends, arrow))
    for line in graphics:
        box = line.get("BoundingBox")
        if not box or line.get("GraphicType") != "Line" or id(line) in named:
            continue
        if later := _taken_at((box[:2], box[2:]), free) or _taken_at((box[2:], box[:2]), free):
            pairs.append((line, later))
    return pairs


def _chained(points, closed):
    """A curve's points as a chain of cubic pieces. In threes, from two threes on, they are the places it goes through, each
    between the point it comes in by and the one it leaves by: what comes before the first place and after the last is of no
    piece, but in a `closed` one, which goes back to its first place by them. In any other number, as they are."""
    if not points or len(points) < 6 or len(points) % 3:
        return points
    return [*points[1:], *points[:2]] if closed and points[1] != points[-2] else points[1:-1]


def _along(piece, t):
    """The place at `t`, from 0 to 1, on a cubic piece of a curve, given by its four points."""
    s = 1 - t
    weights = s * s * s, 3 * s * s * t, 3 * s * t * t, t * t * t
    return tuple(sum(w * p[n] for w, p in zip(weights, piece)) for n in (0, 1))


def _cross(p, q, r, s):
    """Whether the lines from p to q and from r to s cross, each between the ends of the other."""

    def side(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    return side(p, q, r) * side(p, q, s) < 0 and side(r, s, p) * side(r, s, q) < 0


@dataclass
class _Bracketed:
    """A group in brackets: the file's own object, and the graphics it names as its brackets, seen or not. What it is for and
    how its copies are joined; whether its brackets say different things of that, and whether some of what tells it, or what
    it holds, does not read. The atoms it holds, by their ids in the drawing; how many more it names that are not there; how
    many things of other kinds; and whether it holds some of what stands behind a label, and not all. The brackets it is drawn
    with, by their ids in the drawing; and those that are no pair. Its number among the groups handed over, none for one that
    is not."""

    thing: Obj
    graphics: list
    use: str = "Unspecified"
    pattern: str | None = None
    differs: bool = False
    unread: bool = False
    atoms: set = field(default_factory=set)
    missing: int = 0
    others: int = 0
    partly: bool = False
    shapes: list = field(default_factory=list)
    single: list = field(default_factory=list)
    number: int | None = None

    @property
    def kind(self):
        return None if self.differs else GROUP_KINDS.get(self.use)

    @property
    def whole(self):
        """Whether the drawing has all that it is round, and so may be told what it is."""
        return bool(self.kind and self.atoms) and not (self.missing or self.partly or self.unread)


class _Page:
    """What is on one page, by kind: its ids are its own, and so is where it stands."""

    def __init__(self, page):
        self.page = page
        self.fragments, self.texts, self.graphics, self.steps, self.newer = [], [], [], [], []
        self.nested, self.bracketed = [], []
        # its groups in brackets again, as they are read; and the tags on its brackets, each with the brackets
        self.groups, self.bracket_tags = [], []
        # its embedded objects, where Meno takes pictures; and those of them that are one it takes
        self.embedded, self.pictures = [], []
        self.by_id = {}
        # by each graphic read in place of its newer form, that form; and those of both forms that are not read
        self.later, self.twice = {}, set()
        # by each thing behind a label, the node that has the label
        self.label_of = {}
        # those of its structures whose atoms all have a place
        self.placed = []
        # how much further down than the file says it stands, in points
        self.down = 0
        # each bond drawn, with its two places in the file and its depth
        self.laid = []
        # its groups of alternatives (R1 is one of these), each with the words of its name and its structures; the points
        # where those structures are joined to others; and, for a name with no place of its own, the middle it is given
        # and whether the file tells it
        self.alternatives, self.open_ends, self.named_at = [], set(), {}
        # each piece of text drawn, by its id in the drawing
        self.drawn_words = {}
        # by each curve, and each arc with a head, that is put down: where it goes, as `lay_curves` finds it
        self.ways = {}


class _Walk:
    CALLED = {"captions": "pieces of text", "pluses": "plus signs", "inks": "curves", "curvedArrows": "curved arrows"}

    def __init__(self, file, takes=None):
        self.file = file
        self.takes = takes
        self.said = {}
        pages = file.document.of("page")
        if not pages:
            raise NotRead(f"The file breaks off at {file.broken}, before a page of it." if file.broken else "The file holds no page.")
        self.atoms, self.bonds, self.captions, self.arrows, self.pluses, self.shapes = [], [], [], [], [], []
        # the pen strokes and the curved arrows of the drawing, and how many points of strokes there is still room for
        self.inks, self.curved_arrows, self.stroke_room = [], [], STROKES_MOST
        # the groups in brackets of the drawing, how many atoms they hold, and whether Meno takes no more of them
        self.groups, self.grouped, self.too_many = [], 0, False
        # the pictures of the drawing, and the bytes of each
        self.pictures, self.handed = [], []
        # each atom's id in the drawing, by its node
        self.atom_ids = {}
        # each atom of the drawing by its node, those behind labels too
        self.made = {}
        # the nodes with a charge that their label does not show, and a structure behind it that may
        self.unshown = set()
        # the atoms each node stands for, once they are looked for
        self.leaves_of = {}
        # the last number of mapped atoms, and how many pairs of bonds were looked at
        self.mapped, self.looked = 0, 0
        self.pages = []
        for page in pages:
            # (the page that is read: `gather` and the rest of the walk look at this one alone)
            self.on = _Page(page)
            self.pages.append(self.on)
            self.sort_out()

    def sort_out(self):
        """The things of the page, each where it is read."""
        on = self.on
        self.gather(on.page)
        # (what stands behind a label comes after what is on the page, where both have one id)
        for node in on.nested:
            for thing in node.walk():
                on.label_of[id(thing)] = node
                if thing.id is not None:
                    on.by_id.setdefault(thing.id, thing)
        # (of a thing in both forms one of the two is read)
        for graphic, later in _given_twice(on.graphics, on.newer):
            if self.older_tells(graphic, later):
                on.later[id(graphic)] = later
                on.twice.add(id(later))
            else:
                on.twice.add(id(graphic))
        on.graphics = [g for g in on.graphics if id(g) not in on.twice]
        on.newer = [thing for thing in on.newer if id(thing) not in on.twice]
        on.pluses_named = {i for s in on.steps for i in s.get("ReactionStepPlusses", ())}

    # what is not carried

    def say(self, what, count=1, how="left-out", as_=None, **on):
        entry = self.said.setdefault((what, how, as_), [0, {}])
        entry[0] += count
        for name, i in on.items():
            entry[1].setdefault(name, []).append(i)

    def say_properties(self, thing, **on):
        """The properties of `thing` that are not carried, each kind once."""
        for what in sorted({r.said for n, v in thing.props.items() if v not in NOTHING_OF.get(n, NOTHING) and (r := tables.PROPERTIES.get(n)) and r.said}):
            self.say(what, **on)

    def not_carried(self):
        out = []

        def put(what, count, how, as_=None, on=None, named=""):
            # (each phrase for its count, which is known only here)
            if count == 1:
                what, as_ = tables.ONE.get(what, what), tables.ONE.get(as_, as_)
            out.append({"what": (what + named)[:WORDS_MOST], "count": count, "how": how, **({"as": as_} if as_ else {}), **({"on": on} if on else {})})

        for (what, how, as_), (count, on) in self.said.items():
            put(what, count, how, as_, on)
        for name, count in self.file.unknown_objects.items():
            put("things", count, "left-out", named=f" named {name}")
        if self.file.damaged:
            put("values that do not read", self.file.damaged, "damaged")
        if self.file.broken:
            put(f"rest of the file, from {self.file.broken}", 1, "damaged")
        # (what is lost comes before what is there in another look; and last, as one, the kinds of settings not known: beside
        # something else alone, for by themselves they tell a reader of the page nothing)
        out.sort(key=lambda n: n["how"] == "nearly")
        settings = len(self.file.unknown_props) if out else 0
        most = SAID_MOST - bool(settings)
        if len(out) > most:
            rest = out[most - 1:]
            out[most - 1:] = [{"what": "other things, of further kinds", "count": sum(n["count"] for n in rest), "how": "left-out"}]
        if settings:
            put("settings this reader does not know", settings, "left-out")
        return out

    # the file's objects, each where it is read

    def gather(self, holder):
        for thing in holder.children:
            if thing.id is not None:
                self.on.by_id.setdefault(thing.id, thing)
            if thing.get("Visible") is False:
                continue
            row = tables.OBJECTS[thing.kind]
            into = {"fragment": self.on.fragments, "t": self.on.texts, "graphic": self.on.graphics, "step": self.on.steps}.get(thing.kind)
            if into is not None:
                into.append(thing)
            if thing.kind in ("arrow", "curve"):
                self.on.newer.append(thing)
            elif thing.kind == "bracketedgroup":
                for group in thing.walk():
                    if group.kind == "bracketedgroup":
                        self.on.bracketed.append(group)
                        if group.id is not None:
                            self.on.by_id.setdefault(group.id, group)
            elif thing.kind == "embeddedobject" and self.takes:
                self.on.embedded.append(thing)
            elif thing.kind == "objecttag" and holder.kind == "graphic" and holder.get("GraphicType") == "Bracket":
                # (whether it is their count is known only once their group is)
                self.on.bracket_tags.append((holder, thing))
            elif row.said:
                self.say(row.said)
            if thing.kind == "altgroup":
                self.gather_alternatives(thing)
            elif thing.kind in tables.OPENED:
                self.gather(thing)
            elif thing.kind == "n":
                self.gather_tags(thing)
                if thing.of("fragment"):
                    self.on.nested.append(thing)
            elif thing.kind in ("t", "b"):
                self.gather_tags(thing)

    def gather_alternatives(self, group):
        """A group of alternatives: what it holds is read as if it stood on the page. Its name is its first words."""
        first = len(self.on.fragments)
        self.gather(group)
        name = next((t for t in group.of("t") if t.get("Visible") is not False and self.runs(t)[0].strip()), None)
        structures = self.on.fragments[first:]
        self.on.alternatives.append((group, name, structures))
        self.on.open_ends |= {id(n) for f in structures for n in f.of("n") if n.get("NodeType") == "ExternalConnectionPoint"}

    def older_tells(self, graphic, later):
        """Whether a graphic is read, and not the newer form of it that the file gives too: of an arrow the older form
        tells the kind, where the published text leaves the newer one's open; but not that it is curved. A line that does not
        name its newer form tells it but where it has no head and the arrow is a dipole's, or may have a cross or a shaft of
        two lines."""
        if later.id is None or graphic.get("SupersededBy") != later.id:
            return bool(graphic.get("ArrowType")) or not later.get("Dipole") and all(later.get(name) in NOTHING for name in ("NoGo", "ArrowShaftSpacing"))
        if later.kind == "curve" or later.get("AngularSize"):
            return False
        box = graphic.get("BoundingBox")
        return graphic.get("GraphicType") == "Arc" or bool(box) and box[:2] != box[2:]

    def gather_tags(self, thing):
        for tag in thing.of("objecttag"):
            if tag.get("Visible") is not False:
                self.say(tables.OBJECTS["objecttag"].said)

    def setting(self, name, first=()):
        """A setting, from the nearest that says it: the things of `first`, the page, the document."""
        for holder in (*first, self.on.page, self.file.document):
            if holder.get(name) is not None:
                return holder.get(name)
        return None

    # the answer

    def answer(self):
        self.say_properties(self.file.document)
        if any(on.page.get("bgcolor") is None for on in self.pages):
            self.ground(self.file.document)
        self.choose_pictures()
        self.measure()
        for self.on in self.pages:
            self.meet_groups()
        self.too_many = sum(held.kind is not None for on in self.pages for held in on.groups) > GROUPS_MOST
        for self.on in self.pages:
            self.draw()
        for self.on in self.pages:
            self.hand_groups_over()
        lists = {
            "captions": self.captions, "arrows": self.arrows, "pluses": self.pluses, "shapes": self.shapes, "inks": self.inks,
            "curvedArrows": self.curved_arrows, "groups": self.groups, "pictures": self.pictures,
        }
        if not self.atoms and not any(things for name, things in lists.items() if name != "curvedArrows"):
            # (curved arrows alone have nothing to be tied to)
            if self.curved_arrows:
                self.say("curved arrows", len(self.curved_arrows))
            raise NotRead(self.nothing())
        for name, things in {"atoms": self.atoms, "bonds": self.bonds, **lists}.items():
            if len(things) > MOST[name]:
                raise NotRead(f"The file holds {len(things)} {self.CALLED.get(name, name)}, and a drawing holds {MOST[name]} at most.")
        label = self.label_size
        drawing = {
            "format": "meno-structure",
            "version": FORM,
            "bondPt": self.bond_points,
            **({"labelPt": label} if label and 0.1 <= label <= 1000 else {}),
            "atoms": self.atoms,
            "bonds": self.bonds,
            **{name: things for name, things in lists.items() if things},
        }
        return {"drawing": drawing, "notCarried": self.not_carried()}

    def ground(self, holder):
        if self.colour_of(holder.get("bgcolor", 2)) not in (None, "#ffffff"):
            self.say("background colours")

    def draw(self):
        """The things of the page, into the drawing."""
        for fragment in self.on.placed:
            self.structure(fragment)
        self.crossings()
        self.maps()
        self.pair_brackets()
        for graphic in self.on.graphics:
            self.graphic(graphic)
        for thing in self.on.newer:
            self.curve(thing) if thing.kind == "curve" else self.arrow(thing)
        for text in self.on.texts:
            self.caption(text)
        self.say_alternatives()
        for thing in self.on.pictures:
            self.picture(thing)
        for step in self.on.steps:
            self.say_properties(step)

    def nothing(self):
        said = [f"{n['count']} {n['what']}" for n in self.not_carried()]
        return "The file holds no drawing that is read here." + (f" Left out: {', '.join(said[:5])}." if said else "")

    # places

    def placed_fragments(self):
        out = []
        for fragment in self.on.fragments:
            nodes = fragment.of("n")
            if all(n.get("p") for n in nodes):
                out.append(fragment)
            else:
                # (one atom without a place, and what is left would be another compound)
                self.say("structures with atoms that have no place", how="damaged")
        return out

    def measure(self):
        """The one scale of the file; the pages one under another; and the point that becomes the drawing's middle."""
        lengths, given = [], None
        for self.on in self.pages:
            self.say_properties(self.on.page)
            if self.on.page.get("bgcolor") is not None:
                self.ground(self.on.page)
            self.on.placed = self.placed_fragments()
            given = given or self.setting("BondLength")
            for fragment in self.on.placed:
                nodes = {n.id: n for n in fragment.of("n") if n.id is not None}
                for b in fragment.of("b"):
                    ends = [nodes.get(b.get(e)) for e in "BE"]
                    if all(ends) and not any(n.of("t") or n.get("NodeType", "Element") != "Element" for n in ends):
                        lengths.append(math.dist(ends[0].get("p"), ends[1].get("p")))
        lengths = [n for n in lengths if n > 0]
        usual = statistics.median(lengths) if len(lengths) >= 3 else given if given and given > 0 else BOND_POINTS
        self.bond_points = min(max(usual, 0.1), 1000)
        self.scale = BOND / self.bond_points
        self.on = self.pages[0]
        self.label_size = self.setting("LabelSize")
        whole, pages = None, []
        for self.on in self.pages:
            self.place_names()
            self.lay_curves()
            box = self.within()
            # (a page with nothing on it takes no room)
            if box:
                if whole:
                    self.on.down = whole[3] + PAGES_APART * self.bond_points - box[1]
                    box = _around([whole, (box[0], box[1] + self.on.down, box[2], box[3] + self.on.down)])
                    if not self.fits(box):
                        self.say("pages past the last that a drawing has room for")
                        continue
                whole = box
            pages.append(self.on)
        self.pages = pages
        left, top, right, bottom = whole or (0, 0, 0, 0)
        # (halved before they are added: the sum of two places may be past the largest number)
        self.middle = left / 2 + right / 2, top / 2 + bottom / 2

    def fits(self, box):
        """Whether a box is no wider and no higher than a drawing goes."""
        return all(self.scale * (box[n + 2] - box[n]) <= 2 * FAR for n in (0, 1))

    def within(self):
        """The box round all that is on the page; none where that is nothing. Where it is more than a drawing holds, what
        is too far from the thing in the midst of the others is left out, a structure whole, and said."""
        on = self.on
        boxes = [(thing, box) for thing in (*on.placed, *on.graphics, *on.newer, *on.texts, *on.pictures) if (box := self.reach(thing))]
        whole = _around(box for _, box in boxes)
        if whole is None or self.fits(whole):
            return whole
        middles = [(box[0] / 2 + box[2] / 2, box[1] / 2 + box[3] / 2) for _, box in boxes if self.fits(box)]
        kept = []
        if middles:
            usual = [statistics.median(sides) for sides in zip(*middles)]
            x, y = min(middles, key=lambda at: math.dist(at, usual))
            kept = [(thing, box) for thing, box in boxes if all(self.scale * abs(side) <= FAR for side in (box[0] - x, box[1] - y, box[2] - x, box[3] - y))]
        near = {id(thing) for thing, _ in kept}
        far = {id(thing) for thing, _ in boxes} - near
        for thing, box in boxes:
            if id(thing) in far and thing.kind == "fragment" and not self.fits(box):
                self.say("structures with atoms too far apart for a drawing")
            elif id(thing) in far and thing.kind == "fragment":
                self.say("structures placed too far out for a drawing")
            elif id(thing) in far and thing.kind == "embeddedobject":
                self.say("pictures placed too far out for a drawing")
            elif id(thing) in far:
                self.say("words, lines and shapes placed too far out for a drawing")
        on.placed, on.graphics, on.newer, on.texts, on.pictures = ([t for t in things if id(t) not in far] for things in (on.placed, on.graphics, on.newer, on.texts, on.pictures))
        return _around(box for _, box in kept)

    def reach(self, thing):
        """The box a thing takes on its page, left, top, right and bottom; none for one with no place."""
        if thing.kind == "fragment":
            return _around([(*n.get("p"), *n.get("p")) for n in thing.of("n")])
        if way := self.on.ways.get(id(thing)):
            return _around([(*p, *p) for p in way["points"]])
        if thing.kind in ("arrow", "curve"):
            ends = thing.kind == "arrow" and not thing.get("AngularSize") and _ends(thing)
            return _around([(*p, *p) for p in ends]) if ends else None
        box, place = thing.get("BoundingBox"), thing.get("p")
        if box and thing.get("GraphicType") == "Oval":
            size = math.dist(box[:2], box[2:])
            return box[0] - size, box[1] - size, box[0] + size, box[1] + size
        if box:
            # (words are put down by their start, which may lie outside their box)
            start = thing.kind == "t" and self.begins(thing)
            return _around([(*p, *p) for p in (box[:2], box[2:], *([start] if start else []))])
        named, _ = self.on.named_at.get(id(thing), (None, False))
        if (place or named) and thing.kind == "t":
            words, _, size, _ = self.runs(thing)
            if not words.strip():
                return None
            x, y = named or self.about(words, place, size or 12, self.words_side(thing))
            wide, high = self.rough(words, size or 12)
            return x - wide / 2, y - high / 2, x + wide / 2, y + high / 2
        return None

    def place_names(self):
        """The middle of each name of alternatives that has no place of its own: that of the frame the file gives for the
        name; where it gives none, over the topmost of the structures, half a usual bond above it."""
        placed = {id(fragment) for fragment in self.on.placed}
        for group, name, structures in self.on.alternatives:
            if name is None or name.get("BoundingBox") or name.get("p"):
                continue
            boxes = [box for f in structures if id(f) in placed and (box := self.reach(f))]
            if frame := group.get("TextFrame"):
                self.on.named_at[id(name)] = (frame[0] / 2 + frame[2] / 2, frame[1] / 2 + frame[3] / 2), True
            elif boxes:
                left, top, right, _ = min(boxes, key=lambda box: box[1])
                words, _, size, _ = self.runs(name)
                _, high = self.rough(words, size or 12)
                self.on.named_at[id(name)] = (left / 2 + right / 2, top - self.bond_points / 2 - high / 2), False

    def at(self, point):
        """A point of the file, in the drawing: y runs down in the one and up in the other."""
        return round(self.scale * (point[0] - self.middle[0]), 6) + 0.0, round(-self.scale * (point[1] + self.on.down - self.middle[1]), 6) + 0.0

    # colours

    def colour_of(self, n):
        fixed = {0: (0, 0, 0), 1: (1, 1, 1), 2: (1, 1, 1), 3: (0, 0, 0)}
        rgb = self.file.colours.get(n) or fixed.get(n)
        return "#" + "".join(f"{round(c * 255):02x}" for c in rgb) if rgb else None

    def own_colour(self, n):
        """The colour a thing is given, by its number; none where it is the drawing's own ink."""
        if n is None or self.colour_of(n) == self.colour_of(FOREGROUND):
            return {}
        if colour := self.colour_of(n):
            return {"color": colour}
        self.say("colours the file does not list")
        return {}

    # structures

    def structure(self, fragment):
        self.say_properties(fragment)
        near = {}
        for node in fragment.of("n"):
            i = self.atom_ids[id(node)] = len(self.atoms) + 1
            if node.id is not None:
                near.setdefault(node.id, node)
            x, y = self.at(node.get("p"))
            self.atoms.append({"id": i, "x": x, "y": y, **self.stated_atom(node, i)})
            self.made[id(node)] = self.atoms[-1]
        joined, met = set(), {}
        for bond in fragment.of("b"):
            ends = [near.get(bond.get(e)) or self.on.by_id.get(bond.get(e)) for e in "BE"]
            a, b = (self.atom_ids.get(id(n)) for n in ends)
            if a is None or b is None or a == b or frozenset((a, b)) in joined:
                self.say("bonds that do not join two atoms of their own", how="damaged")
                continue
            joined.add(frozenset((a, b)))
            i = len(self.bonds) + 1
            made = {"id": i, "a": a, "b": b, **self.bond(bond, i, a, b), **self.own_colour(bond.get("color"))}
            self.attachments(made, ends, near)
            self.bonds.append(made)
            self.on.laid.append((*sorted((ends[0].get("p"), ends[1].get("p"))), bond.get("Z", 0), made))
            self.say_properties(bond, bonds=i)
            for node, other in (ends, ends[::-1]):
                met.setdefault(id(node), []).append((bond, other))
        for node in fragment.of("n"):
            if node.of("fragment"):
                self.abbreviation(node, met.get(id(node), []))

    # structures behind labels

    def abbreviation(self, node, met):
        """The structure that the file gives behind a label, into the label's atom, each of its atoms by where it is from
        there; `met`: the bonds drawn to the label, each with the atom at its other end."""
        i = self.atom_ids[id(node)]
        label = self.atoms[i - 1]
        self.behind_at = label["x"], label["y"]
        held = self.behind(node, [bond for bond, _ in met], 1, atoms=i)
        if held is None:
            return
        atoms, bonds, ways = held
        made = []
        for inner, given in atoms:
            x, y = self.at(inner.get("p"))
            made.append({**given, "x": round(x - label["x"], 6) + 0.0, "y": round(y - label["y"], 6) + 0.0})
            self.made[id(inner)] = made[-1]
        label["abbrev"] = {"atoms": made, "bonds": bonds, "attach": ways}
        if met:
            x, y = self.at(met[0][1].get("p"))
            x, y = round(x - label["x"], 6) + 0.0, round(y - label["y"], 6) + 0.0
            if 0 < max(abs(x), abs(y)) <= FAR:
                label["abbrev"]["toward"] = {"x": x, "y": y}

    def behind(self, node, bonds, depth, **on):
        """`inside`, and what is said of it on the label; where it is none, that alone is said."""
        was, self.said = self.said, {}
        made = self.inside(node, bonds, depth)
        said, self.said = self.said, was
        if made is None:
            if node.get("NodeType") == "AnonymousAlternativeGroup":
                self.say("alternatives behind labels", len(node.of("fragment")), **on)
            else:
                self.say("structures behind abbreviations", **on)
        for (what, how, as_), (count, _) in said.items() if made is not None else ():
            self.say(what, count, how, as_, **on)
        # (a charge that the atoms behind the label have between them is in the drawing)
        if id(node) in self.unshown and (made is None or sum(n.get("Charge", 0) for n, _ in made[0]) != node.get("Charge")):
            self.say("charges the labels do not show", **on)
        return made

    def inside(self, node, bonds, depth):
        """What stands behind a label, as the file gives it: its atoms, each `(node, atom)`; its bonds; and for each of
        `bonds`, those to the label, the place of the atom it goes to. A label in it that has a structure of its own is
        that structure, in its place. None where the file does not tell it whole, or the drawing cannot hold it."""
        fragments = node.of("fragment")
        if depth > BEHIND_DEEP or node.cut or len(fragments) != 1 or node.get("NodeType") not in ("Nickname", "Fragment") or not self.labelled(node):
            return None
        fragment = fragments[0]
        near, met, joined = {}, {}, []
        ways, own = [], []
        for n in fragment.of("n"):
            if n.id is not None:
                near.setdefault(n.id, n)
            met[id(n)] = []
            (ways if n.get("NodeType") == "ExternalConnectionPoint" else own).append(n)
        if not own or any(not n.get("p") or n.get("NodeType") in ("MultiAttachment", "VariableAttachment") for n in own):
            return None
        for bond in fragment.of("b"):
            ends = [near.get(bond.get(e)) for e in "BE"]
            if None in ends or ends[0] is ends[1]:
                return None
            for n in ends:
                met[id(n)].append(bond)
            joined.append((bond, ends))
        self.beside(fragment)
        atoms, held, place = [], [], {}
        for n in own:
            atom = self.stated_atom(n, 0)
            deeper = self.behind(n, met[id(n)], depth + 1) if n.of("fragment") else None
            first = len(atoms)
            if deeper:
                its, its_bonds, its_ways = deeper
                atoms += its
                held += [{**b, **{key: b[key] + first for key in ("a1", "a2", "narrow") if key in b}} for b in its_bonds]
            else:
                # (its colour, its weight and its side are the look of a label that is not drawn)
                atoms.append((n, {key: v for key, v in atom.items() if key not in ("color", "weight", "labelSide")}))
                its_ways = [0] * len(met[id(n)])
            for bond, way in zip(met[id(n)], its_ways):
                place[id(n), id(bond)] = first + way
        outer = {id(n) for n in ways}
        pairs = {frozenset((b["a1"], b["a2"])) for b in held}
        for bond, ends in joined:
            if outer.isdisjoint(map(id, ends)):
                a, b = (place[id(n), id(bond)] for n in ends)
                made = self.inner_bond(bond, a, b)
                if made is None or a == b or frozenset((a, b)) in pairs:
                    return None
                pairs.add(frozenset((a, b)))
                held.append(made)
        leaves = {}
        for n in ways:
            # (a way out with several bonds says more than which atom it leaves from)
            if len(met[id(n)]) != 1:
                return None
            bond = met[id(n)][0]
            other = next(e for e in (near[bond.get("B")], near[bond.get("E")]) if e is not n)
            if id(other) in outer:
                return None
            leaves[id(n)] = (place[id(other), id(bond)], bond.get("Order", frozenset("1")), self.drawn_from(bond, n))
        if len(atoms) > BEHIND_ATOMS or len(held) > BEHIND_BONDS or len(ways) > BEHIND_WAYS:
            return None
        if any(abs(side - from_) > FAR for n in own for side, from_ in zip(self.at(n.get("p")), self.behind_at)):
            return None
        out = self.ways_out(node, bonds, fragment, ways, leaves, depth)
        return None if out is None else (atoms, held, out)

    def ways_out(self, node, bonds, fragment, ways, leaves, depth):
        """The place of the atom that each of `bonds` goes to: with several ways out to different atoms, by the two orders
        the file gives, the label's of its bonds and the structure's of its ways out."""
        if not ways or len(bonds) != len(ways) and (bonds or depth > 1):
            return None
        if not bonds:
            return None if any(drawn not in EVEN for *_, drawn in leaves.values()) else [leaves[id(n)][0] for n in ways]
        order = [leaves[id(n)] for n in ways]
        if len(set(order)) > 1:
            outer, inner = node.get("BondOrdering", ()), fragment.get("ConnectionOrder", ())
            by_id = {n.id: leaves[id(n)] for n in ways}
            if len(set(outer)) != len(ways) or set(outer) != {b.id for b in bonds} or len(outer) != len(inner) or set(inner) != set(by_id):
                return None
            to = dict(zip(outer, (by_id[i] for i in inner)))
            order = [to[b.id] for b in bonds]
        # (a way out is drawn single as a rule, whatever the bond to the label is; another order must be that bond's)
        if any(says not in (frozenset("1"), b.get("Order", frozenset("1"))) for b, (_, says, _) in zip(bonds, order)):
            return None
        # (so it is drawn plain; one of one width all along says nothing of either end, and the bond on the page is the one that
        # counts; one drawn as the bond to the label is, that bond again, says nothing more either)
        far = [next((n for n in (b.get("B"), b.get("E")) if n != node.id), None) for b in bonds]
        if any(drawn not in (*EVEN, self.drawn_from(b, end)) for b, (*_, drawn), end in zip(bonds, order, far)):
            return None
        return [place for place, *_ in order]

    def drawn_from(self, bond, end):
        """How a bond is drawn, and of a wedge whether it is narrow at `end`, one of its two ends: an atom, or its id."""
        kind, narrow = re.fullmatch("(.*?)(Begin|End)?", bond.get("Display", "Solid")).groups()
        return kind, narrow and bond.get(narrow[0]) == getattr(end, "id", end)

    def inner_bond(self, bond, a, b):
        """A bond of a structure behind a label; none for a dative one, whose direction has no place there."""
        made = self.bond(bond, 0, a, b)
        if "dative" in made:
            return None
        # (on which side its second line is, is how it is drawn alone)
        made.pop("doubleMode", None)
        if made.get("display") == "hashed":
            del made["display"]
            self.say("hashed bonds behind labels", how="nearly", as_="plain bonds")
        self.say_properties(bond)
        self.gather_tags(bond)
        return {"a1": a, "a2": b, **made}

    def beside(self, fragment):
        """What a structure behind a label holds besides its atoms and bonds."""
        self.say_properties(fragment)
        shown = [thing for thing in fragment.children if thing.get("Visible") is not False]
        twice = {id(later) for _, later in _given_twice(*([t for t in shown if t.kind in kinds] for kinds in (("graphic",), ("arrow", "curve"))))}
        for thing in shown:
            if id(thing) in twice:
                continue
            if thing.kind in ("graphic", "arrow"):
                self.say("lines and shapes behind labels")
            elif thing.kind == "curve":
                self.say_properties(thing)
                self.gather_tags(thing)
                self.say({True: "curved arrows", False: "curves"}[any(self.heads_of(thing))])
            elif thing.kind == "n":
                self.gather_tags(thing)
            elif tables.OBJECTS[thing.kind].said:
                self.say(tables.OBJECTS[thing.kind].said)

    def labelled(self, node):
        return any(clean(run.get("text", "")).strip() for text in node.of("t")[:1] for run in text.of("s"))

    def stated_atom(self, node, i):
        """An atom, and what is said of it."""
        out = self.atom(node, i)
        if kind := STEREO_KINDS.get(node.get("EnhancedStereoType")):
            # (one with no number is in the first group; that of absolute ones has none)
            n = node.get("EnhancedStereoGroupNum", 1)
            if kind == "abs":
                out["stereoGroup"] = {"kind": kind}
            elif 1 <= n <= STEREO_MOST:
                out["stereoGroup"] = {"kind": kind, "n": n}
            else:
                self.say("enhanced stereo groups", atoms=i)
        self.say_properties(node, atoms=i)
        return out

    def atom(self, node, i):
        kind = node.get("NodeType", "Element")
        if kind == "ElementList" and node.get("ElementList"):
            return {"el": "L", "list": node.get("ElementList"), **self.own_colour(node.get("color"))}
        if kind == "LinkNode":
            self.say("repeat counts of link atoms", atoms=i)
        label = node.of("t")
        words = self.label(label[0], node, i) if label else None
        several = kind in ("MultiAttachment", "VariableAttachment")
        if words:
            # (the name of a group of alternatives, or of the generic group R, as the file says this one is, may be a number of
            # Meno's R atom)
            generic = kind == "GenericNickname" and (node.get("GenericNickname") or "").strip() == "R"
            if (generic or kind == "NamedAlternativeGroup") and (number := re.fullmatch("R([1-9][0-9]{0,2})", words["el"])):
                words.update(el="R#", rgroups=[int(number[1])])
            # (the words win over the properties: what those say besides is said, not added)
            shown = words["el"]
            if node.get("Charge") and not SIGN.search(shown):
                if node.of("fragment"):
                    self.unshown.add(id(node))
                else:
                    self.say("charges the labels do not show", atoms=i)
            # (a mass and unpaired electrons have a meaning on an element alone)
            if kind == "Element" and node.get("Isotope") and str(node.get("Isotope")) not in shown and not re.match("[DT](?![a-z])", shown):
                self.say("isotopes the labels do not show", atoms=i)
            if (kind == "Element" or several) and node.get("Radical", "None") != "None":
                self.say("radicals the labels do not show", atoms=i)
            self.hydrogens(node, i, words if kind == "Element" and shown in tables.SYMBOLS else None)
            if "color" not in words:
                words.update(self.own_colour(node.get("color")))
            return words
        out = self.own_colour(node.get("color"))
        if several:
            # (they are spread over the atoms the point stands for, which no atom of Meno's says)
            if node.get("Charge"):
                self.say("charges spread over several atoms", atoms=i)
            if node.get("Radical", "None") != "None":
                self.say("radicals spread over several atoms", atoms=i)
            self.of_no_element(node, i, ("Isotope",))
            return {"el": "*", **out}
        if id(node) in self.on.open_ends:
            # (where one of several alternatives is joined to the rest: an open end, of no element)
            self.of_no_element(node, i)
            return {"el": "*", **out}
        if kind != "Element" and not (kind == "LinkNode" and node.get("Element")):
            self.say("points with no label", how="nearly", as_="question marks", atoms=i)
            self.of_no_element(node, i)
            return {"el": "?", **out}
        try:
            out["el"] = tables.symbol(node.get("Element", 6))
        except ValueError:
            self.say("atoms of no element", how="nearly", as_="question marks", atoms=i)
            self.of_no_element(node, i)
            return {**out, "el": "?"}
        self.hydrogens(node, i, out)
        for name, key, least, most in (("Charge", "charge", -15, 15), ("Isotope", "isotope", 1, 400)):
            value = node.get(name)
            if value and least <= value <= most:
                out[key] = value
            elif value:
                self.say(f"{key}s out of range", how="damaged", atoms=i)
        if node.get("Radical", "None") != "None":
            out["radical"] = node.get("Radical").lower()
        return out

    def of_no_element(self, node, i, names=("Charge", "Isotope", "Radical")):
        """What the file gives a point that is drawn with no element, and only an atom of one can have: said."""
        for name, what in (("Charge", "charges on points with no element"), ("Isotope", "isotopes on points with no element"), ("Radical", "radicals on points with no element")):
            if name in names and node.get(name) not in NOTHING:
                self.say(what, atoms=i)

    def hydrogens(self, node, i, element):
        """A stated count of hydrogens is passed on to `element`, an atom given by an element's symbol alone; one the
        drawing cannot hold is said. On a group's label, which writes its own hydrogens, and on a query atom the count
        says nothing the drawing lacks: it is passed over, and nothing is said."""
        count = node.get("NumHydrogens")
        if count is None or element is None:
            return
        if 0 <= count <= 20:
            element["hydrogens"] = count
        else:
            self.say("hydrogen counts set on atoms", atoms=i)

    def face(self, run, setting, holders):
        """How a run's letters are drawn. One that says anything of its look and not this is plain; one that says
        nothing at all has the look of the words it is among."""
        if "face" in run.props or any(name in run.props for name in ("font", "size", "color")):
            return run.get("face", 0)
        return self.setting(setting, holders) or 0

    def label(self, text, node, i):
        """An atom's label as drawn, its colour and its weight where all of it has them; none where it says nothing."""
        runs = [(r, clean(r.get("text", ""))) for r in text.of("s")]
        runs = [(r, w) for r, w in runs if w.strip()]
        shown = self.on_one_line("".join(w for _, w in runs))
        if not shown:
            return None
        if len(shown) > 200:
            self.say("letters of labels past the 200th", len(shown) - 200, atoms=i)
        first = (text, node)
        numbered = shown if R_ALONE.fullmatch(shown) else self.on_one_line(self.numbered(runs, first, i))
        out = {"el": numbered if len(numbered) <= 200 else shown[:200]}
        colours = {r.get("color") for r, _ in runs}
        plain = self.setting("LabelFace", first) or 0
        bold = {bool(self.face(r, "LabelFace", first) & tables.BOLD) for r, _ in runs}
        if len(colours) == 1:
            out.update(self.own_colour(colours.pop()))
        if bold == {True} and not plain & tables.BOLD:
            out["weight"] = "bold"
        if side := LABEL_SIDES.get(text.get("LabelAlignment")):
            out["labelSide"] = side
        if any(r.get("unsure") for r, _ in runs):
            self.say("labels in letters of a set that is not known", how="nearly", as_="Latin letters", atoms=i)
        if len(bold) > 1 or len(colours) > 1:
            self.say("labels in several colours or weights", how="nearly", as_="labels in one", atoms=i)
        return out

    def on_one_line(self, words):
        return re.sub(r"\s*[\n\t]\s*", "", words).strip()

    def numbered(self, runs, holders, i):
        """The words of a label's runs, with `^` before each number that they raise straight after an R: so Meno writes the
        number of an R atom beside other letters, and any other figure there is a count. One raised with a sign after it is a
        charge."""
        words = "".join(w for _, w in runs)
        high = [self.face(r, "LabelFace", holders) & FORMULA == tables.HIGH for r, w in runs for _ in w]
        out, last = "", 0
        for m in re.finditer("(?<=R)[0-9]+(?:,[0-9]+)*", words):
            start, end = m.span()
            if not high[start] or end < len(words) and high[end] and SIGN.match(words[end]):
                continue
            if not all(high[start:end]):
                # (with `^` before them all of these figures would be the number)
                self.say("raised numbers of R with lowered figures behind them", how="nearly", as_="lowered figures", atoms=i)
                continue
            out, last = out + words[last:start] + "^", start
        return out + words[last:]

    def bond(self, bond, i, a, b):
        orders = bond.get("Order", frozenset("1"))
        near = None
        if len(orders) > 1:
            out = {"order": 2 if orders == {"2", "1.5"} else 1}
            if orders in QUERIES:
                out["query"] = QUERIES[orders]
            else:
                near = ("bonds of several orders", "single bonds")
        else:
            (order,) = orders
            if order in ("1", "2", "3"):
                out = {"order": int(order)}
            elif order == "4":
                out = {"order": 3, "quadruple": True}
            elif order in ("dative", "hydrogen"):
                out = {"order": 1, order: True}
            elif order == "1.5":
                # (aromatic: which of its ring's bonds are double is Meno's to settle)
                out = {"order": 4}
            else:
                near = ({"ionic": "ionic bonds", "threecenter": "three-centre bonds"}.get(order, f"bonds of order {order}"), "single bonds")
                out = {"order": 1}
        if near:
            self.say(near[0], how="nearly", as_=near[1], bonds=i)
        display = bond.get("Display", "Solid")
        if out["order"] == 2 and bond.get("DoublePosition"):
            # (seen from its first atom to its second, on the page: the same side in both)
            out["doubleMode"] = bond.get("DoublePosition").lower()
        if display != "Solid":
            self.display(display, out, i, a, b)
        # (where it says nothing of its second line, that is as its first)
        if out["order"] == 2 and bond.get("Display2", display) != display:
            self.say("second lines of bonds drawn otherwise", how="nearly", as_="plain lines", bonds=i)
        return out

    def display(self, display, out, i, a, b):
        end = re.fullmatch("(.*?)(Begin|End)?", display)
        looks, near = DISPLAYS[end[1]]
        if out["order"] == 2 and display == "Wavy":
            out["stereo"] = "either"
        elif out["order"] == 3 or out["order"] == 2 and display != "Bold":
            self.say("double or triple bonds drawn with wedges or broken lines", how="nearly", as_="plain bonds", bonds=i)
        elif out["order"] == 4 and "stereo" in looks:
            # (a wedge or a wavy line is a single bond's alone)
            self.say("aromatic bonds drawn as wedges or wavy bonds", how="nearly", as_="plain bonds", bonds=i)
        else:
            out.update(looks)
            if out.get("stereo") in ("up", "down"):
                out["narrow"] = a if end[2] == "Begin" else b
            if near:
                self.say(near[0], how="nearly", as_=near[1], bonds=i)

    def attachments(self, made, ends, near):
        """A bond to several atoms at once, or to any one of them: those its end lists."""
        for node in ends:
            kind = node.get("NodeType")
            if kind not in ("MultiAttachment", "VariableAttachment"):
                continue
            named = [near.get(n) or self.on.by_id.get(n) for n in node.get("Attachments", ())]
            atoms = [self.atom_ids.get(id(n)) for n in named]
            if 2 <= len(atoms) <= 24 and None not in atoms and "endpoints" not in made:
                made["endpoints"] = atoms
                made["attach"] = "all" if kind == "MultiAttachment" else "any"
            else:
                self.say("bonds to several atoms", how="nearly", as_="bonds to a point", bonds=made["id"])

    def maps(self):
        """The atoms a reaction's steps say are one, before and after, have one number. Where the numbers would say a
        pair more than the file does - of an atom that two others become, one of them from a third - none is given."""
        stated, lost, of = [], 0, {}

        def first(n):
            while of[n] != n:
                of[n] = n = of[of[n]]
            return n

        for step in self.on.steps:
            pairs = []
            for given in dict.fromkeys(pair for name in ATOM_MAPS for pair in step.get(name, ())):
                a, b = (id(self.on.by_id.get(i)) for i in given)
                if a in self.made and b in self.made and a != b:
                    pairs.append((a, b))
                    of.setdefault(a, a)
                    of.setdefault(b, b)
                    of[first(b)] = first(a)
                else:
                    lost += 1
            stated.append(pairs)
        # by set of atoms that are one, and by step: which of them are before it, which after, and how many pairs it says
        told = {}
        for n, pairs in enumerate(stated):
            for a, b in pairs:
                before, after, count = told.setdefault(first(a), {}).setdefault(n, (set(), set(), []))
                before.add(a)
                after.add(b)
                count.append(1)
        for steps in told.values():
            if self.mapped == MAPS_MOST or any(len(before) * len(after) != len(count) for before, after, count in steps.values()):
                lost += sum(len(count) for *_, count in steps.values())
                continue
            # (counted on from page to page: atoms of two pages are never one)
            self.mapped += 1
            for before, after, _ in steps.values():
                for atom in before | after:
                    self.made[atom]["map"] = self.mapped
        if lost:
            self.say("pairs of mapped atoms", lost)

    def crossings(self):
        """Of two bonds that cross, the one further back in the file is drawn behind. One the file gives no depth is at
        0; of two at one depth the file does not tell."""
        if len({z for *_, z, _ in self.on.laid}) < 2:
            return
        # (each with those that start, from the left, before it ends)
        laid = sorted(self.on.laid, key=lambda bond: bond[0][0])
        behind = {}
        for n, (p, q, z, one) in enumerate(laid):
            for m in range(n + 1, len(laid)):
                r, s, depth, other = laid[m]
                if r[0] > q[0]:
                    break
                self.looked += 1
                if self.looked > PAIRS_MOST:
                    # (said once, of the whole file)
                    if self.looked == PAIRS_MOST + 1:
                        self.say("which of two crossing bonds is in front")
                    return
                if z != depth and {one["a"], one["b"]}.isdisjoint((other["a"], other["b"])) and _cross(p, q, r, s):
                    back, front = (one, other) if z < depth else (other, one)
                    behind.setdefault(back["id"], (back, []))[1].append(front["id"])
        for back, fronts in behind.values():
            back["behind"] = sorted(fronts)[:100]

    # words

    def caption(self, text):
        self.say_properties(text)
        whole, runs, size, font = self.runs(text)
        if not whole.strip():
            return
        i = len(self.captions) + 1
        if utf16(whole) > 200_000:
            self.say("words longer than 200000 letters")
            return
        box, place = text.get("BoundingBox"), text.get("p")
        align = self.words_side(text)
        named, told = self.on.named_at.get(id(text), (None, bool(box)))
        if box:
            at = ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
        elif place:
            at = self.about(whole, place, size or 12, align)
        elif named:
            at = named
        else:
            self.say("words with no place", how="damaged")
            return
        if text.id in self.on.pluses_named and whole.strip() == "+":
            self.plus(at)
            if not told:
                # (a plus sign has no name to put the mark on)
                self.say("plus signs whose exact place the file does not give", how="nearly", as_="plus signs at about their place")
            return
        start = self.begins(text)
        x, y = self.at(start or at)
        made = {"id": i, **({"start": {"x": x, "y": y}} if start else {"x": x, "y": y}), "text": whole}
        if not start and not told:
            self.say("words whose exact place the file does not give", how="nearly", as_="words at about their place", captions=i)
        if align != "Center":
            made["align"] = {"Right": "right", "Full": "justify"}.get(align, "left")
        if box and (text.get("WordWrapWidth") or 0) > 0 and box[0] != box[2]:
            made["width"] = max(round(abs(box[2] - box[0]) * self.scale, 6), SHORT)
        if align in NO_SIDES and ("\n" in whole.strip() or "width" in made):
            # (one line looks the same whichever side it is set to)
            self.say("words in lines whose alignment is not told", how="nearly", as_="words set to the left", captions=i)
        if size and 0.4 <= size <= 2880 and size != self.label_size:
            made["size"] = size
        if font not in (self.setting("LabelFont"), self.setting("CaptionFont")):
            made.update(self.typeface(font))
        if marks := self.marks(runs, font):
            made["marks"] = marks
        if any(r.get("unsure") for r in text.of("s")):
            self.say("words in letters of a set that is not known", how="nearly", as_="Latin letters", captions=i)
        if len({r[1] for r in runs}) > 1:
            self.say("words in several sizes", how="nearly", as_="words in one size", captions=i)
        if any(r[3] & (tables.UNDERLINE | tables.OUTLINE | tables.SHADOW) for r in runs):
            self.say("underlined, outlined or shadowed words", how="nearly", as_="plain words", captions=i)
        # (in degrees or in 65536ths of one: which, is not told of this form, so no angle is taken for a whole turn)
        if text.get("RotationAngle"):
            self.say("turned words", how="nearly", as_="upright words", captions=i)
        self.captions.append(made)
        self.on.drawn_words[id(text)] = i

    def say_alternatives(self):
        """What a drawing does not say of each group of alternatives: that its structures are what its name may be."""
        placed = {id(fragment) for fragment in self.on.placed}
        for _, name, structures in self.on.alternatives:
            i = self.on.drawn_words.get(id(name))
            on = {"captions": i} if i else {}
            if any(id(f) in placed and f.of("n") for f in structures):
                self.say("alternative groups", how="nearly", as_="separate structures", **on)
            else:
                self.say("alternative groups of which no structure is drawn", **on)

    def runs(self, text):
        """The words of a text; its runs, each its words, size, typeface, face and colour; and the size and typeface of
        the longest."""
        first = (text,)
        size, font = self.setting("CaptionSize", first), self.setting("CaptionFont", first)
        runs = []
        for r in text.of("s"):
            if words := clean(r.get("text", "")):
                runs.append((words, r.get("size", size), r.get("font", font), self.face(r, "CaptionFace", first), r.get("color")))
        if runs:
            _, size, font, *_ = max(runs, key=lambda r: len(r[0]))
        return "".join(r[0] for r in runs), runs, size, font

    def begins(self, text):
        """Where words begin, the left end of their first line's baseline, where the file tells it; else none. Of words
        set to the left alone is their place told to be that. Turned words, drawn upright, stand about the middle of
        their box where they have one."""
        if self.words_side(text) != "Left" or text.get("RotationAngle") and text.get("BoundingBox"):
            return None
        return text.get("p")

    def about(self, words, place, size, align):
        """The middle of words whose box the file does not give, by their place on their first line's baseline: a letter
        taken as half as wide as its size, a line as 1.2 times as high."""
        wide, high = self.rough(words, size)
        x = place[0] + {"Center": 0, "Right": -wide / 2}.get(align, wide / 2)
        return x, place[1] - 0.9 * size + high / 2

    def rough(self, words, size):
        """How wide and high words are, about."""
        lines = words.split("\n")
        return max(map(len, lines)) * size / 2, 1.2 * size * len(lines)

    def words_side(self, text):
        """The side words are set to. Automatically is for an atom's label alone, says the published text: other words are
        then set as those are that say nothing, to the left."""
        side = text.get("CaptionJustification") or text.get("Justification") or self.setting("CaptionJustification") or self.setting("Justification")
        return "Left" if side in (None, "Auto") else side

    def typeface(self, font):
        """A typeface by its id, where its name is one a typeface has in Meno: letters, digits, spaces and a few signs."""
        name = self.file.fonts.get(font)
        if not name:
            return {}
        if len(name) > 120 or not all(unicodedata.category(c)[0] in "LM" or unicodedata.category(c) in ("Nd", "Zs") or c in "-_.'&+" for c in name):
            self.say("typefaces of names that do not read")
            return {}
        return {"font": name}

    def marks(self, runs, font):
        """The marks of the runs of words. In a run whose face says it is a formula the counts are lowered: the digits after
        a letter or a closing bracket, whichever run that is in."""
        whole = "".join(words for words, *_ in runs)
        counts = {n for m in re.finditer(r"(?<=[^\W\d_])[0-9]+|(?<=[)\]}])[0-9]+", whole) for n in range(*m.span())}
        out, start, first = [], 0, 0
        pieces = []
        for words, _, its, face, colour in runs:
            if face & FORMULA == FORMULA:
                for low, held in itertools.groupby(range(len(words)), lambda n: first + n in counts):
                    held = list(held)
                    pieces.append((words[held[0]:held[-1] + 1], its, face & ~FORMULA | (tables.LOW if low else 0), colour))
            else:
                pieces.append((words, its, face, colour))
            first += len(words)
        for words, its, face, colour in pieces:
            end = start + utf16(words)
            mark = {
                **({"bold": True} if face & tables.BOLD else {}),
                **({"italic": True} if face & tables.ITALIC else {}),
                **({"script": "sub"} if face & tables.LOW else {"script": "sup"} if face & tables.HIGH else {}),
                **self.own_colour(colour),
                **(self.typeface(its) if its != font else {}),
            }
            if mark:
                out.append({"from": start, "to": end, **mark})
            start = end
        return out

    def plus(self, at):
        x, y = self.at(at)
        self.pluses.append({"id": len(self.pluses) + 1, "x": x, "y": y})

    # lines, arrows, shapes

    def meet_groups(self):
        """The groups in brackets of the page, each with what it is for. That and how its copies are joined stand on the
        brackets and on the group: the published text reads them from the brackets. Only of brackets that say nothing, or
        are not in the file, does the group itself tell."""
        for thing in self.on.bracketed:
            graphics = {id(g): g for a in thing.of("bracketattachment") if (g := self.on.by_id.get(a.get("GraphicID"))) and g.kind == "graphic"}
            held = _Bracketed(thing, list(graphics.values()))
            uses, patterns = self.stated(held, "BracketUsage"), self.stated(held, "PolymerRepeatPattern")
            held.unread = thing.cut or any(t.unread & {"BracketUsage", "PolymerRepeatPattern"} for t in (thing, *held.graphics))
            held.differs = len(uses) > 1 or len(patterns) > 1
            held.use, held.pattern = next(iter(uses), "Unspecified"), next(iter(patterns), None)
            self.on.groups.append(held)

    def stated(self, held, name):
        """What is said of a group under `name`, by its brackets or, where they say nothing, by itself: one value, none, or
        those of brackets that say different things."""
        says = {g.get(name) for g in held.graphics} - {None}
        if len(says) > 1:
            # (of two brackets the one may say it, and the other that it says nothing)
            says.discard("Unspecified")
        return says or {held.thing.get(name)} - {None}

    def pair_brackets(self):
        """The brackets of each group in brackets: pairs, or two single ones that make one; and the atoms it holds.
        `paired` has, by the graphic they are drawn as, the group and, of two, the box from the one to the other; `second`,
        the other; `single`, by each bracket of a group that makes no pair, the group."""
        self.paired, self.second, self.single = {}, set(), {}
        drawn = {id(g) for g in self.on.graphics if g.get("GraphicType") == "Bracket" and g.get("BoundingBox")}
        for held in self.on.groups:
            free = [g for g in held.graphics if id(g) in drawn and id(g) not in self.paired and id(g) not in self.second and id(g) not in self.single]
            pairs = [g for g in free if g.get("BracketType", "RoundPair").endswith("Pair")]
            alone = [g for g in free if not g.get("BracketType", "RoundPair").endswith("Pair")]
            for graphic in pairs:
                self.paired[id(graphic)] = (held, None)
            if not pairs and len(alone) == 2 and (box := self.joined(*alone)):
                self.paired[id(alone[0])] = (held, box)
                self.second.add(id(alone[1]))
                pairs, alone = alone, []
            for graphic in alone:
                self.single[id(graphic)] = held
            # (of one that the file breaks off in, what it holds is not known)
            if not held.thing.cut and (pairs or held.kind and not self.too_many):
                self.hold(held)
                self.grouped += len(held.atoms) if held.whole else 0
                self.too_many = self.too_many or self.grouped > GROUPED_MOST

    def joined(self, one, other):
        """The box between two single brackets of one kind that stand upright side by side, each given by its two ends;
        none for any others."""
        if one.get("BracketType") != other.get("BracketType"):
            return None
        (xa, ya, xb, yb), (xc, yc, xd, yd) = one.get("BoundingBox"), other.get("BoundingBox")
        high, tall = abs(yb - ya), abs(yd - yc)
        if abs(xb - xa) > high / 10 or abs(xd - xc) > tall / 10 or not high or not tall:
            return None
        if max(abs(min(ya, yb) - min(yc, yd)), abs(max(ya, yb) - max(yc, yd))) > max(high, tall) / 4:
            return None
        return (xa + xb) / 2, min(ya, yb, yc, yd), (xc + xd) / 2, max(ya, yb, yc, yd)

    def brackets(self, graphic, box):
        """A pair of brackets, round the atoms of its group where it has one. What of the group they do not say is said once
        it is known whether the group is handed over."""
        if group := self.single.get(id(graphic)):
            group.single.append(graphic)
            return
        held, between = self.paired.get(id(graphic), (None, None))
        i = len(self.shapes) + 1
        self.box(graphic, "Bracket", between or box, bool(between))
        if len(self.shapes) < i:
            return
        if held:
            held.shapes.append(i)
            # (round some of them, they would say that these are all)
            if held.atoms and not held.missing:
                self.shapes[-1]["around"] = sorted(held.atoms)
        elif words := BRACKET_USES.get(graphic.get("BracketUsage", "Unspecified"), POLYMER):
            self.say(words, how="nearly", as_="plain brackets", shapes=i)

    def hold(self, held):
        """What a group in brackets holds: the objects it lists, and those of the groups in it, which the published text says
        it holds whole. A label is held where it is listed itself, or all the atoms behind it are."""
        own = {a.get("GraphicID") for g in held.thing.walk() for a in g.of("bracketattachment")} - {None}
        seen, behind, left = set(), {}, [held.thing]
        while left:
            thing = left.pop()
            if thing is None:
                held.missing += 1
            elif id(thing) not in seen:
                seen.add(id(thing))
                # (of a list that does not read, or a thing the file breaks off in, not all is there)
                held.unread = held.unread or thing.cut or "BracketedObjectIDs" in thing.unread
                if thing.kind == "n":
                    label = self.on.label_of.get(id(thing), thing)
                    if label is not thing:
                        behind.setdefault(id(label), (label, set()))[1].update(self.leaves(thing))
                    i = self.atom_ids.get(id(label))
                    held.atoms |= {i} - {None}
                    held.missing += i is None
                elif thing.kind in ("fragment", "group", "altgroup"):
                    left += thing.children
                elif thing.kind == "bracketedgroup":
                    left += [*(self.on.by_id.get(i) for i in thing.get("BracketedObjectIDs", ())), *thing.of("bracketedgroup")]
                elif thing.kind != "b" and id(thing) not in self.on.twice and (thing.id is None or thing.id not in own):
                    held.others += 1
        held.partly = any(id(label) not in seen and its != self.leaves(label) for label, its in behind.values())

    def leaves(self, node):
        """The atoms a node stands for: itself, or those behind it, at any depth, but the points where they are joined on."""
        if id(node) not in self.leaves_of:
            self.leaves_of[id(node)] = {id(n) for n in node.walk() if n.kind == "n" and not n.of("fragment") and n.get("NodeType") != "ExternalConnectionPoint"}
        return self.leaves_of[id(node)]

    def hand_groups_over(self):
        """The groups in brackets of the page, into the drawing; of each other one, its brackets alone, and why."""
        for held in self.on.groups:
            if held.whole and not self.too_many:
                held.number = len(self.groups) + 1
                self.groups.append({"id": held.number, "atoms": sorted(held.atoms), "kind": held.kind})
        outer = self.lying_in()
        for held in self.on.groups:
            if held.number:
                self.group(held, outer.get(held.number))
            else:
                self.plain(held)
        counts = {id(g): self.groups[held.number - 1].get("count") for held in self.on.groups if held.number for g in held.graphics}
        for graphic, tag in self.on.bracket_tags:
            # (words in a tag on a group's brackets, which are its count, letter for letter: Meno draws that itself)
            words = [self.runs(t)[0].strip() for t in tag.of("t")]
            if len(words) != 1 or not words[0] or words[0] != counts.get(id(graphic)):
                self.say(tables.OBJECTS["objecttag"].said)

    def lying_in(self):
        """By the number of each group handed over that lies in another, the innermost of those it lies in. A group lies in the
        one it is an object of in the file, and in those that list it; and so in all that those lie in."""
        groups = {id(held.thing): held for held in self.on.groups}
        holders = {i: set() for i in groups}
        for i, held in groups.items():
            for thing in (*held.thing.of("bracketedgroup"), *(self.on.by_id.get(n) for n in held.thing.get("BracketedObjectIDs", ()))):
                if id(thing) in groups and id(thing) != i:
                    holders[id(thing)].add(i)
        above = {}
        for i, held in groups.items():
            if held.number:
                met, left = set(), [i]
                while left:
                    new = holders[left.pop()] - met
                    met |= new
                    left += new
                above[held.number] = {groups[j].number for j in met} - {None}
        out, deep = {}, {}
        for n, over in sorted(above.items(), key=lambda row: len(row[1])):
            # (the innermost lies in all the others: there is one at most, and none for a group that lies in itself)
            first = next((o for o in over if o not in above[o] and len(above[o]) == len(over) - 1), None)
            deep[n] = 1
            if first and deep[first] < GROUPS_DEEP:
                out[n], deep[n] = first, deep[first] + 1
            elif over:
                self.say("how groups in brackets lie in one another", atoms=self.groups[n - 1]["atoms"][0])
        return out

    def group(self, held, outer):
        """The rest of a group that is handed over, and what of it Meno has no place for."""
        made, on = self.groups[held.number - 1], {"shapes": held.shapes[0]} if held.shapes else {"atoms": min(held.atoms)}
        if held.kind in ("unit", "times") and (count := self.count_of(held, on)):
            made["count"] = count
        if held.pattern in JOINED:
            made["joined"] = JOINED[held.pattern]
        if held.kind == "component" and (order := held.thing.get("ComponentOrder", 0)):
            if 1 <= order <= ORDER_MOST:
                made["order"] = order
            else:
                self.say("places of components in a mixture", **on)
        seen = [g for g in held.graphics if g.get("GraphicType") == "Bracket" and g.get("Visible") is not False]
        if seen and all(g.get("BracketType", "RoundPair") in ("Round", "RoundPair") for g in seen):
            made["round"] = True
        if outer:
            made["in"] = outer
        if held.shapes:
            made["shapes"] = held.shapes[:SHAPES_MOST]
        if self.stated(held, "PolymerFlipType") & {"NoFlip", "Flip"}:
            self.say("how the units of ladder polymers are turned", **on)
        if held.others:
            self.say("words and shapes that brackets hold", held.others, **on)
        # (Meno draws the brackets itself, for each group it takes)
        if any(g.get("BracketType") == "Curly" for g in held.single):
            self.say("curly brackets", how="nearly", as_="square brackets", **on)
        if any(self.colour_of(g.get("color")) not in (None, self.colour_of(FOREGROUND)) for g in seen):
            self.say("coloured brackets", how="nearly", as_="brackets of the usual colour", **on)
        if any(g.get("Visible") is False for g in held.graphics):
            self.say("hidden brackets", how="nearly", as_="brackets that are seen", **on)

    def count_of(self, held, on):
        """How many times a group is there, as the file has it: a repeating unit's label, which the published text takes as n
        where there is none; or a number, for which it takes one that it calls arbitrary, and so none is given here."""
        if held.kind == "unit":
            count = clean(held.thing.get("SRULabel", "" if "SRULabel" in held.thing.unread else "n")).strip()
        else:
            n = held.thing.get("RepeatCount", 0)
            count = "" if n <= 0 else str(int(n)) if n == int(n) else format(Decimal(repr(n)), "f")
        if not count:
            self.say("groups in brackets whose count the file does not give", how="nearly", as_="groups with no count", **on)
        elif "\n" in count or utf16(count) > COUNT_MOST:
            self.say("groups in brackets whose count is too long", how="nearly", as_="groups with no count", **on)
        else:
            return count
        return None

    def plain(self, held):
        """What is said of a group in brackets that is not handed over: what it is for, and why its brackets alone are drawn."""
        on = {"shapes": held.shapes[0]} if held.shapes else {}
        for graphic in held.single:
            self.box(graphic, "Bracket", graphic.get("BoundingBox"))
        words = None if held.differs else BRACKET_USES.get(held.use, POLYMER)
        if held.differs:
            self.say("groups whose brackets say different things of them", **on)
        elif words and held.shapes:
            self.say(words, how="nearly", as_="plain brackets", **on)
        elif words:
            self.say(words)
        elif not held.shapes:
            self.say("groups whose brackets are not drawn")
        if held.missing and (held.kind or held.shapes):
            self.say("atoms in brackets that are not in the drawing", held.missing, **on)
        if held.kind and self.too_many:
            self.say("groups in brackets past what a drawing holds", **on)
        elif held.kind and held.partly:
            self.say("groups in brackets round a part of a label", **on)
        elif held.kind and not (held.atoms or held.missing or held.unread):
            self.say("groups in brackets that name no atom", **on)
        if held.others and held.shapes:
            self.say("words and shapes that brackets hold", held.others, **on)

    def graphic(self, graphic):
        kind, box = graphic.get("GraphicType", "Undefined"), graphic.get("BoundingBox")
        self.say_properties(graphic)
        if id(graphic) in self.second:
            return
        if kind == "Symbol" and box and graphic.id in self.on.pluses_named:
            # (a symbol's first point is its middle, its second only how large it is)
            self.plus(box[:2])
        elif id(graphic) in self.on.ways:
            self.curved(graphic, self.on.ways[id(graphic)])
        elif kind == "Arc" and graphic.get("ArrowType"):
            self.say("curved arrows")
        elif kind in ("Arc", "Orbital") or kind == "Symbol" and not self.letter_of(graphic):
            self.say({"Arc": "arcs", "Orbital": "orbitals", "Symbol": "symbols (charges, electrons and the like)"}[kind])
        elif kind == "Undefined":
            self.say("graphics of no kind given")
        elif not box:
            self.say("lines and shapes with no place", how="damaged")
        elif kind == "Symbol":
            self.letter(graphic, box[:2])
        elif kind == "Line":
            self.line(graphic, box[:2], box[2:])
        elif kind == "Oval":
            self.oval(graphic, box[:2], box[2:])
        elif kind == "Bracket":
            self.brackets(graphic, box)
        else:
            self.box(graphic, kind, box)

    def letter_of(self, symbol):
        """The letter a symbol is, where it is one. One that the file says stands for a property of another thing, an
        atom's charge, is none: it would be there twice."""
        if symbol.get("RepresentsProperty") or symbol.of("represent"):
            return None
        return LETTERS.get(symbol.get("SymbolType", "LonePair"))

    def letter(self, symbol, middle):
        """A symbol that is a letter, as words of that letter about its middle. Its second point tells how large it is, but
        not by which measure, so the letter has the size of words that are given none."""
        i, (x, y) = len(self.captions) + 1, self.at(middle)
        ink = self.own_colour(symbol.get("color"))
        self.captions.append({"id": i, "x": x, "y": y, "text": self.letter_of(symbol), **({"marks": [{"from": 0, "to": 1, **ink}]} if ink else {})})
        self.say("daggers, plus and minus signs", how="nearly", as_="letters of the usual size", captions=i)

    def line(self, graphic, p1, p2):
        types = graphic.get("ArrowType", frozenset())
        if not types:
            # (it says no head of an arrow with one at its tail alone, too: the newer form of it does)
            heads = self.heads_given(self.on.later.get(id(graphic), graphic))
            if "whole" in heads or "half" in heads:
                self.with_heads(graphic, *self.headed(graphic, p1, p2), heads)
            elif (i := self.plain_line(graphic, p1, p2)) and "untold" in heads:
                self.say("arrows whose kind is not told", how="nearly", as_="plain lines", shapes=i)
            return
        made = self.pointing(graphic, *self.headed(graphic, p1, p2))
        if made is None:
            return
        i = made["id"]
        kind = next((ARROW_KINDS[t] for t in ("NoGo", "Equilibrium", "RetroSynthetic", "Dipole") if t in types), None)
        if kind:
            made["kind"] = kind
        elif "Resonance" in types:
            made["heads"] = 2
        for name, what in (("HalfHead", "half-headed arrows"), ("Hollow", "hollow arrows")):
            if name in types:
                self.say(what, how="nearly", as_="plain arrows", arrows=i)
        if "NoGo" in types and types & {"Resonance", "Equilibrium", "RetroSynthetic", "Dipole"}:
            self.say("crossed-out arrows of another kind", how="nearly", as_="plain crossed-out arrows", arrows=i)

    def plain_line(self, thing, p1, p2):
        """A line with no head; its id, none where it has no length."""
        i, lines = len(self.shapes) + 1, thing.get("LineType", frozenset())
        (x0, y0), (x1, y1) = self.at(p1), self.at(p2)
        if (x0, y0) == (x1, y1):
            self.say("lines of no length", how="damaged")
            return None
        self.shape({"kind": "line", "x0": x0, "y0": y0, "x1": x1, "y1": y1, **self.look(thing)})
        self.near_lines(lines, "Bold" in lines, shapes=i)
        return i

    def heads_given(self, arrow):
        """What the newer properties say there is at an arrow's head end and at its tail end: "none", "whole", "half" or
        "untold"; None, where they say nothing."""

        def head(word):
            return "half" if "half" in word else HEADS_GIVEN.get(word, "untold")

        given = [arrow.get(name) for name in ("ArrowHeadHead", "ArrowHeadTail")]
        return [None if word is None else head(word.strip().lower()) for word in given]

    def with_heads(self, thing, tail, head, heads):
        """An arrow with the heads `heads` says: one at its tail alone is an arrow to there."""
        there = [h in ("whole", "half") for h in heads]
        made = self.pointing(thing, *((head, tail) if there == [False, True] else (tail, head)))
        if made is None:
            return None
        if all(there):
            made["heads"] = 2
        if "half" in heads:
            self.say("half-headed arrows", how="nearly", as_="plain arrows", arrows=made["id"])
        return made

    def look(self, thing):
        return {**({"dash": True} if "Dashed" in thing.get("LineType", ()) else {}), **self.own_colour(thing.get("color"))}

    def pointing(self, thing, tail, head):
        """A plain arrow from tail to head, put into the drawing, as `thing` says its line is; none where it has no length."""
        (x0, y0), (x1, y1) = self.at(tail), self.at(head)
        length = math.hypot(x1 - x0, y1 - y0)
        if length < SHORT:
            self.say("lines of no length", how="damaged")
            return None
        if length > 2 * FAR:
            # (from corner to corner it may be longer than a drawing is wide)
            self.say("words, lines and shapes placed too far out for a drawing")
            return None
        i, lines = len(self.arrows) + 1, thing.get("LineType", frozenset())
        made = {"id": i, "x": (x0 + x1) / 2, "y": (y0 + y1) / 2, "angle": math.atan2(y1 - y0, x1 - x0), "length": length, **self.look(thing)}
        if "Bold" in lines:
            made["weight"] = "thick"
        self.near_lines(lines, False, arrows=i)
        self.arrows.append(made)
        return made

    def arrow(self, arrow):
        """An arrow of the newer kind: from its tail to its head, with the heads it is given; one that is given none is a
        line. That it is a dipole's is told; the values that give it any other kind are not in the published text, so
        where its heads are not told, or its shaft is two lines, it is a plain one, and said."""
        self.say_properties(arrow)
        self.gather_tags(arrow)
        if arrow.get("AngularSize"):
            self.say("curved arrows")
            return
        ends = _ends(arrow)
        if ends is None:
            self.say("arrows whose ends the file does not give")
            return
        heads, dipole = self.heads_given(arrow), arrow.get("Dipole")
        told = "untold" not in heads and any(heads)
        if told and not dipole and set(heads) <= {None, "none"}:
            if (i := self.plain_line(arrow, *ends)) and arrow.get("NoGo") not in NOTHING:
                self.say("arrows that may be crossed out", how="nearly", as_="arrows with no cross", shapes=i)
            return
        made = self.with_heads(arrow, *ends, heads)
        if made is None:
            return
        if dipole:
            made.pop("heads", None)
            made["kind"] = "dipole"
        if arrow.get("NoGo") not in NOTHING:
            self.say("arrows that may be crossed out", how="nearly", as_="arrows with no cross", arrows=made["id"])
        elif not dipole and (not told or arrow.get("ArrowShaftSpacing") not in NOTHING):
            self.say("arrows whose kind is not told", how="nearly", as_="plain arrows", arrows=made["id"])

    def near_lines(self, lines, bold, **on):
        if "Wavy" in lines:
            self.say("wavy lines", how="nearly", as_="straight lines", **on)
        if bold:
            self.say("bold lines", how="nearly", as_="lines of the usual width", **on)

    def headed(self, graphic, p1, p2):
        """An arrow's two ends, its tail first. Of a line's two points the first is where its head is; where the file gives
        a head and a tail besides that run the other way, on it or on its newer form, those say."""
        tail, head = _ends(graphic) or _ends(self.on.later.get(id(graphic), graphic)) or (None, None)
        if head and (head[0] - tail[0]) * (p2[0] - p1[0]) + (head[1] - tail[1]) * (p2[1] - p1[1]) > 0:
            return p1, p2
        return p2, p1

    def oval(self, graphic, middle, end):
        """An oval, given by its middle and the end of its longer half axis: a circle is that, and of any other the
        file does not tell how wide it is."""
        types, size = graphic.get("OvalType", frozenset()), math.dist(middle, end)
        if "Circle" not in types:
            self.say("ovals whose shorter axis the file does not give")
        elif not size:
            self.say("circles of no size", how="damaged")
        else:
            self.box(graphic, "Oval", (middle[0] - size, middle[1] - size, middle[0] + size, middle[1] + size))

    def box(self, graphic, kind, box, paired=False):
        (xa, ya), (xb, yb) = self.at(box[:2]), self.at(box[2:])
        if xa == xb or ya == yb:
            self.say("shapes and brackets given by two points on one line")
            return
        i = len(self.shapes) + 1
        ink = self.own_colour(graphic.get("color")).get("color")
        made = {"x0": min(xa, xb), "y0": min(ya, yb), "x1": max(xa, xb), "y1": max(ya, yb), **({"stroke": ink} if ink else {})}
        if kind == "Bracket":
            sort = graphic.get("BracketType", "RoundPair") + ("Pair" if paired else "")
            if not sort.endswith("Pair"):
                self.say("single brackets")
                return
            made.update(kind="brackets", **({"round": True} if sort == "RoundPair" else {}))
            if sort == "CurlyPair":
                self.say("curly brackets", how="nearly", as_="square brackets", shapes=i)
        else:
            oval = kind == "Oval"
            types = graphic.get("OvalType" if oval else "RectangleType", frozenset())
            made["kind"] = "ellipse" if oval else "rect"
            if "Dashed" in types:
                made["dash"] = True
            if "Filled" in types:
                made["fill"] = ink or self.colour_of(FOREGROUND)
            for names, what in (({"RoundEdge"}, "rounded corners"), ({"Shadow", "Shadowed", "Shaded"}, "shades and shadows of shapes"), ({"Bold"}, "bold lines")):
                if types & names:
                    self.say(what, how="nearly", as_="plain shapes", shapes=i)
        self.shape(made)

    # curves

    def heads_of(self, curve):
        """What heads a curve has at its start, and at its end."""
        return [curve.get("CurveType", frozenset()) & heads for heads in CURVE_HEADS]

    def lay_curves(self):
        """The curves of the page, and its arcs with a head, that are put down, and where each goes; of the other curves, why
        each is left out. (Before the page is measured: what is left out takes no room.)"""
        for thing in self.on.newer:
            if thing.kind == "curve":
                self.say_properties(thing)
                self.gather_tags(thing)
                if way := self.way_of(thing):
                    self.on.ways[id(thing)] = way
        for graphic in self.on.graphics:
            if graphic.get("GraphicType") == "Arc" and (way := self.way_of_arc(graphic)):
                self.on.ways[id(graphic)] = way

    def way_of(self, curve):
        """Where a curve goes, in the file's places: the points of a pen's stroke along it; or, of one with a head, where it
        comes from, a point about halfway and where it goes to, with its heads. None where it is left out, and said.

        Its points are taken as a chain of cubic pieces, each of four points, the last of one the first of the next
        (`_chained`)."""
        types, heads = curve.get("CurveType", frozenset()), self.heads_of(curve)
        closed = "Closed" in types or curve.get("Closed") is True
        points = _chained(curve.get("CurvePoints"), closed)
        if any(heads) and (closed or types & NO_STROKES):
            # (the published text rules these out, and an arrow with two heads at one end)
            self.say("curved arrows that are closed, filled, shaded or doubled")
        elif any(len(at) > 1 for at in heads):
            self.say("curved arrows with two heads at one end")
        elif types >= {"HeadAtStart", "HalfHeadAtEnd"} or types >= {"HalfHeadAtStart", "HeadAtEnd"}:
            self.say("curved arrows with a whole head and a half one")
        elif types & NO_STROKES:
            self.say("filled, shaded or doubled curves")
        elif not points:
            self.say("lines and shapes with no place", how="damaged")
        elif len(points) < 4 or len(points) % 3 != 1:
            self.say("curves whose points do not make whole pieces")
        elif all(p == points[0] for p in points):
            self.say("lines of no length", how="damaged")
        elif not all(self.scale * (max(p[n] for p in points) - min(p[n] for p in points)) <= 100 * FAR for n in (0, 1)):
            # (a curve goes at least a fifth as far as the points it is given by)
            self.say("words, lines and shapes placed too far out for a drawing")
        elif any(heads):
            n = len(points) // 3 // 2 * 3
            middle = _along(points[n:n + 4], 0.5) if len(points) // 3 % 2 else points[n]
            way = [points[0], middle, points[-1]]
            both, half = all(heads), bool(types & {"HalfHeadAtStart", "HalfHeadAtEnd"})
            return {"points": way if heads[1] else way[::-1], "through": middle, "both": both, "half": half, "lines": types}
        else:
            return self.stroke_along(points, closed)
        return None

    def stroke_along(self, points, closed):
        """The points of a stroke along a curve, none of the curve further than STROKE_WITHIN from it. A piece followed in n
        even steps is never further from them than 3/4 of its bend by n squared, its bend the larger of its points' two
        second differences. A closed one goes back to its first point by a straight line."""
        steps, room = [], min(STROKE_MOST, self.stroke_room)
        if len(points) // 3 < room:
            for at in range(0, len(points) - 1, 3):
                a, b, c, d = points[at:at + 4]
                bend = max(math.hypot(*((p[n] - q[n]) - (q[n] - r[n]) for n in (0, 1))) for p, q, r in ((a, b, c), (b, c, d)))
                steps.append(max(1, math.ceil(math.sqrt(0.75 * bend * self.scale / STROKE_WITHIN))))
        back = closed and points[-1] != points[0]
        count = 1 + sum(steps) + back
        if not steps or count > room:
            self.say("curves that need more points than Meno's handwriting holds")
            return None
        self.stroke_room -= count
        out = [points[0]]
        for n, many in enumerate(steps):
            piece = points[3 * n:3 * n + 4]
            out += [_along(piece, k / many) for k in range(1, many)] + [piece[3]]
        return {"points": out + [points[0]] * back}

    def way_of_arc(self, arc):
        """Where an arc with a head goes, as of a curve: only where the file gives its two ends, for its own two points are
        its middle and one end, and which way round it goes from there is not told. None where it is left out."""
        heads, lines = ARC_HEADS.get(arc.get("ArrowType")), arc.get("LineType", frozenset())
        ends = _ends(arc) or _ends(self.on.later.get(id(arc), arc))
        if heads is None or ends is None or "Wavy" in lines:
            return None
        way = {"both": heads[0], "half": heads[1], "lines": lines}
        box, size = arc.get("BoundingBox"), arc.get("AngularSize", 0)
        if box and 0 < size < 360 and size != 180:
            # (halfway is where the line that halves the angle meets the arc: on the near side of a small one)
            x, y = box[:2]
            along = [ends[0][n] / 2 + ends[1][n] / 2 - box[n] for n in (0, 1)]
            far = math.dist(ends[1], (x, y)) / (math.hypot(*along) or math.inf) * (1 if size < 180 else -1)
            if 0 < abs(far) < math.inf:
                way["through"] = (x + far * along[0], y + far * along[1])
        return {**way, "points": [ends[0], *([way["through"]] if "through" in way else []), ends[1]]}

    def curve(self, curve):
        """A curve that is put down: a pen's stroke, or, with a head, a curved arrow."""
        way = self.on.ways.get(id(curve))
        if way is None:
            return
        if "both" in way:
            self.curved(curve, way)
            return
        types, places = curve.get("CurveType", frozenset()), [self.at(p) for p in way["points"]]
        if all(math.dist(p, places[0]) < SHORT for p in places):
            self.say("lines of no length", how="damaged")
            return
        i, dashed = len(self.inks) + 1, "Dashed" in types
        # (the first width is as wide as the drawing's bonds; one not given is the second)
        self.inks.append({
            "id": i, "pen": "pen", "strokes": [{"points": [n for x, y in places for n in (x, y, PRESSED)]}],
            "width": int("Bold" in types), **self.own_colour(curve.get("color")),
        })
        kind = "untold" if not set(self.heads_given(curve)) <= {None, "none"} or curve.get("FillType") not in NOTHING else "dashed" if dashed else "plain"
        self.say(
            {"untold": "curves that may have a head or a fill", "dashed": "dashed curves", "plain": "curves"}[kind],
            how="nearly", as_={True: "handwriting with no dashes", False: "handwriting"}[dashed], inks=i,
        )

    def curved(self, thing, way):
        """A curved arrow, as a line and its heads alone: what its ends lie on, and so what it is, Meno finds."""
        spot = {name: dict(zip("xy", self.at(p))) for name, p in (("from", way["points"][0]), ("to", way["points"][-1]), ("through", way.get("through"))) if p}
        self.curved_arrows.append({
            "id": len(self.curved_arrows) + 1, **spot, **({"heads": [True, True]} if way["both"] else {}), **({"half": True} if way["half"] else {}),
            **({"dash": True} if "Dashed" in way["lines"] else {}), **self.own_colour(thing.get("color")),
        })
        if "Bold" in way["lines"]:
            self.say("bold curved arrows", how="nearly", as_="curved arrows of the usual width")

    # pictures

    def choose_pictures(self):
        """The embedded objects that are a picture Meno takes; of the others, why each is left out. (Before the pages are
        measured: what is left out takes no room.)"""
        room, count = (self.takes or {}).get("all"), 0
        for on in self.pages:
            for thing in on.embedded:
                self.say_properties(thing)
                held = [thing.get(form) for form in tables.PICTURES if form in thing.props]
                _, data = self.bytes_of(thing)
                if not data and None in held:
                    self.say("pictures that do not read", how="damaged")
                elif not data and any(thing.get(form) for form in tables.OTHER_FORMS):
                    self.say("pictures that are not PNG or JPEG")
                elif not data:
                    self.say("embedded objects with no picture in them")
                elif not thing.get("BoundingBox"):
                    self.say("pictures with no place", how="damaged")
                elif len(data) > min(self.takes["one"], room):
                    self.say("pictures too large for Meno")
                elif count == MOST["pictures"]:
                    self.say("pictures past the 200th")
                else:
                    room, count = room - len(data), count + 1
                    on.pictures.append(thing)
                if data and None in held:
                    # (its other form is there: the picture is not lost, a value is)
                    self.file.damaged += 1

    def bytes_of(self, thing):
        """What an embedded object's picture is, and its bytes, in the first form of those handed over that it has;
        none, where it has none."""
        return next(((media, data) for form, media in tables.PICTURES.items() if (data := thing.get(form))), (None, None))

    def picture(self, thing):
        box = thing.get("BoundingBox")
        wide, high = (round(self.scale * abs(box[n + 2] - box[n]), 6) for n in (0, 1))
        if min(wide, high) < 0.01:
            self.say("pictures of no size")
            return
        x, y = self.at((box[0] / 2 + box[2] / 2, box[1] / 2 + box[3] / 2))
        media, data = self.bytes_of(thing)
        # (which way a positive angle turns is not told)
        if thing.get("RotationAngle"):
            self.say("turned pictures", how="nearly", as_="upright pictures")
        self.pictures.append({"id": len(self.pictures) + 1, "x": x, "y": y, "w": wide, "h": high, "media": media, "bytes": len(data)})
        self.handed.append(data)

    def shape(self, made):
        # (a line's colour is its stroke)
        if "color" in made:
            made["stroke"] = made.pop("color")
        self.shapes.append({"id": len(self.shapes) + 1, **made})
