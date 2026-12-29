"""What the format holds, as its published specification lists it (docs/cdx.md): its objects, its properties and their
named values, by their CDXML names and their numbers.

What becomes of each is said here too:

- `read`: to_record.py reads it.
- `quiet`: it holds nothing a drawing shows - who made it, windows, printing, computed values - or the drawing's style,
  which is the workspace's own in Meno; or what it says is said of the thing it belongs to. Nothing is said of it.
- any other words: Meno has no place for it, or this plugin does not read it yet. It is said, in those words.
"""

from dataclasses import dataclass

SYMBOLS = (
    "H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni Cu Zn Ga Ge As Se Br Kr Rb Sr Y Zr Nb Mo "
    "Tc Ru Rh Pd Ag Cd In Sn Sb Te I Xe Cs Ba La Ce Pr Nd Pm Sm Eu Gd Tb Dy Ho Er Tm Yb Lu Hf Ta W Re Os Ir Pt Au Hg Tl "
    "Pb Bi Po At Rn Fr Ra Ac Th Pa U Np Pu Am Cm Bk Cf Es Fm Md No Lr Rf Db Sg Bh Hs Mt Ds Rg Cn Nh Fl Mc Lv Ts Og"
).split()


def symbol(number):
    """The symbol of the element of this atomic number; ValueError where there is none."""
    if not 1 <= number <= len(SYMBOLS):
        raise ValueError(f"no element {number}")
    return SYMBOLS[number - 1]


@dataclass(frozen=True)
class Row:
    """An object or a property: its tags in the form in bytes (more than one where the specification prints several),
    its type (a property's, decode.py) and what becomes of it."""

    tags: tuple
    type: str
    then: str

    @property
    def said(self):
        """The words it is said in, where it is not carried; none, where it is read or nothing is said of it."""
        return None if self.then in ("read", "quiet") else self.then


def _rows(text, typed):
    out = {}
    for line in text.strip().splitlines():
        parts = line.split(None, 3 if typed else 2)
        tag, name, kind, then = parts if typed else (parts[0], parts[1], "", parts[2])
        was = out.get(name)
        tags = () if tag == "-" else (int(tag, 16),)
        out[name] = Row((was.tags if was else ()) + tags, kind, then)
    return out


# the objects whose unlisted properties are settings of the file, of which nothing is said
SETTINGS_OF = ("CDXML", "page", "colortable", "color", "fonttable", "font")
# the objects whose own objects are read as if they stood on the page
OPENED = ("page", "group", "fragment", "scheme", "step", "graphic", "altgroup")
# the properties that put a thing on the page: an unlisted object with none of them, on it or on what it holds, shows nothing
PLACES = frozenset((
    "p", "xyz", "BoundingBox", "BoundsInParent", "Head3D", "Tail3D", "TopLeft", "TopRight", "BottomRight", "BottomLeft", "Center3D",
    "CurvePoints", "CurvePoints3D", "TextFrame", "GroupFrame", "PositioningAngle", "PositioningOffset",
))

OBJECTS = _rows(
    """
8000 CDXML read
8001 page read
8002 group read
8003 fragment read
8004 n read
8005 b read
8006 t read
8007 graphic read
8008 curve read
8009 embeddedobject pictures and other embedded objects
800A altgroup read
800B templategrid quiet
800C regnum registry numbers
800D scheme read
800E step read
8010 spectrum spectra
8011 objecttag tags on things
8013 sequence sequences
8014 crossreference cross-references
8015 splitter quiet
8016 table tables
8017 bracketedgroup read
8018 bracketattachment quiet
8019 crossingbond quiet
8020 border borders
8021 geometry geometric features
8022 constraint constraints
8023 tlcplate TLC plates
8024 tlclane quiet
8025 tlcspot quiet
8026 chemicalproperty computed properties
8027 arrow read
0100 fonttable read
0300 colortable read
000E represent quiet
- font read
- color read
- s read
""",
    typed=False,
)

