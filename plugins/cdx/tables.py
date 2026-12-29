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
8008 curve curves
8009 embeddedobject pictures and other embedded objects
800A altgroup lists of alternative groups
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
8017 bracketedgroup groups in brackets, as a repeat unit
8018 bracketattachment quiet
8019 crossingbond quiet
8020 border borders
8021 geometry geometric features
8022 constraint constraints
8023 tlcplate TLC plates
8024 tlclane quiet
8025 tlcspot quiet
8026 chemicalproperty computed properties
8027 arrow arrows of the newer kind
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
000E RepresentsProperty string quiet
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
0431 BondOrdering string quiet
0432 Attachments ids read
0433 GenericNickname string quiet
0434 AltGroupID string links to alternative groups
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
0446 EnhancedStereoType string enhanced stereo groups
0447 EnhancedStereoGroupNum string quiet
0500 Racemic yes-no marks of a racemate
0501 Absolute yes-no marks of absolute configuration
0502 Relative yes-no marks of relative configuration
0503 Formula string quiet
0504 Weight string quiet
0505 ConnectionOrder string quiet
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
0705 LabelAlignment one:LabelAlignment quiet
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
0A07 SymbolType string read
0A08 CurveType string quiet
0A20 HeadSize string quiet
0A21 AngularSize string quiet
0A22 LipSize string quiet
0A23 CurvePoints string quiet
0A24 BracketUsage string quiet
0A25 PolymerRepeatPattern string quiet
0A26 PolymerFlipType string quiet
0A27 BracketedObjectIDs string quiet
0A28 RepeatCount string quiet
0A29 ComponentOrder string quiet
0A2A SRULabel string quiet
0A2B GraphicID string quiet
0A2C BondID string quiet
0A2D InnerAtomID string quiet
0A2E CurvePoints3D string quiet
0A2F ArrowHeadType string quiet
0A30 HeadCenterSize string quiet
0A31 HeadWidth string quiet
0A32 ShadowSize string quiet
0A33 ArrowShaftSpacing string quiet
0A34 ArrowEquilibriumRatio string quiet
0A35 ArrowHeadHead string quiet
0A36 ArrowHeadTail string quiet
0A37 FillType string quiet
0A38 CurveSpacing string quiet
0A38 Closed string quiet
0A3A Dipole string quiet
0A3B NoGo string quiet
0A3C CornerRadius string quiet
0A3D FrameType string quiet
0A60 Edition string quiet
0A61 EditionAlias string quiet
0A62 MacPICT string quiet
0A63 WindowsMetafile string quiet
0A64 OLEObject string quiet
0A65 EnhancedMetafile string quiet
0A6E GIF string quiet
0A6F TIFF string quiet
0A70 PNG string quiet
0A71 JPEG string quiet
0A72 BMP string quiet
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
0B00 TextFrame string quiet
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
0C00 ReactionStepAtomMap string atom maps
0C01 ReactionStepReactants ids read
0C02 ReactionStepProducts ids read
0C03 ReactionStepPlusses ids read
0C04 ReactionStepArrows ids read
0C05 ReactionStepObjectsAboveArrow string quiet
0C06 ReactionStepObjectsBelowArrow string quiet
0C07 ReactionStepAtomMapManual string atom maps
0C08 ReactionStepAtomMapAuto string atom maps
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
    "BracketType": _named(_BRACKETS),
}
SOME_OF = {
    "LineType": {"Solid": 0, "Dashed": 1, "Bold": 2, "Wavy": 4},
    "ArrowType": {
        "NoHead": 0, "HalfHead": 1, "FullHead": 2, "Resonance": 4, "Equilibrium": 8, "Hollow": 16, "RetroSynthetic": 32,
        "NoGo": 64, "Dipole": 128,
    },
    "RectangleType": {"Plain": 0, "RoundEdge": 1, "Shadow": 2, "Shaded": 4, "Filled": 8, "Dashed": 16, "Bold": 32},
    "OvalType": {"Plain": 0, "Circle": 1, "Shaded": 2, "Filled": 4, "Dashed": 8, "Bold": 16, "Shadowed": 32},
}
BOND_ORDERS = frozenset("1 2 3 4 5 6 0.5 1.5 2.5 3.5 4.5 5.5 dative ionic hydrogen threecenter".split())

# the bits of a run's face
BOLD, ITALIC, UNDERLINE, OUTLINE, SHADOW, LOW, HIGH = 1, 2, 4, 8, 16, 32, 64