PROPERTIES = _rows(
    """
- id id read
0001 CreationUserName string quiet
0002 CreationDate string quiet
0003 CreationProgram string quiet
0004 ModificationUserName string quiet
0005 ModificationDate string quiet
0006 ModificationProgram string quiet
0008 Name string quiet
0009 Comment string comments
000A Z integer read
000B RegistryNumber string quiet
000C RegistryAuthority string quiet
000E RepresentsProperty held read
000F IgnoreWarnings string quiet
0010 Warning string quiet
0011 Visible yes-no read
0012 SupersededBy id read
0100 fonttable string quiet
0200 p point read
0201 xyz string quiet
0202 extent string quiet
0203 extent3D string quiet
0204 BoundingBox rectangle read
0205 RotationAngle number read
0206 BoundsInParent string quiet
0207 Head3D point3 read
0208 Tail3D point3 read
0209 TopLeft string quiet
020A TopRight string quiet
020B BottomRight string quiet
020C BottomLeft string quiet
020D Center3D string quiet
020E Center3D string quiet
020F Center3D string quiet
0300 colortable string quiet
0301 color integer read
0302 bgcolor integer read
0400 NodeType one:NodeType read
0401 LabelDisplay string quiet
0402 Element integer read
0403 ElementList elements read
0404 Formula string quiet
0420 Isotope integer read
0421 Charge integer read
0422 Radical one:Radical read
0423 FreeSites string limits on free sites
0424 ImplicitHydrogens yes-no limits on hydrogens
0425 RingBondCount string limits on ring bonds
0426 UnsaturatedBonds string limits on unsaturation
0427 RxnChange string marks of a reaction's change
0428 RxnStereo string marks of a reaction's stereochemistry
0429 AbnormalValence string quiet
042B NumHydrogens integer read
042E HDot yes-no wedged hydrogens shown as a dot
042F HDash yes-no hashed hydrogens shown as a dash
0430 Geometry string quiet
0431 BondOrdering ids read
0432 Attachments ids read
0433 GenericNickname string read
0434 AltGroupID string quiet
0435 SubstituentsUpTo string limits on substituents
0436 SubstituentsExactly string limits on substituents
0437 AS string quiet
0438 Translation string limits on translation
0439 AtomNumber string atom numbers
043A ShowAtomQuery string quiet
043B ShowAtomStereo string quiet
043C ShowAtomNumber string quiet
043D LinkCountLow string quiet
043E LinkCountHigh string quiet
043F IsotopicAbundance string isotopic abundances
0440 ExternalConnectionType string quiet
0441 GenericList string lists of generic groups
0442 ShowTerminalCarbonLabels string quiet
0443 ShowNonTerminalCarbonLabels string quiet
0444 HideImplicitHydrogens string quiet
0445 ShowAtomEnhancedStereo string quiet
0446 EnhancedStereoType one:EnhancedStereoType read
0447 EnhancedStereoGroupNum integer read
0500 Racemic yes-no marks of a racemate
0501 Absolute yes-no marks of absolute configuration
0502 Relative yes-no marks of relative configuration
0503 Formula string quiet
0504 Weight string quiet
0505 ConnectionOrder ids read
0600 Order orders read
0601 Display one:Display read
0602 Display2 one:Display read
0603 DoublePosition one:DoublePosition read
0604 B id read
0605 E id read
0606 Topology string limits on a bond's ring
0607 RxnParticipation string marks of a reaction's bonds
0608 BeginAttach string quiet
0609 EndAttach string quiet
060A BS string quiet
060B BondCircularOrdering string quiet
060C ShowBondQuery string quiet
060D ShowBondStereo string quiet
060E CrossingBonds ids quiet
060F ShowBondRxn string quiet
0701 Justification one:Justification read
0702 LineHeight string quiet
0703 WordWrapWidth number read
0704 LineStarts string quiet
0705 LabelAlignment one:LabelAlignment read
0706 LabelLineHeight string quiet
0707 CaptionLineHeight string quiet
0708 InterpretChemically string quiet
0800 MacPrintInfo string quiet
0801 WinPrintInfo string quiet
0802 PrintMargins string quiet
0803 ChainAngle string quiet
0804 BondSpacing string quiet
0805 BondLength number read
0806 BoldWidth string quiet
0807 LineWidth string quiet
0808 MarginWidth string quiet
0809 HashSpacing string quiet
080C CaptionJustification one:Justification read
080D FractionalWidths string quiet
080E Magnification string quiet
080F WidthPages string quiet
0810 HeightPages string quiet
0811 DrawingSpace string quiet
0812 Width string quiet
0813 Height string quiet
0814 PageOverlap string quiet
0815 Header string page headers
0816 HeaderPosition string quiet
0817 Footer string page footers
0818 FooterPosition string quiet
0819 PrintTrimMarks string quiet
081A LabelFont integer read
081B CaptionFont integer read
081C LabelSize number read
081D CaptionSize number read
081E LabelFace integer read
081F CaptionFace integer read
0820 LabelColor integer quiet
0821 CaptionColor integer quiet
0822 BondSpacingAbs string quiet
0823 LabelJustification string quiet
0824 FixInPlaceExtent string quiet
0825 Side string quiet
0826 FixInPlaceGap string quiet
0827 CartridgeData string quiet
0900 WindowIsZoomed string quiet
0901 WindowPosition string quiet
0902 WindowSize string quiet
0A00 GraphicType one:GraphicType read
0A01 LineType some:LineType read
0A02 ArrowType some:ArrowType read
0A03 RectangleType some:RectangleType read
0A04 OvalType some:OvalType read
0A05 OrbitalType string quiet
0A06 BracketType one:BracketType read
0A07 SymbolType one:SymbolType read
0A08 CurveType some:CurveType read
0A20 HeadSize string quiet
0A21 AngularSize number read
0A22 LipSize string quiet
0A23 CurvePoints points read
0A24 BracketUsage one:BracketUsage read
0A25 PolymerRepeatPattern one:PolymerRepeatPattern read
0A26 PolymerFlipType one:PolymerFlipType read
0A27 BracketedObjectIDs ids read
0A28 RepeatCount number read
0A29 ComponentOrder integer read
0A2A SRULabel string read
0A2B GraphicID id read
0A2C BondID string quiet
0A2D InnerAtomID string quiet
0A2E CurvePoints3D string quiet
0A2F ArrowHeadType string quiet
0A30 HeadCenterSize string quiet
0A31 HeadWidth string quiet
0A32 ShadowSize string quiet
0A33 ArrowShaftSpacing string read
0A34 ArrowEquilibriumRatio string quiet
0A35 ArrowHeadHead string read
0A36 ArrowHeadTail string read
0A37 FillType string read
0A38 CurveSpacing string quiet
0A38 Closed yes-no read
0A3A Dipole yes-no read
0A3B NoGo string read
0A3C CornerRadius string quiet
0A3D FrameType string quiet
0A60 Edition string quiet
0A61 EditionAlias string quiet
0A62 MacPICT held read
0A63 WindowsMetafile held read
0A64 OLEObject held read
0A65 EnhancedMetafile held read
0A6E GIF held read
0A6F TIFF held read
0A70 PNG picture read
0A71 JPEG picture read
0A72 BMP held read
0A80 XSpacing string quiet
0A81 XLow string quiet
0A82 XType string quiet
0A83 YType string quiet
0A84 XAxisLabel string quiet
0A85 YAxisLabel string quiet
0A87 Class string quiet
0A88 YLow string quiet
0A89 YScale string quiet
0AA0 OriginFraction string quiet
0AA1 SolventFrontFraction string quiet
0AA2 ShowOrigin string quiet
0AA3 ShowSolventFront string quiet
0AA4 ShowBorders string quiet
0AA5 ShowSideTicks string quiet
0AB0 Rf string quiet
0AB1 Tail string quiet
0AB2 ShowRf string quiet
0B00 TextFrame rectangle read
0B01 GroupFrame string quiet
0B02 Valence string quiet
0B80 GeometricFeature string quiet
0B81 RelationValue string quiet
0B82 BasisObjects string quiet
0B83 ConstraintType string quiet
0B84 ConstraintMin string quiet
0B85 ConstraintMax string quiet
0B86 IgnoreUnconnectedAtoms string quiet
0B87 DihedralIsChiral string quiet
0B88 PointIsDirected string quiet
0BB0 ChemicalPropertyType string quiet
0BB1 ChemicalPropertyDisplayID string quiet
0BB2 ChemicalPropertyIsActive string quiet
0C00 ReactionStepAtomMap pairs read
0C01 ReactionStepReactants ids read
0C02 ReactionStepProducts ids read
0C03 ReactionStepPlusses ids read
0C04 ReactionStepArrows ids read
0C05 ReactionStepObjectsAboveArrow string quiet
0C06 ReactionStepObjectsBelowArrow string quiet
0C07 ReactionStepAtomMapManual pairs read
0C08 ReactionStepAtomMapAuto pairs read
0D00 TagType string quiet
0D03 Tracking string quiet
0D04 Persistent string quiet
0D05 Value string quiet
0D06 PositioningType string quiet
0D07 PositioningAngle string quiet
0D08 PositioningOffset string quiet
0E00 SequenceIdentifier string quiet
0F00 CrossReferenceContainer string quiet
0F01 CrossReferenceDocument string quiet
0F02 CrossReferenceIdentifier string quiet
0F03 CrossReferenceSequence string quiet
1000 PaneHeight string quiet
1001 NumRows string quiet
1002 NumColumns string quiet
1100 Integral string quiet
1FF0 SplitterPositions string quiet
1FF1 PageDefinition string quiet
""",
    typed=True,
)

# the attributes of the elements that only the XML form has: a colour, a typeface, a run of words
ENTRIES = {
    "color": {"r": "number", "g": "number", "b": "number"},
    "font": {"id": "integer", "charset": "string", "name": "string"},
    "s": {"font": "integer", "size": "number", "face": "integer", "color": "integer"},
}

_SMALL = {}
for _name in PROPERTIES:
    _SMALL.setdefault(_name.lower(), []).append(_name)


def attribute(name, kind):
    """The name in these tables of an attribute of an object of this kind, whatever the case of its letters is in the
    file; none where it is not listed, or where two names of the table differ by that alone and it is neither."""
    own = ENTRIES.get(kind, {})
    if name in own or name.lower() not in own and name in PROPERTIES:
        return name
    met = [name.lower()] if name.lower() in own else _SMALL.get(name.lower(), ())
    return met[0] if len(met) == 1 else None


def _named(text, first=0):
    return {name: n for n, name in enumerate(text.split(), first)}


_BRACKETS = "RoundPair SquarePair CurlyPair Square Curly Round"

ONE_OF = {
    "NodeType": _named(
        "Unspecified Element ElementList ElementListNickname Nickname Fragment Formula GenericNickname "
        "AnonymousAlternativeGroup NamedAlternativeGroup MultiAttachment VariableAttachment ExternalConnectionPoint LinkNode"
    ),
    "Radical": _named("None Singlet Doublet Triplet"),
    "Display": _named(
        "Solid Dash Hash WedgedHashBegin WedgedHashEnd Bold WedgeBegin WedgeEnd Wavy HollowWedgeBegin HollowWedgeEnd "
        "WavyWedgeBegin WavyWedgeEnd Dot DashDot"
    ),
    "DoublePosition": _named("Center Right Left"),
    "Justification": _named("Right Left Center Full Above Below Auto Best", -1),
    "LabelAlignment": _named("Auto Left Center Right Above Below Best"),
    "GraphicType": _named("Undefined Line Arc Rectangle Oval Orbital Bracket Symbol"),
    "SymbolType": _named("LonePair Electron RadicalCation RadicalAnion CirclePlus CircleMinus Dagger DoubleDagger Plus Minus Racemic Absolute Relative"),
    "BracketType": _named(_BRACKETS),
    "BracketUsage": _named(
        "Unspecified Unused1 Unused2 SRU Monomer Mer Copolymer CopolymerAlternating CopolymerRandom CopolymerBlock Crosslink "
        "Graft Modification Component MixtureUnordered MixtureOrdered MultipleGroup Generic Anypolymer"
    ),
    "PolymerRepeatPattern": _named("HeadToTail HeadToHead EitherUnknown"),
    "PolymerFlipType": _named("Unspecified NoFlip Flip"),
    "EnhancedStereoType": _named("Unspecified None Absolute Or And"),
}
# the name each number stands for (a second line put on its side by hand has 256 more, and one that was not says nothing; a
# lone pair drawn as a bar is 13)
NAMED = {what: {n: name for name, n in names.items()} for what, names in ONE_OF.items()}
NAMED["DoublePosition"] = {**dict.fromkeys(NAMED["DoublePosition"]), **{n + 256: name for n, name in NAMED["DoublePosition"].items()}}
NAMED["SymbolType"][13] = "LonePair"
SOME_OF = {
    "LineType": {"Solid": 0, "Dashed": 1, "Bold": 2, "Wavy": 4},
    "ArrowType": {
        "NoHead": 0, "HalfHead": 1, "FullHead": 2, "Resonance": 4, "Equilibrium": 8, "Hollow": 16, "RetroSynthetic": 32,
        "NoGo": 64, "Dipole": 128,
    },
    "RectangleType": {"Plain": 0, "RoundEdge": 1, "Shadow": 2, "Shaded": 4, "Filled": 8, "Dashed": 16, "Bold": 32},
    "OvalType": {"Plain": 0, "Circle": 1, "Shaded": 2, "Filled": 4, "Dashed": 8, "Bold": 16, "Shadowed": 32},
    # (in XML these are given by their numbers)
    "CurveType": {
        "Plain": 0, "Closed": 1, "Dashed": 2, "Bold": 4, "HeadAtEnd": 8, "HeadAtStart": 16, "HalfHeadAtEnd": 32, "HalfHeadAtStart": 64,
        "Filled": 128, "Shaded": 256, "Doubled": 512,
    },
}
# (in the order of their bits, the lowest first)
BOND_ORDER_BITS = "1 2 3 4 5 6 0.5 1.5 2.5 3.5 4.5 5.5 dative ionic hydrogen threecenter".split()
BOND_ORDERS = frozenset(BOND_ORDER_BITS)

# The form in bytes. An object is told by its tag; so is a property, and a tag printed for two properties is neither.
OBJECT_TAGS = {tag: name for name, row in OBJECTS.items() for tag in row.tags if tag & 0x8000}
PROPERTY_TAGS = {}
for _name, _row in PROPERTIES.items():
    for _tag in _row.tags:
        PROPERTY_TAGS.setdefault(_tag, []).append(_name)
PROPERTY_TAGS = {tag: names[0] for tag, names in PROPERTY_TAGS.items() if len(names) == 1}
# the properties that only this form has: a text's words, the two styles in one value each, a spectrum's points
WORDS_TAG, LABEL_STYLE_TAG, CAPTION_STYLE_TAG, POINTS_TAG = 0x0700, 0x080A, 0x080B, 0x0A86
FONTS_TAG, COLOURS_TAG = 0x0100, 0x0300
# the objects that no part of this reader reads (an embedded object's pictures are read)
NOT_READ = frozenset(name for name, row in OBJECTS.items() if row.then != "read") - {"embeddedobject"}


def is_listed(tag):
    """Whether an object or a property of this tag is in the published lists."""
    return tag in OBJECT_TAGS or tag in (WORDS_TAG, LABEL_STYLE_TAG, CAPTION_STYLE_TAG, POINTS_TAG) or any(tag in row.tags for row in PROPERTIES.values())


# what an embedded object's bytes may be: a picture that is handed over as it is, the first of these that the file holds;
# or a form that is not
PICTURES = {"PNG": "image/png", "JPEG": "image/jpeg"}
OTHER_FORMS = ("MacPICT", "WindowsMetafile", "OLEObject", "EnhancedMetafile", "GIF", "TIFF", "BMP")
# the types (decode.py) of those that are held otherwise than as an attribute of the type in the table above
IN_BYTES = {
    **dict.fromkeys(("Comment", "Header", "Footer", "AtomNumber", "SRULabel", "GenericNickname"), "words"),
    **dict.fromkeys(("LabelSize", "CaptionSize"), "twentieths"),
    **dict.fromkeys(("color", "LabelFont", "CaptionFont", "LabelFace", "CaptionFace", "NumHydrogens"), "unsigned"),
    **dict.fromkeys(("FreeSites", "SubstituentsUpTo", "SubstituentsExactly"), "unsigned-text"),
    **dict.fromkeys(("RingBondCount", "UnsaturatedBonds", "RxnStereo", "Translation", "IsotopicAbundance", "Topology", "RxnParticipation", "NoGo"), "integer-text"),
    **dict.fromkeys(("ArrowHeadHead", "ArrowHeadTail", "ArrowShaftSpacing", "FillType"), "integer-text"),
    **dict.fromkeys(("ImplicitHydrogens", "HDot", "HDash", "RxnChange"), "present"),
    "WordWrapWidth": "integer",
    "RepeatCount": "double",
    # (in tenths of a degree here and in degrees in XML)
    "AngularSize": "tenths",
    "BondLength": "coordinate",
    "RotationAngle": "coordinate",
    "Attachments": "counted-ids",
    "GenericList": "names",
    "EnhancedStereoGroupNum": "unsigned",
}
# the character set whose letters are told (the number of ISO 8859-1 in a table of typefaces)
LATIN = 0x04E4

# the bits of a run's face
BOLD, ITALIC, UNDERLINE, OUTLINE, SHADOW, LOW, HIGH = 1, 2, 4, 8, 16, 32, 64

# What is not carried is said for its count: every phrase the plugin says for several things (`what`, and `as` where its
# words change), and the words for one. The phrases are said in the plural everywhere else; to_record.py chooses at the
# end, when the counts of the file are added up.
ONE = {
    # objects and properties of the tables above
    "atom numbers": "atom number",
    "borders": "border",
    "comments": "comment",
    "computed properties": "computed property",
    "constraints": "constraint",
    "cross-references": "cross-reference",
    "enhanced stereo groups": "enhanced stereo group",
    "geometric features": "geometric feature",
    "hashed bonds behind labels": "hashed bond behind a label",
    "hashed hydrogens shown as a dash": "hashed hydrogen shown as a dash",
    "isotopic abundances": "isotopic abundance",
    "limits on a bond's ring": "limit on a bond's ring",
    "limits on free sites": "limit on free sites",
    "limits on hydrogens": "limit on hydrogens",
    "limits on ring bonds": "limit on ring bonds",
    "limits on substituents": "limit on substituents",
    "limits on translation": "limit on translation",
    "limits on unsaturation": "limit on unsaturation",
    "lists of generic groups": "list of generic groups",
    "marks of a racemate": "mark of a racemate",
    "marks of a reaction's bonds": "mark of a reaction's bonds",
    "marks of a reaction's change": "mark of a reaction's change",
    "marks of a reaction's stereochemistry": "mark of a reaction's stereochemistry",
    "marks of absolute configuration": "mark of absolute configuration",
    "marks of relative configuration": "mark of relative configuration",
    "page footers": "page footer",
    "page headers": "page header",
    "pictures and other embedded objects": "picture or other embedded object",
    "registry numbers": "registry number",
    "sequences": "sequence",
    "spectra": "spectrum",
    "tables": "table",
    "tags on things": "tag on a thing",
    "TLC plates": "TLC plate",
    "wedged hydrogens shown as a dot": "wedged hydrogen shown as a dot",
    # atoms
    "alternative groups": "alternative group",
    "alternative groups of which no structure is drawn": "alternative group of which no structure is drawn",
    "alternatives behind labels": "alternative behind a label",
    # (one group has several)
    "separate structures": "separate structures",
    "atoms of no element": "atom of no element",
    "charges on points with no element": "charge on a point with no element",
    "charges out of range": "charge out of range",
    "charges spread over several atoms": "charge spread over several atoms",
    "charges the labels do not show": "charge the label does not show",
    "hydrogen counts set on atoms": "hydrogen count set on an atom",
    "isotopes on points with no element": "isotope on a point with no element",
    "isotopes out of range": "isotope out of range",
    "isotopes the labels do not show": "isotope the label does not show",
    "labels in several colours or weights": "label in several colours or weights",
    "labels in letters of a set that is not known": "label in letters of a set that is not known",
    "letters of labels past the 200th": "letter of a label past the 200th",
    "pairs of mapped atoms": "pair of mapped atoms",
    "points with no label": "point with no label",
    "radicals on points with no element": "radical on a point with no element",
    "radicals spread over several atoms": "radical spread over several atoms",
    "radicals the labels do not show": "radical the label does not show",
    "raised numbers of R with lowered figures behind them": "raised number of an R with a lowered figure behind it",
    "repeat counts of link atoms": "repeat count of a link atom",
    "structures placed too far out for a drawing": "structure placed too far out for a drawing",
    "structures with atoms too far apart for a drawing": "structure with atoms too far apart for a drawing",
    "structures behind abbreviations": "structure behind an abbreviation",
    "structures with atoms that have no place": "structure with an atom that has no place",
    # bonds
    "aromatic bonds drawn as wedges or wavy bonds": "aromatic bond drawn as a wedge or wavy bond",
    "bonds of several orders": "bond of several orders",
    **{f"bonds of order {n}": f"bond of order {n}" for n in ("0.5", "2.5", "3.5", "4.5", "5", "5.5", "6")},
    "bonds that do not join two atoms of their own": "bond that does not join two atoms of its own",
    "bonds to several atoms": "bond to several atoms",
    "dash-dotted bonds": "dash-dotted bond",
    "dotted bonds": "dotted bond",
    "double or triple bonds drawn with wedges or broken lines": "double or triple bond drawn with a wedge or broken line",
    "hollow wedges": "hollow wedge",
    "ionic bonds": "ionic bond",
    "second lines of bonds drawn otherwise": "second line of a bond drawn otherwise",
    "three-centre bonds": "three-centre bond",
    "wavy wedges": "wavy wedge",
    # (said once, of the whole drawing: there is no count of it to speak of)
    "which of two crossing bonds is in front": "check of which crossing bonds are in front, cut short",
    # words
    "typefaces of names that do not read": "typeface of a name that does not read",
    "turned words": "turned piece of text",
    "underlined, outlined or shadowed words": "underlined, outlined or shadowed piece of text",
    "words in letters of a set that is not known": "piece of text in letters of a set that is not known",
    "words in several sizes": "piece of text in several sizes",
    "words in lines whose alignment is not told": "piece of text in lines whose alignment is not told",
    "words longer than 200000 letters": "piece of text longer than 200000 letters",
    "words whose exact place the file does not give": "piece of text whose exact place the file does not give",
    "words with no place": "piece of text with no place",
    # lines, arrows, shapes
    "arcs": "arc",
    "arrows that may be crossed out": "arrow that may be crossed out",
    "arrows whose ends the file does not give": "arrow whose ends the file does not give",
    "arrows whose kind is not told": "arrow whose kind is not told",
    "atoms in brackets that are not in the drawing": "atom in brackets that is not in the drawing",
    "bold curved arrows": "bold curved arrow",
    "bold lines": "bold line",
    "circles of no size": "circle of no size",
    "coloured brackets": "coloured pair of brackets",
    "crossed-out arrows of another kind": "crossed-out arrow of another kind",
    "curly brackets": "pair of curly brackets",
    "curved arrows": "curved arrow",
    "curved arrows that are closed, filled, shaded or doubled": "curved arrow that is closed, filled, shaded or doubled",
    "curved arrows with a whole head and a half one": "curved arrow with a whole head and a half one",
    "curved arrows with two heads at one end": "curved arrow with two heads at one end",
    "curves": "curve",
    "curves that may have a head or a fill": "curve that may have a head or a fill",
    "curves that need more points than Meno's handwriting holds": "curve that needs more points than Meno's handwriting holds",
    "curves whose points do not make whole pieces": "curve whose points do not make whole pieces",
    "daggers, plus and minus signs": "dagger, plus or minus sign",
    "dashed curves": "dashed curve",
    "filled, shaded or doubled curves": "filled, shaded or doubled curve",
    "graphics of no kind given": "graphic of no kind given",
    "groups in brackets past what a drawing holds": "group in brackets past what a drawing holds",
    "groups in brackets round a part of a label": "group in brackets round a part of a label",
    "groups in brackets that name no atom": "group in brackets that names no atom",
    "groups in brackets there a number of times": "group in brackets there a number of times",
    "groups in brackets whose count is too long": "group in brackets whose count is too long",
    "groups in brackets whose count the file does not give": "group in brackets whose count the file does not give",
    "groups whose brackets are not drawn": "group whose brackets are not drawn",
    "groups whose brackets say different things of them": "group whose brackets say different things of it",
    "half-headed arrows": "half-headed arrow",
    "hidden brackets": "hidden pair of brackets",
    "hollow arrows": "hollow arrow",
    "how groups in brackets lie in one another": "how a group in brackets lies in others",
    "how the units of ladder polymers are turned": "how the units of a ladder polymer are turned",
    "lines and shapes with no place": "line or shape with no place",
    "lines and shapes behind labels": "line or shape behind a label",
    "mixtures and their parts in brackets": "mixture or part of one in brackets",
    "lines of no length": "line of no length",
    "orbitals": "orbital",
    "ovals whose shorter axis the file does not give": "oval whose shorter axis the file does not give",
    "places of components in a mixture": "place of a component in a mixture",
    "plus signs whose exact place the file does not give": "plus sign whose exact place the file does not give",
    "polymer units in brackets": "polymer unit in brackets",
    "rounded corners": "shape with rounded corners",
    "shades and shadows of shapes": "shade or shadow of a shape",
    "shapes and brackets given by two points on one line": "shape or bracket given by two points on one line",
    "single brackets": "single bracket",
    "symbols (charges, electrons and the like)": "symbol (a charge, an electron or the like)",
    "wavy lines": "wavy line",
    "words, lines and shapes placed too far out for a drawing": "piece of text, line or shape placed too far out",
    "words and shapes that brackets hold": "word or shape that brackets hold",
    # pictures
    "embedded objects with no picture in them": "embedded object with no picture in it",
    "pictures of no size": "picture of no size",
    "pictures past the 200th": "picture past the 200th",
    "pictures placed too far out for a drawing": "picture placed too far out for a drawing",
    "pictures that are not PNG or JPEG": "picture that is not PNG or JPEG",
    "pictures that do not read": "picture that does not read",
    "pictures too large for Meno": "picture too large for Meno",
    "pictures with no place": "picture with no place",
    "turned pictures": "turned picture",
    # the whole file
    "background colours": "background colour",
    "colours the file does not list": "colour the file does not list",
    "pages past the last that a drawing has room for": "page past the last that a drawing has room for",
    "settings this reader does not know": "setting this reader does not know",
    "things": "thing",
    "values that do not read": "value that does not read",
    # what a thing is drawn as (`as`)
    "arrows with no cross": "an arrow with no cross",
    "bonds to a point": "a bond to a point",
    "brackets of the usual colour": "a pair of brackets of the usual colour",
    "brackets that are seen": "a pair of brackets that is seen",
    "curved arrows of the usual width": "a curved arrow of the usual width",
    "dashed bonds": "a dashed bond",
    "groups with no count": "a group with no count",
    "handwriting": "handwriting",
    "handwriting with no dashes": "handwriting with no dashes",
    "labels in one": "a label in one",
    "Latin letters": "Latin letters",
    "letters of the usual size": "a letter of the usual size",
    "lines of the usual width": "a line of the usual width",
    "plain arrows": "a plain arrow",
    "lowered figures": "lowered figures",
    "plain bonds": "a plain bond",
    "plain brackets": "a pair of plain brackets",
    "plain crossed-out arrows": "a plain crossed-out arrow",
    "plain lines": "a plain line",
    "plain shapes": "a plain shape",
    "plain words": "plain words",
    "plus signs at about their place": "a plus sign at about its place",
    "question marks": "a question mark",
    "single bonds": "a single bond",
    "square brackets": "a pair of square brackets",
    "straight lines": "a straight line",
    "upright pictures": "an upright picture",
    "upright words": "upright words",
    "wavy bonds": "a wavy bond",
    "wedges": "a wedge",
    "words at about their place": "words at about their place",
    "words in one size": "words in one size",
    "words set to the left": "words set to the left",
}
