"""The RDKit plugin's worker: RDKit, answering a fixed set of requests - the
roles it fills for Meno (its manifest; docs/PLUGINS.md).

One JSON object per line on stdin, one per line back on stdout:

    {"id": 7, "op": "to_smiles", "molblock": "..."}
    {"id": 7, "ok": true, "result": {"smiles": "CCO"}}
    {"id": 7, "ok": false, "error": "..."}

It runs no code it is sent - only the operations below - and needs no
network. When RDKit has been imported it says so:

    {"event": "ready", "version": "2026.03.6"}

Structures come in as MOL blocks, V2000 or V3000, and go back as V3000 ones
with their atoms in the order they came in. (Clean-up is Meno's own layout
engine's, in the app: src/lib/layout.) Their 3D structures go back as
atoms, bonds and coordinates: the atoms in the order they came in, the
hydrogens made for them after.

It also fills kinds of a workflow's step (docs/WORKFLOWS.md, its
manifest's `steps`), given molecules in 3D as Meno gives a writer one -
each atom's element, isotope, place, charge and radical, the bonds by
index:

- *Conformers*, as a job: `prepare` says what each job is - this folder's
  conformers_job.py, run by its environment's Python on the molecule
  written into the job's folder - and `collect` reads back what it wrote;
- *Duplicates*, at once (`run`): those alike within an RMSD over their
  heavy atoms, at their best over the molecule's symmetries, set aside.
"""

import json
import math
import re
import os
import sys
import time
import multiprocessing
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool

# (the plugin's own folder, where mmff_tight.py and uff_held.py are - on the path as it is when the worker runs as a script,
#  and so in the processes it starts)
HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import mmff_tight as mmff_child  # noqa: E402
import uff_held as uff_child  # noqa: E402

from rdkit import Chem, RDLogger, rdBase
from rdkit.Geometry import Point3D
from rdkit.Chem import (
    Crippen,
    Descriptors,
    rdChemReactions,
    rdCIPLabeler,
    rdDepictor,
    rdDistGeom,
    rdForceFieldHelpers,
    rdMolDescriptors,
)
from rdkit.Chem.EnumerateStereoisomers import (
    EnumerateStereoisomers,
    GetStereoisomerCount,
    StereoEnumerationOptions,
)

# RDKit's own warnings go to stderr, not into the answers.
RDLogger.DisableLog("rdApp.*")
rdDepictor.SetPreferCoordGen(True)

# Meno's rule for which of RDKit's two depictors lays a drawing out: CoordGen,
# except for a ring of LARGEST_RING atoms or more, or MOST_RINGS rings or
# more, where RDKit's own does - by how long CoordGen takes. Measured with
# Compute2DCoords, RDKit 2026.03.6, on an Apple M4, 2026-11-01: CoordGen's
# time grows unevenly past some 25 rings or a ring of some 30 atoms - a chain
# of para-linked benzene rings 0.00 s at 25 rings, 1.1 s at 26, 0.01 s at 31,
# 2.1 s at 32, 9.0 s at 35; a ring of carbons 0.04 s at 30 atoms, 1.3 s at
# 33, 1.2 s at 34, 18.9 s at 37 - where RDKit's own took 0.01 s at most. The
# bounds are those set on 2026-10-11, when a ring of 34 carbons took 2.5 s
# and of 37 over 20 s, a chain of 32 rings 2.2 s and of 35 over 8 s. Meno
# lays both of the worker's drawings out again with its own engine
# (from_smiles, drawing_of); only their stereochemistry and scale come from
# here.
LARGEST_RING = 34
MOST_RINGS = 25


def lay_out_2d(mol):
    """A molecule's 2D coordinates: CoordGen's, but for a ring of
    LARGEST_RING atoms or more, or MOST_RINGS rings or more, RDKit's own
    depictor's."""
    rings = [len(r) for r in Chem.GetSymmSSSR(mol)]
    plain = len(rings) >= MOST_RINGS or max(rings, default=0) >= LARGEST_RING
    rdDepictor.Compute2DCoords(mol, forceRDKit=plain)


def acceptors_as_drawn(mol):
    """A molecule's coordination bonds (RDKit's dative, read from a MOL
    block's type 9 or a plugin entry's `coordination`) taking no hydrogen
    from either end, as Meno counts them (src/lib/io/unplaced.ts): RDKit
    counts a dative bond in its acceptor's valence, and gives a plain B
    acceptor two hydrogens where it is drawn with three. Each acceptor not a
    metal, its hydrogens not fixed, is given those it has with its dative
    bonds set aside - fixed. A metal is given none either way. Changed in
    place; unsanitised in, unsanitised out."""
    datives = [b for b in mol.GetBonds() if b.GetBondType() == Chem.BondType.DATIVE]
    acceptors = {b.GetEndAtomIdx() for b in datives if not is_metal(b.GetEndAtom()) and not b.GetEndAtom().GetNoImplicit()}
    if not acceptors:
        return mol
    aside = Chem.RWMol(mol)
    for b in datives:
        aside.GetBondWithIdx(b.GetIdx()).SetBondType(Chem.BondType.ZERO)
    aside.UpdatePropertyCache(strict=False)
    for i in acceptors:
        atom = mol.GetAtomWithIdx(i)
        atom.SetNumExplicitHs(atom.GetNumExplicitHs() + aside.GetAtomWithIdx(i).GetNumImplicitHs())
        atom.SetNoImplicit(True)
    return mol


#: Acceptors of group 13, neutral with three bonds besides, whose coordination bond RDKit cannot hold as a dative
#: bond - it counts it in their valence - and so holds as the bond's dipolar form inside it (`dipolar_adducts`).
DIPOLAR_ACCEPTORS = {"B", "Al", "Ga", "In", "Tl"}
#: Donors that can carry a +1 charge with one bond more, as that form needs.
DIPOLAR_DONORS = {"N", "P", "As", "O", "S", "Se", "F", "Cl", "Br", "I"}


def bonds_besides(atom):
    """An atom's bonds but its coordination bonds: their orders and its explicit hydrogens summed."""
    return atom.GetNumExplicitHs() + sum(x.GetBondTypeAsDouble() for x in atom.GetBonds() if x.GetBondType() != Chem.BondType.DATIVE)


def has_a_pair(atom):
    """Whether an atom has a lone pair: two of its outer electrons or more left by its charge and its bonds besides."""
    return Chem.GetPeriodicTable().GetNOuterElecs(atom.GetAtomicNum()) - atom.GetFormalCharge() - bonds_besides(atom) >= 2


def adduct_why(mol, b):
    """Why a coordination bond to a full main-group acceptor cannot be held
    in its dipolar form, in words; None where it can. One drawn the wrong
    way round - from a metal, or an atom with no pair, to one that has a
    pair - is said to be that first: Pt->NH3 is no fault of its N's."""
    donor, acceptor = b.GetBeginAtom(), b.GetEndAtom()
    # (a group-13 atom's hydrogens are not all written yet: it is taken as one with none to lend)
    if has_a_pair(acceptor) and (is_metal(donor) or donor.GetSymbol() in DIPOLAR_ACCEPTORS or not has_a_pair(donor)):
        return f"it starts at {donor.GetSymbol()}, which takes the pair, and is to start at {acceptor.GetSymbol()}, which lends it"
    if acceptor.GetSymbol() not in DIPOLAR_ACCEPTORS:
        return f"{acceptor.GetSymbol()} is not one of B, Al, Ga, In and Tl"
    if acceptor.GetFormalCharge():
        return f"{acceptor.GetSymbol()} is drawn charged"
    if donor.GetFormalCharge():
        return f"{donor.GetSymbol()} is drawn charged"
    if donor.GetSymbol() not in DIPOLAR_DONORS:
        return f"{donor.GetSymbol()} cannot carry the charge"
    datives = [x for x in acceptor.GetBonds() if x.GetBondType() == Chem.BondType.DATIVE]
    if len(datives) > 1:
        return f"{acceptor.GetSymbol()} takes {len(datives)} of them"
    besides = bonds_besides(acceptor)
    if besides != 3:
        return f"{acceptor.GetSymbol()} has {besides:g} bonds besides, not three"
    return None


def dipolar_adducts(mol):
    """Each coordination bond to a group-13 acceptor, neutral with three
    bonds besides, from a donor that can carry a charge, held as its
    dipolar form: a single bond, the donor +1 and the acceptor -1. Inside
    RDKit only, which cannot hold it as a dative bond: the charges as drawn
    are kept on each atom (`DRAWN_CHARGE`) and are what is reported back, and
    the donor names its acceptor (`LENDS_TO`). The same charge and electrons
    as drawn. Changed in place; unsanitised in, unsanitised out. Those it
    held so, as (donor, acceptor)."""
    held = []
    for b in list(mol.GetBonds()):
        if b.GetBondType() != Chem.BondType.DATIVE or is_metal(b.GetEndAtom()) or adduct_why(mol, b):
            continue
        donor, acceptor = b.GetBeginAtom(), b.GetEndAtom()
        for atom in (donor, acceptor):
            atom.SetIntProp(DRAWN_CHARGE, atom.GetFormalCharge())
        b.SetBondType(Chem.BondType.SINGLE)
        donor.SetFormalCharge(donor.GetFormalCharge() + 1)
        acceptor.SetFormalCharge(acceptor.GetFormalCharge() - 1)
        donor.SetIntProp(LENDS_TO, acceptor.GetIdx())
        held.append((donor.GetIdx(), acceptor.GetIdx()))
    return held


#: An atom's charge as drawn, kept where RDKit holds it otherwise (`dipolar_adducts`), and its acceptor's index on a donor.
DRAWN_CHARGE = "meno_drawn_charge"
LENDS_TO = "meno_lends_to"


def drawn_charge(atom):
    """An atom's charge as drawn: kept where RDKit holds a dipolar form."""
    return atom.GetIntProp(DRAWN_CHARGE) if atom.HasProp(DRAWN_CHARGE) else atom.GetFormalCharge()


def dipolar_words(mol):
    """The coordination bonds held in their dipolar form, as a row of *How it
    was made* says what was computed - only what differs from the drawing,
    whose charges the structure shows: "N\u2192B computed as a single bond,
    N+ and B\u2212". None where there are none."""
    pairs = sorted({(a.GetSymbol(), mol.GetAtomWithIdx(a.GetIntProp(LENDS_TO)).GetSymbol()) for a in mol.GetAtoms() if a.HasProp(LENDS_TO)})
    if not pairs:
        return None
    if len(pairs) == 1:
        d, x = pairs[0]
        return f"{d}\u2192{x} computed as a single bond, {d}+ and {x}\u2212"
    return ", ".join(f"{d}\u2192{x}" for d, x in pairs) + " computed as single bonds, each donor + and acceptor \u2212"


def as_drawn(mol):
    """A copy of `mol` with each coordination bond held in its dipolar form
    (`dipolar_adducts`) as drawn again: a dative bond from its donor to its
    acceptor, and each atom's charge as drawn - for a drawing written back,
    which shows what the chemist drew, not how RDKit holds it. Where the
    atom a donor names as its acceptor is no longer that acceptor - not
    bonded to it, or not a group-13 acceptor held so (its charge as drawn
    kept, its charge here -1): the molecule renumbered since - why, in
    words: never a drawing written without its arrow, nor with it on
    another bond."""
    out = Chem.RWMol(mol)
    for a in mol.GetAtoms():
        if a.HasProp(LENDS_TO):
            to = a.GetIntProp(LENDS_TO)
            acceptor = mol.GetAtomWithIdx(to) if 0 <= to < mol.GetNumAtoms() else None
            bond = out.GetBondBetweenAtoms(a.GetIdx(), to) if acceptor is not None else None
            if (bond is None or not acceptor.HasProp(DRAWN_CHARGE) or acceptor.GetSymbol() not in DIPOLAR_ACCEPTORS
                    or acceptor.GetFormalCharge() != -1):
                raise ValueError(f"its coordination bond from {a.GetSymbol()} could not be written back as drawn")
            bond.SetBondType(Chem.BondType.DATIVE)
            if bond.GetBeginAtomIdx() != a.GetIdx():
                bond.SetBeginAtomIdx(a.GetIdx())
                bond.SetEndAtomIdx(a.GetIntProp(LENDS_TO))
        if a.HasProp(DRAWN_CHARGE):
            out.GetAtomWithIdx(a.GetIdx()).SetFormalCharge(a.GetIntProp(DRAWN_CHARGE))
    out = out.GetMol()
    out.UpdatePropertyCache(strict=False)
    return out


def held_dipolar(mol):
    """Whether `mol` holds a coordination bond in its dipolar form (`dipolar_adducts`)."""
    return any(a.HasProp(LENDS_TO) for a in mol.GetAtoms())


def sanitized(mol):
    """`mol` sanitised - a coordination bond to a full group-13 acceptor held
    in its dipolar form first (`dipolar_adducts`) - or why not in words: a
    coordination bond RDKit cannot hold otherwise, named, with why; any other
    problem as RDKit gives it."""
    dipolar_adducts(mol)
    problem = Chem.SanitizeMol(mol, catchErrors=True)
    if problem == Chem.SanitizeFlags.SANITIZE_NONE:
        return mol
    for b in mol.GetBonds():
        if b.GetBondType() != Chem.BondType.DATIVE or is_metal(b.GetEndAtom()):
            continue
        donor, acceptor = b.GetBeginAtom().GetSymbol(), b.GetEndAtom().GetSymbol()
        why = adduct_why(mol, b) or f"{acceptor} takes no further bond there"
        raise ValueError(f"RDKit cannot hold the coordination bond from {donor} to {acceptor} as drawn: {why}.")
    raise ValueError(f"cannot make sense of the structure ({problem})")


def read(molblock, sanitize=True, axes=None):
    """A molecule from a MOL block, kept as drawn: no hydrogens removed, and
    none taken by a coordination bond (`acceptors_as_drawn`); one to a full
    group-13 acceptor held in its dipolar form (`dipolar_adducts`), whether
    sanitised or not, so that every op reads an adduct the same way.
    Sanitised, its stereo is read from its wedges, its axes those Meno
    gives and no others (`axes_given`)."""
    mol = Chem.MolFromMolBlock(molblock, sanitize=False, removeHs=False)
    if mol is None:
        raise ValueError("This structure could not be read.")
    acceptors_as_drawn(mol)
    dipolar_adducts(mol)
    if sanitize:
        sanitized(mol)
        drawn = senses_drawn(mol)
        Chem.AssignStereochemistry(mol, cleanIt=True, force=True)
        hold_let_go(mol, drawn)
        axes_given(mol, axes)
    return mol


#: A centre that is stated, and that RDKit's perception leaves out: the sign of the volume its first three neighbours span,
#: in the order of its bonds. Beside RDKit's own tags, which its perception takes off again; a tag itself only on the
#: molecule a search embeds (`with_held`), so that nothing RDKit writes of a structure changes by it.
HELD = "meno_held_centre"

#: The two tags of a tetrahedral centre, by that sign.
SENSES = {Chem.ChiralType.CHI_TETRAHEDRAL_CCW: 1, Chem.ChiralType.CHI_TETRAHEDRAL_CW: -1}

#: The most atoms in a bridge of a cage whose bridgehead N cannot turn over (bicyclo[3.3.3] and smaller): Meno's rule
#: (its lib/chem/lonePairCentres), its lone pair having no room to turn into the cage.
BRIDGE = 3


def in_small_cage(atom):
    """Whether an atom is a bridgehead of a small cage: all three of its
    bonds in two rings that have two bonds or more in common, each of the
    three bridges between of one to BRIDGE atoms. The N of an indolizidine,
    whose rings have one bond in common, is none, and turns over."""
    mine = {b.GetIdx() for b in atom.GetBonds()}
    rings = [set(r) for r in atom.GetOwningMol().GetRingInfo().BondRings() if mine & set(r)]
    for i, r in enumerate(rings):
        for q in rings[:i]:
            if mine <= r | q and all(1 <= len(bridge) - 1 <= BRIDGE for bridge in (r & q, r - q, q - r)):
                return True
    return False


def in_aryl_oxaziridine(atom):
    """Whether an N is an N-aryl oxaziridine's, its aryl a ring of carbon
    alone: one Meno keeps the configuration of (its lib/chem/lonePairCentres;
    the barrier of a 3-methyl-2,3-diphenyloxaziridine measured by Ono,
    Splitter and Calvin, Tetrahedron Lett. 14, 4107-4110, 1973)."""
    mol, info = atom.GetOwningMol(), atom.GetOwningMol().GetRingInfo()
    three = [r for r in info.AtomRings() if len(r) == 3 and atom.GetIdx() in r]
    if not any(mol.GetAtomWithIdx(i).GetSymbol() == "O" for r in three for i in r):
        return False
    aryl = [n.GetIdx() for n in atom.GetNeighbors() if not any(n.GetIdx() in r for r in three)]
    return bool(aryl) and any(aryl[0] in r and all(mol.GetAtomWithIdx(i).GetIsAromatic() and mol.GetAtomWithIdx(i).GetSymbol() == "C" for i in r) for r in info.AtomRings())


def flat_to_rdkit(atom):
    """Whether an atom is an N of three groups that RDKit counts trigonal,
    its lone pair beside a pi system: it reads no configuration of one from
    a wedge, and embeds one either way whatever its tag."""
    return atom.GetSymbol() == "N" and atom.GetDegree() == 3 and not atom.GetTotalNumHs() and not atom.GetIsAromatic() and atom.GetHybridization() == Chem.HybridizationType.SP2


def stays_pyramid(atom):
    """Whether an atom is an N RDKit counts trigonal that cannot turn over: Troger's base's, an N-aryl oxaziridine's."""
    return flat_to_rdkit(atom) and (in_small_cage(atom) or in_aryl_oxaziridine(atom))


def left_out(atom, ranks):
    """Whether an atom is a centre RDKit's perception leaves out where it is
    stated, by two rules (`ranks`: each atom's, those alike by constitution
    the same). A centre of two rings, its four neighbours alike in pairs
    or all alike: spiro[4.4]nonane-1,6-dione's, which has two hands, or
    spiro[3.3]heptane-2,6-dicarboxylic acid's, whose two other centres state
    a hand only with it. (Held in a structure with one hand alone it holds
    nothing back: its two are the same molecule, its rings named the other
    way round.) And an N RDKit counts trigonal that cannot turn over
    (`stays_pyramid`), its three neighbours different. None at a metal or
    bonded to one, whose wedges say its shape."""
    if not (stays_pyramid(atom) or atom.GetDegree() == 4 and all(b.IsInRing() for b in atom.GetBonds())) or by_a_metal(atom):
        return False
    alike = [ranks[a.GetIdx()] for a in atom.GetNeighbors()]
    return len(set(alike)) == 3 if len(alike) == 3 else all(alike.count(r) in (2, 4) for r in alike)


def by_a_metal(atom):
    """Whether an atom is a metal, or a star that stands for one's ligand, or bonded to one."""
    return any(is_metal(a) or not a.GetAtomicNum() for a in (atom, *atom.GetNeighbors()))


def ranks_of(mol):
    """Each atom's rank by the structure's constitution, those alike the same."""
    return list(Chem.CanonicalRankAtoms(mol, breakTies=False, includeChirality=False))


def pyramids(mol, flat):
    """A copy of `mol` with a P in the place of each N of `flat` (by index),
    which RDKit counts trigonal (`flat_to_rdkit`): the same groups about it,
    and a pyramid to RDKit whatever stands beside it, so that its wedges are
    read and its tag held (measured on RDKit 2026.03.6)."""
    stood = Chem.Mol(mol)
    for i in flat:
        stood.GetAtomWithIdx(i).SetAtomicNum(15)
    stood.UpdatePropertyCache(strict=False)
    return stood


def senses_drawn(mol):
    """`mol` given the tags its wedges state, as RDKit reads them before its
    perception takes any off; and the sense of each, by atom - among them an
    N's that cannot turn over and that RDKit counts trigonal, to which it
    gives no tag."""
    Chem.AssignChiralTypesFromBondDirs(mol)
    senses = {a.GetIdx(): SENSES[a.GetChiralTag()] for a in mol.GetAtoms() if a.GetChiralTag() in SENSES}
    flat = [a.GetIdx() for a in mol.GetAtoms() if stays_pyramid(a)]
    if flat:
        stood = pyramids(mol, flat)
        # (the wedges as the block has them: RDKit has let go of one at such an N as it read the block)
        Chem.ReapplyMolBlockWedging(stood)
        Chem.AssignChiralTypesFromBondDirs(stood)
        senses.update({i: SENSES[stood.GetAtomWithIdx(i).GetChiralTag()] for i in flat if stood.GetAtomWithIdx(i).GetChiralTag() in SENSES})
    return senses


def hold_let_go(mol, senses, given=False):
    """`mol` with each centre of `senses` (by atom) that RDKit's perception
    has let go held beside its tags (HELD), where it is one it leaves out
    (`left_out`) - or whichever Meno itself names (`given`). In place."""
    let_go = [i for i in senses if mol.GetAtomWithIdx(i).GetChiralTag() not in SENSES]
    ranks = ranks_of(mol) if let_go and not given else []
    for i in senses:
        atom = mol.GetAtomWithIdx(i)
        atom.ClearProp(HELD)
        if i in let_go and (not by_a_metal(atom) if given else left_out(atom, ranks)):
            atom.SetIntProp(HELD, senses[i])


def with_held(mol):
    """`mol` with each centre held beside RDKit's tags (HELD) given its tag, in place: for the search that embeds it."""
    for atom in mol.GetAtoms():
        if atom.HasProp(HELD):
            atom.SetChiralTag(next(tag for tag, sense in SENSES.items() if sense == atom.GetIntProp(HELD)))
    return mol


def held_centres(mol):
    """The centres held beside RDKit's tags, each its atom and sense: what tells two hands apart whose SMILES RDKit writes the same."""
    return tuple((a.GetIdx(), a.GetIntProp(HELD)) for a in mol.GetAtoms() if a.HasProp(HELD))


#: RDKit's two configurations of a single bond about which its ends are held turned (an atropisomer's).
ATROPISOMERS = (Chem.BondStereo.STEREOATROPCW, Chem.BondStereo.STEREOATROPCCW)


def axes_given(mol, axes):
    """`mol` holding the axes Meno gives (lib/chem/perception/stereo/
    configuration `ConfiguredAxis`, sent as a request's `axes`) and no
    other: which single bonds are axes, and how each turns, is Meno's, read
    from the drawing's wedges. Every axis read from the block is let go -
    a wedge at an N of three bonds that is no stereocentre can be read as
    one of the bond beside it, a carbamate's N-C(=O) - and each axis given
    whose two atoms are bonded (a biaryl's) is made RDKit's, its sense
    Meno's; an allene's, its ends not bonded, is not one RDKit holds: a
    search holds its ends to it (`ends_asked`), and Meno keeps among what is
    made those that have it. Meno's sense is the
    sign of the torsion refs[0]-atoms[0]-atoms[1]-refs[1]; RDKit's
    STEREOATROPCW is the one whose torsion from each end's lowest-numbered
    other neighbour to the other's is positive, whichever end the bond
    begins at (measured on RDKit 2026.03.6, and held by
    tests/test_plugin_rdkit.py): the sense is turned once for each ref that
    is not its end's lowest-numbered."""
    for b in mol.GetBonds():
        if b.GetStereo() in ATROPISOMERS:
            b.SetStereo(Chem.BondStereo.STEREONONE)
    for x in axes or []:
        ends, refs = [int(a) for a in x["atoms"]], [int(r) for r in x["refs"]]
        bond = mol.GetBondBetweenAtoms(*ends)
        if bond is None:
            continue
        sense = int(x["sense"])
        for end, other, ref in ((ends[0], ends[1], refs[0]), (ends[1], ends[0], refs[1])):
            others = [n for n in neighbours_of(mol.GetAtomWithIdx(end)) if n != other]
            if ref not in others:
                raise ValueError(f"atom {ref} is not bonded to atom {end}, an end of the axis {ends[0]}-{ends[1]}")
            if ref != min(others):
                sense = -sense
        bond.SetStereo(Chem.BondStereo.STEREOATROPCW if sense > 0 else Chem.BondStereo.STEREOATROPCCW)
    return mol


def op_rxn_to_smiles(m):
    """A reaction as Meno writes it to an RXN file - its reactants, its reagents (agents) and its products, each
    molecule as its MOL block holds it, wedges and atom map numbers too - as a reaction SMILES: "reactants>agents>
    products", each molecule's canonical SMILES, its stereo kept, an H drawn to carry a wedge not written."""
    rxn = rdChemReactions.ReactionFromRxnBlock(m["rxnblock"], sanitize=False, removeHs=False)
    if rxn is None:
        raise ValueError("This reaction could not be read.")
    out = rdChemReactions.ChemicalReaction()
    for templates, add in ((rxn.GetReactants(), out.AddReactantTemplate), (rxn.GetAgents(), out.AddAgentTemplate), (rxn.GetProducts(), out.AddProductTemplate)):
        for mol in templates:
            mol = Chem.Mol(mol)
            problem = Chem.SanitizeMol(mol, catchErrors=True)
            if problem != Chem.SanitizeFlags.SANITIZE_NONE:
                raise ValueError(f"cannot make sense of a molecule of the reaction ({problem})")
            Chem.AssignChiralTypesFromBondDirs(mol)
            Chem.AssignStereochemistry(mol, cleanIt=True, force=True)
            # (an H drawn to carry a wedge not written, as `to_smiles` writes none: the reaction's atoms are read as
            # queries, which RDKit keeps their hydrogens on unless asked)
            ps = Chem.RemoveHsParameters()
            ps.removeWithQuery = True
            add(Chem.RemoveHs(mol, ps))
    return {"smiles": rdChemReactions.ReactionToSmiles(out)}


def op_to_smiles(m):
    # an H drawn to carry a wedge says its centre's configuration, which
    # the SMILES says without it
    return {"smiles": Chem.MolToSmiles(Chem.RemoveHs(read(m["molblock"])))}


def op_from_smiles(m):
    mol = Chem.MolFromSmiles(m["smiles"])
    if mol is None:
        # (why, in words, is Meno's to say - from the SMILES itself, and what RDKit made of it: `smiles_read`)
        raise ValueError("This SMILES could not be read.")
    return {"molblock": drawing_block(mol), "configuration": configuration_written(mol)}


def op_smiles_read(m):
    """What RDKit makes of a SMILES, as facts: whether it reads (`MolFromSmiles`); whether it parses at all,
    unsanitised; and, where it does, the problems RDKit's own check finds (`DetectChemistryProblems`), each its kind as
    RDKit names it with the atoms it names - for one atom, its symbol, its charge, and its bonds (their orders and its
    explicit hydrogens summed, as written). Saying why in words is Meno's (chem/smilesWhy)."""
    s = str(m.get("smiles") or "")
    reads = Chem.MolFromSmiles(s) is not None
    mol = Chem.MolFromSmiles(s, sanitize=False)
    if mol is None:
        return {"reads": reads, "parsed": False, "problems": []}
    problems = []
    for problem in Chem.DetectChemistryProblems(mol):
        kind = problem.GetType()
        if kind in ("AtomValenceException", "AtomKekulizeException"):
            k = problem.GetAtomIdx()
            atom = mol.GetAtomWithIdx(k)
            bonds = int(round(sum(b.GetBondTypeAsDouble() for b in atom.GetBonds()) + atom.GetNumExplicitHs()))
            problems.append({"kind": kind, "atom": k, "symbol": atom.GetSymbol(), "charge": atom.GetFormalCharge(), "bonds": bonds})
        elif kind == "KekulizeException":
            problems.append({"kind": kind, "atoms": sorted(problem.GetAtomIndices())})
        else:
            problems.append({"kind": kind})
    return {"reads": reads, "parsed": True, "problems": problems}


def drawing_block(mol):
    """A molecule as a drawing, a V3000 MOL block: laid out in 2D (for
    Meno's engine to lay out again), its stereo wedged as the molecule has
    it."""
    lay_out_2d(mol)
    # (an adduct held in its dipolar form written as drawn: its arrow, and its charges as drawn - `as_drawn`)
    written = lambda: Chem.MolToV3KMolBlock(as_drawn(mol) if held_dipolar(mol) else mol)
    block = written()
    # where what is written does not read back as the molecule, RDKit's own
    # depictor lays it out instead: (E)-cyclooctene laid out by CoordGen
    # reads back (Z), its double bond drawn cis, and by RDKit's own (E)
    # (RDKit 2026.03.6, 2026-11-01)
    if not reads_as(block, mol):
        rdDepictor.Compute2DCoords(mol, forceRDKit=True)
        block = written()
    return block


def configuration_written(mol):
    """The configuration of the molecule a drawing block is written from, by
    the block's own atom and bond numbers, in Meno's terms (lib/chem/
    stereoOpen `Configuration`, as `configuration_of_isomer` gives it): each
    centre and double bond RDKit holds one for. Sent beside the block, so
    that Meno lays its own drawing out from what RDKit read rather than
    from what this layout's wedges show: a ring of 36 or more is laid out
    here as a regular polygon, and a centre on it reads as stating nothing.
    It is the inverse of `configured`: given back, it makes the same
    molecule. Axes and cumulenes are not in it (Meno's own reading of a
    SMILES gives those)."""
    return configuration_of_isomer(mol, range(mol.GetNumAtoms()), range(mol.GetNumBonds()))


def reads_as(molblock, mol):
    """Whether a MOL block reads back as the molecule it was written from,
    stereochemistry and all."""
    if held_dipolar(mol):
        # (read as the worker reads a drawing, its adduct held in its dipolar form again: RDKit's own reading refuses it)
        try:
            back = read(molblock)
        except ValueError:
            return False
        return Chem.MolToSmiles(back) == Chem.MolToSmiles(mol)
    back = Chem.MolFromMolBlock(molblock)
    return back is not None and Chem.MolToSmiles(back) == Chem.MolToSmiles(mol)


def too_many(atom):
    """An atom with more bonds than it can have: its valence, and the most
    it could be - by the element's own valences, or, when it carries a
    charge, by those of the element it then has the electrons of."""
    table = Chem.GetPeriodicTable()
    z = atom.GetAtomicNum() - atom.GetFormalCharge()
    allowed = [v for v in table.GetValenceList(z) if v >= 0] if 0 < z <= 118 else []
    entry = {"valence": atom.GetValence(Chem.ValenceType.EXPLICIT)}
    if allowed:
        entry["most"] = max(allowed)
    return entry


def op_analyse(m):
    """What a chemist checks by eye: hydrogens, valence, aromatic rings,
    stereo labels - per atom and bond, in the order they came in. Each
    fragment is made sense of on its own, so that a carbon with five bonds
    in one does not keep another's stereocentres from being labelled.

    Where nothing is wrong anywhere, the whole is made sense of at once.
    Nothing worked out here reaches past a fragment, so it comes out as each
    fragment would on its own - and a drawing of a thousand fragments is not
    taken apart into them: RDKit takes a fragment out by removing every
    other atom, one at a time, which for a thousand records ran on for most
    of an hour."""
    mol = read(m["molblock"], sanitize=False)
    mol.UpdatePropertyCache(strict=False)
    atoms = [{"index": a.GetIdx(), "hydrogens": a.GetTotalNumHs()} for a in mol.GetAtoms()]
    bonds = [{"index": b.GetIdx()} for b in mol.GetBonds()]
    for p in Chem.DetectChemistryProblems(mol):
        if p.GetType() == "AtomValenceException":
            atoms[p.GetAtomIdx()]["valenceError"] = too_many(mol.GetAtomWithIdx(p.GetAtomIdx()))

    whole = Chem.Mol(mol)
    if Chem.SanitizeMol(whole, catchErrors=True) == Chem.SanitizeFlags.SANITIZE_NONE:
        parts = [(whole, range(whole.GetNumAtoms()))]
    else:
        mapping = []
        frags = Chem.GetMolFrags(
            mol, asMols=True, sanitizeFrags=False, fragsMolAtomMapping=mapping
        )
        parts = [
            (frag, index)
            for frag, index in zip(frags, mapping)
            if Chem.SanitizeMol(frag, catchErrors=True) == Chem.SanitizeFlags.SANITIZE_NONE
        ]
    for frag, index in parts:
        Chem.AssignChiralTypesFromBondDirs(frag)
        Chem.AssignStereochemistry(frag, cleanIt=True, force=True)
        rdCIPLabeler.AssignCIPLabels(frag)
        for a in frag.GetAtoms():
            entry = atoms[index[a.GetIdx()]]
            entry["hydrogens"] = a.GetTotalNumHs()
            if a.HasProp("_CIPCode"):
                entry["cip"] = a.GetProp("_CIPCode")
            if a.GetIsAromatic():
                entry["aromatic"] = True
        for b in frag.GetBonds():
            drawn = mol.GetBondBetweenAtoms(
                index[b.GetBeginAtomIdx()], index[b.GetEndAtomIdx()]
            )
            entry = bonds[drawn.GetIdx()]
            if b.GetIsAromatic():
                entry["aromatic"] = True
            if b.HasProp("_CIPCode"):
                entry["cip"] = b.GetProp("_CIPCode")
    return {"atoms": atoms, "bonds": bonds}


# --- 3D structures -----------------------------------------------------------

#: The most conformers a search may be asked to try: the most Meno's *How many* gives (lib/chem/conformersSought
#: `MOST_CONFORMERS`, where its basis is stated).
MOST_CONFORMERS = 5000
# conformers' random seed, and how many steps an optimisation may take, unless asked
SEED = 0x4D45
# how far apart two draws' seeds lie: more than the most conformers tried, so that no draw's embeddings are
# seeded as another's are, whichever way RDKit seeds each conformer from the seed
DRAW_STRIDE = 1_000_003
STEPS = 2000
#: How far a conformer search optimises each conformer in MMFF: on from where RDKit's own optimisation of them all stops
#: (MMFFOptimizeMoleculeConfs: a gradient of 1e-4 and an energy change of 1e-6), to a gradient of FORCE_TOL and an
#: energy change of ENERGY_TOL - so that a minimum reached twice is reached within Meno's same conformer (an all-atom
#: RMSD of 0.01 A over its symmetries), and two minima are not taken for one (the maintainer's ruling, 2026-11-13).
FORCE_TOL = 1e-6
ENERGY_TOL = 1e-12
#: How many threads a conformer search may use, unless asked: 0, as RDKit takes it, is every core. At most MOST_THREADS.
THREADS = 0
MOST_THREADS = 1024
# the force fields conformers may be optimised in
FIELDS = ("MMFF94", "MMFF94s", "UFF")
#: What is done where MMFF94 or MMFF94s is asked and has no parameters for the molecule (a boron, a metal): UFF in
#: its place, said in how they were made - or the molecule refused, saying why. The chemist's choice (`fallback`),
#: UFF unless chosen otherwise.
FALLBACKS = ("UFF", "refuse")


def whole_in(value, label, low, high):
    """`value` as a whole number from `low` to `high` - refused, saying so,
    where it is none (a fraction, text) or lies outside them: never cut to
    one, nor moved into range (the manifest marks each such option `whole`,
    and says its range)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value != int(value):
        raise ValueError(f"{label} is to be a whole number: {value!r} is not one")
    if not low <= value <= high:
        raise ValueError(f"{label} is to be from {low} to {high}: {int(value)} is not")
    return int(value)


def share_in(value, label):
    """`value` as a share, from 0 to 1 - refused, saying so, where it is none."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1:
        raise ValueError(f"{label} is to be a number from 0 to 1: {value!r} is not")
    return value


def options_of(m):
    """How conformers are to be made: how many to try, as Meno sends it
    (`count`: the chemist's number, or as many as the molecule needs, which
    Meno works out - lib/chem/conformersSought), from 1 to MOST_CONFORMERS;
    the options the manifest declares for the role (roleOptions), each as it
    may be; and the draw, where Meno asks in rounds (`draws`): its seed the
    role's, moved on DRAW_STRIDE for each draw - another set of tries for
    each, the same set for the same; the share of the tries, 0 to 1, Meno
    asks to be `free` of the rules RDKit's ETKDG v3 holds torsions to
    (`free_of_rules`; unsaid, none); the geometries to start from in place of any
    embedded (`starts`: `conformers`); and `threads`, how many threads the
    embedding and the optimising may use (0, unsaid: every core, as RDKit
    takes it - the same seed gave the same conformers and energies whichever
    it was, in the tests `HowManyTried` holds). A number that is none of
    these is refused (`whole_in`)."""
    o = m.get("options") or {}

    def number(key, label, default, low, high):
        return whole_in(o[key], label, low, high) if o.get(key) is not None else default

    count = whole_in(m["count"], "How many conformers to try", 1, MOST_CONFORMERS) if m.get("count") is not None else None
    # (the draw Meno asks for, a round of a search in rounds: its seed the role's, moved on by the draw - one that is no
    #  whole number from 0 refused, never run as another)
    draw = whole_in(m["draw"], "The draw asked for", 0, 2**31 - 1) if m.get("draw") is not None else 0
    return {
        "count": count,
        "seed": (number("seed", "Random seed", SEED, 0, 2**31 - 1) + draw * DRAW_STRIDE) % 2**31,
        "field": o.get("field") if o.get("field") in FIELDS else "MMFF94",
        "iters": number("iters", "Optimisation steps, at most", STEPS, 10, 100000),
        "threads": number("threads", "Threads, at most", THREADS, 0, MOST_THREADS),
        "fallback": o.get("fallback") if o.get("fallback") in FALLBACKS else "UFF",
        "free": share_in(m["free"], "The share of the tries free of the rules for torsions") if m.get("free") is not None else 0,
        "starts": m.get("starts"),
    }


def free_of_rules(params):
    """An embedding's parameters (ETKDG v3's) without the three of its rules
    that keep a torsion from standing some way it can: its torsion
    preferences (`useExpTorsionAnglePrefs`: with them a diene is never
    gauche), its amides, esters and acids held trans (`forceTransAmides`),
    and its distances across a bond of a larger ring, which hold an amide in
    one trans too (`useMacrocycle14config`). What it knows besides - aromatic
    rings flat, triple bonds straight (`useBasicKnowledge`) - is kept: so it
    is RDKit's KDG, the amides either way. Which forms are minima, and how
    high each stands, the force field then says. A double bond, which those
    torsion preferences hold flat too, is laid flat after (`lay_flat`)."""
    params.useExpTorsionAnglePrefs = False
    params.forceTransAmides = False
    params.useMacrocycle14config = False


#: What conformers were made from where Meno gave the geometries (`starts`), where a name of an embedding stands otherwise.
GIVEN = "geometries given"


#: What is said of conformers that came out as another stereoisomer, after how many: Meno's words for one set aside.
SET_ASIDE = "came out as another stereoisomer: set aside"


def embedding(free, starts=None):
    """What conformers are made from, by its name: the method they are embedded with - ETKDG v3, or RDKit's KDG for the
    share of them asked `free` (free_of_rules) - or the geometries given to start from, where some are."""
    if starts is not None:
        return GIVEN
    return "ETKDG v3" if not free else "KDG" if free == 1 else "ETKDG v3 and KDG"


def embedding_words(free, randomly):
    """What a search was embedded with, as its row says it: which share of the tries was free of the rules, too."""
    loose = "KDG, amides cis or trans"
    said = embedding(0) if not free else loose if free == 1 else f"{embedding(0)}; {round(100 * free)}% of the tries {loose}"
    return said + (", from random coordinates" if randomly else "")


#: How strongly a double bond's torsion is held as it is laid flat (`lay_flat`), in kcal/mol/deg^2 as RDKit's MMFF torsion
#: constraint takes it, and for how many steps at most. Measured on 24 tries of each of five Z azo compounds and an alkene, in
#: no ring, embedded as much as 72 degrees off flat: none turned over after these, some after 20 or 50 steps.
HOLD_FLAT = 0.1
FLAT_STEPS = 100


def lay_flat(mol, ids, threads):
    """Some of a molecule's conformers (`ids`), just embedded, with each double
    bond whose configuration `mol` states laid flat, cis or trans as stated:
    embedded without ETKDG's torsion preferences one is as much as 70
    degrees off flat (measured), from where MMFF94 takes an azo compound's N=N over to
    the other configuration as readily as back. Each is optimised in MMFF94
    for a few steps with those torsions held (mmff_tight `laid_flat`), and
    the ends of its cumulated double bonds as they stand (`ends_held`); it is
    then optimised as any other, those torsions not held. A trans one in a ring is left
    as its ring bends it, and a molecule MMFF94 has no parameters for as it
    was embedded."""
    torsions = []
    for d in configuration_of_isomer(mol, (), range(mol.GetNumBonds()))["doubles"]:
        bond = mol.GetBondWithIdx(d["bond"])
        if d["cis"] or not bond.IsInRing():
            torsions.append((d["ends"][0], bond.GetBeginAtomIdx(), bond.GetEndAtomIdx(), d["ends"][1], 0.0 if d["cis"] else 180.0))
    if not ids or not torsions or not rdForceFieldHelpers.MMFFHasAllMoleculeParams(mol):
        return
    binary = Chem.Mol(mol, confId=ids[0]).ToBinary()
    places = list(zip([mol.GetConformer(cid).GetPositions().flatten().tolist() for cid in ids], ends_held(mol, ids, cumulated(mol))))
    laid = shared_out(mmff_child.laid_flat, (binary, torsions, HOLD_FLAT, FLAT_STEPS), places, threads, POOL_LEAST)
    for cid, xyz in zip(ids, laid):
        put_at(mol, cid, xyz)


#: How strongly the two ends of a chain of cumulated double bonds are held as they must stand (`ends_held`), in
#: kcal/mol/deg^2 as RDKit's torsion constraints take it, shared among the torsions from the one end to the other: neither
#: MMFF94 nor UFF has a term across the chain, and either turns 2,3-pentadienedioic acid's ends into one plane. As stiff as
#: an allene itself, and no more: turning a dialkylallene's ends through one plane takes some 45 kcal/mol, and V sin^2 of the
#: angle off is, close to square, V (pi/180)^2 times its square. Measured: of the open chains tried none is 2.5 degrees off
#: square, and one in a ring comes as far off as its ring bends it - 1,2-cyclononadiene 14 degrees in MMFF94, its C=C=C 167.
HOLD_ENDS = 0.014
#: The smallest ring all of a chain may be in and still be held. Held in one of seven atoms or more, an allene's ends stand
#: nearer square than flat (53 degrees at seven, 68 at eight, MMFF94); in one of six (43) the hold would only pull at a
#: ring that does not let them: left to the force field.
LEAST_RING = 7
#: How far, in degrees, a geometry's ends stand from a chain with neither hand (even) or with neither E nor Z (odd), at the
#: least, for it to be said to have one.
LEAST_TURN = 10


def cumulated(mol, rows=()):
    """The chains of cumulated double bonds in `mol` whose ends stand some way
    to each other: every atom between the ends a carbon or nitrogen bonded to
    its two neighbours alone, by double bonds - so linear - and each end a
    trigonal carbon or nitrogen with one or two atoms besides (a ketene's
    oxygen has none). Not one all of which is in a ring of fewer than
    LEAST_RING atoms, nor one a dihedral of `rows` is held about: that is
    where the chemist puts its ends. Each its `atoms` in order, those bonded
    to each end (`on`), whether its double bonds are even in number
    (`square`: its ends at right angles; else in one plane) and whether all
    of it is in a ring."""
    def next_to(atom, but=None):
        return [b.GetOtherAtomIdx(atom.GetIdx()) for b in atom.GetBonds() if b.GetBondType() == Chem.BondType.DOUBLE and b.GetOtherAtomIdx(atom.GetIdx()) != but]

    between = {a.GetIdx() for a in mol.GetAtoms() if a.GetAtomicNum() in (6, 7) and a.GetDegree() == 2 and len(next_to(a)) == 2}
    chains = []
    for end in mol.GetAtoms():
        for second in next_to(end) if between and end.GetIdx() not in between else ():
            chain = [end.GetIdx(), second]
            while chain[-1] in between:
                chain.append(next_to(mol.GetAtomWithIdx(chain[-1]), chain[-2])[0])
            # (each found from both its ends: taken from the lower-numbered)
            if len(chain) < 3 or chain[0] > chain[-1]:
                continue
            on = [[n for n in neighbours_of(mol.GetAtomWithIdx(x)) if n not in chain] for x in (chain[0], chain[-1])]
            trigonal = all(mol.GetAtomWithIdx(x).GetAtomicNum() in (6, 7) and len(next_to(mol.GetAtomWithIdx(x))) == 1 for x in (chain[0], chain[-1]))
            rings = [len(ring) for ring in mol.GetRingInfo().AtomRings() if set(chain) <= set(ring)]
            driven = any(r["kind"] == "dihedral" and set(r["atoms"][1:3]) <= set(chain) for r in rows)
            if trigonal and all(len(x) in (1, 2) for x in on) and not driven and min(rings, default=LEAST_RING) >= LEAST_RING:
                chains.append({"atoms": chain, "on": on, "square": len(chain) % 2 == 1, "ring": bool(rings)})
    return chains


def turn_of(places, chain):
    """How far one end of a chain (`cumulated`) is turned from the other, in
    degrees: the torsion from the first atom on the one to the first on the
    other, a mean over every pair, each second atom's taken half a turn on."""
    a, c = chain["atoms"][0], chain["atoms"][-1]
    turns = [math.radians(dihedral_deg(places, i, a, c, j) + 180 * (p + q)) for p, i in enumerate(chain["on"][0]) for q, j in enumerate(chain["on"][1])]
    return math.degrees(math.atan2(sum(map(math.sin, turns)), sum(map(math.cos, turns))))


def has_a_side(turn, square):
    """Whether ends turned so have a hand (`square`), or are E or Z: LEAST_TURN or more from where they would have neither."""
    return abs((math.sin if square else math.cos)(math.radians(turn))) >= math.sin(math.radians(LEAST_TURN))


def as_ends_stand(turn, square):
    """How ends that must stand square, or in one plane, stand nearest `turn`: 90 or -90, 0 or 180 degrees."""
    return (90 if math.sin(math.radians(turn)) >= 0 else -90) if square else (0 if math.cos(math.radians(turn)) >= 0 else 180)


def ends_asked(mol, chains, axes):
    """How the ends of each chain are asked to stand, or None: an allene's
    hand as Meno gives it (`axes`, as `axes_given` takes them); else, where
    `mol` is a molecule in 3D and its ends are carbons, the hand it has, or
    its E or Z - not a chain's that ends in a nitrogen, which turns over by
    itself."""
    asked = []
    given = mol.GetConformer() if mol.GetNumConformers() and mol.GetConformer().Is3D() else None
    for chain in chains:
        ends, how = (chain["atoms"][0], chain["atoms"][-1]), None
        for x in axes or [] if chain["square"] else ():
            at = {int(a): int(r) for a, r in zip(x["atoms"], x["refs"])}
            if set(at) == set(ends):
                for end, on in zip(ends, chain["on"]):
                    if at[end] not in on:
                        raise ValueError(f"atom {at[end]} is not bonded to atom {end}, an end of the axis {ends[0]}-{ends[1]}")
                how = 90 * (1 if int(x["sense"]) > 0 else -1) * (-1) ** sum(on.index(at[end]) for end, on in zip(ends, chain["on"]))
        if how is None and given is not None and all(mol.GetAtomWithIdx(x).GetAtomicNum() == 6 for x in ends):
            turn = turn_of(given.GetPositions().flatten().tolist(), chain)
            how = as_ends_stand(turn, chain["square"]) if has_a_side(turn, chain["square"]) else None
        asked.append(how)
    return asked


def turned_over(mol, cid, chain):
    """Conformer `cid` with one end of a chain, and all it carries, given half
    a turn about the chain: the other hand, or E for Z. One in a ring is not."""
    last, end = chain["atoms"][-2:]
    side, more = {end}, [end]
    while more:
        for n in neighbours_of(mol.GetAtomWithIdx(more.pop())):
            if n not in side and n != last:
                side.add(n)
                more.append(n)
    places = mol.GetConformer(cid).GetPositions()
    at, along = places[end], places[end] - places[chain["atoms"][0]]
    along = along / math.sqrt(along @ along)
    for i in side:
        places[i] = 2 * (at + ((places[i] - at) @ along) * along) - places[i]
    put_at(mol, cid, places.flatten().tolist())


def ends_held(mol, ids, chains, asked=(), given=False):
    """For each conformer of `ids`, how the ends of the chains (`cumulated`)
    are held while it is optimised: [(i, j, k, l, degrees, strength)], every
    torsion from an atom on the one end to one on the other, as RDKit's
    torsion constraint takes it - an even number of double bonds' at right
    angles, an odd number's in one plane, by the hand, the E or the Z
    `asked`, where one is, else by the one the conformer has. One embedded
    the other way than asked is turned over first (`turned_over`; one in a
    ring is drawn over by the hold); a geometry `given` is not: it is held
    as it is, unless it has neither."""
    held = []
    for cid in ids:
        torsions = []
        for chain, how in zip(chains, asked or [None] * len(chains)):
            turn = turn_of(mol.GetConformer(cid).GetPositions().flatten().tolist(), chain)
            stands = as_ends_stand(turn, chain["square"])
            if how is not None and how != stands:
                if given and has_a_side(turn, chain["square"]):
                    how = stands
                elif not chain["ring"]:
                    turned_over(mol, cid, chain)
            stands = stands if how is None else how
            a, c = chain["atoms"][0], chain["atoms"][-1]
            pairs = [(i, j, (stands + 180 * (p + q) + 180) % 360 - 180) for p, i in enumerate(chain["on"][0]) for q, j in enumerate(chain["on"][1])]
            torsions += [(i, a, c, j, float(degrees), HOLD_ENDS / len(pairs)) for i, j, degrees in pairs]
        held.append(torsions)
    return held


def ends_words(mol, chains):
    """What was held of the chains' ends, in plain words: "the ends of C=C=C at right angles"; nothing where there is none."""
    said = ["the ends of " + "=".join(mol.GetAtomWithIdx(i).GetSymbol() for i in chain["atoms"]) + (" at right angles" if chain["square"] else " in one plane") for chain in chains]
    return ", ".join(dict.fromkeys(said))


def ends_as_rows(ends):
    """Ends held (`ends_held`, one conformer's) as restraints are (`restraint_rows`), for a force field made with those (`restrained_field`)."""
    return [{"kind": "dihedral", "atoms": list(four), "value": degrees, "strength": strength / TORSION_K} for *four, degrees, strength in ends]


def stated_by(mol, but=()):
    """Every configuration `mol` states, as `is_as_configured` looks for it:
    each centre, its first three neighbours and the sign of the volume they
    span (`centres`); each double bond, an atom on each end of it and
    whether they are cis (`doubles`) - but those of `but`, by index; each
    axis, its ends' lowest-numbered other neighbours and the sign of the
    torsion from the one to the other (`axes`: `axes_given`)."""
    stated = configuration_of_isomer(mol, range(mol.GetNumAtoms()), range(mol.GetNumBonds()))
    ends = lambda bond: (bond.GetBeginAtomIdx(), bond.GetEndAtomIdx())
    axes = []
    for bond in mol.GetBonds():
        if bond.GetStereo() in ATROPISOMERS:
            a, b = ends(bond)
            i, j = (min(n for n in neighbours_of(mol.GetAtomWithIdx(x)) if n != y) for x, y in ((a, b), (b, a)))
            axes.append((i, a, b, j, 1 if bond.GetStereo() == Chem.BondStereo.STEREOATROPCW else -1))
    return {
        "centres": [(c["atom"], *c["neighbours"][:3], c["sense"]) for c in stated["centres"]],
        "doubles": [(d["ends"][0], *ends(mol.GetBondWithIdx(d["bond"])), d["ends"][1], d["cis"]) for d in stated["doubles"] if d["bond"] not in but],
        "axes": axes,
    }


def volume(places, c, i, j, k):
    """The volume three atoms span as seen from a fourth, `c`: its sign says which way round they stand."""
    (a, b, d), (e, f, g), (h, l, m) = ([v - u for u, v in zip(places[c], places[n])] for n in (i, j, k))
    return (b * g - d * f) * h + (d * e - a * g) * l + (a * f - b * e) * m


def is_as_configured(mol, places, stated=None):
    """Whether a geometry (each atom's x, y, z) has every configuration
    `mol` states (`stated`, where it was worked out before: `stated_by`):
    each centre's, the sign of the volume its first three neighbours span;
    each double bond's, its two named atoms on one side or on two; each
    axis's, the sign of its torsion. What it leaves open is not asked
    about, and a centre laid flat has neither."""
    apart = lambda a, b: [v - u for u, v in zip(places[a], places[b])]
    cross = lambda u, v: [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]]
    dot = lambda u, v: sum(x * y for x, y in zip(u, v))
    stated = stated or stated_by(mol)
    side = lambda i, a, b, j: dot(cross(apart(a, b), apart(a, i)), cross(apart(a, b), apart(b, j)))
    turn = lambda i, a, b, j: dot(cross(apart(i, a), apart(a, b)), apart(b, j))
    return (
        all(sense * volume(places, *four) > 0 for *four, sense in stated["centres"])
        and all((side(*four) > 0) == cis for *four, cis in stated["doubles"])
        and all(sense * turn(*four) > 0 for *four, sense in stated["axes"])
    )


def put_in(mol, starts):
    """A molecule's conformers as the geometries Meno gives (`starts`), in
    their order: each the coordinates of all its atoms, hydrogens and all, in
    the order a search gives them back (its `frames`). One that is not that is
    refused, saying which - never cut, filled in, or left out - and so is one
    that is another stereoisomer (`is_as_configured`): what is given back is
    the molecule asked for."""
    if not isinstance(starts, list) or not starts:
        raise ValueError("No geometry to start from was given.")
    if len(starts) > MOST_CONFORMERS:
        raise ValueError(f"At most {MOST_CONFORMERS} geometries to start from are taken at once: {len(starts)} were given")
    n, stated = mol.GetNumAtoms(), stated_by(mol)
    for k, xyz in enumerate(starts, 1):
        if not isinstance(xyz, list) or len(xyz) != 3 * n:
            raise ValueError(f"Geometry {k} to start from is to have three coordinates for each of the {n} atoms, hydrogens and all")
        if not all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in xyz):
            raise ValueError(f"Geometry {k} to start from has a coordinate that is no number")
        if not is_as_configured(mol, [xyz[i : i + 3] for i in range(0, 3 * n, 3)], stated):
            raise ValueError(f"Geometry {k} to start from is another stereoisomer than the one asked for")
    mol.RemoveAllConformers()
    ids = []
    for xyz in starts:
        ids.append(mol.AddConformer(Chem.Conformer(n), assignId=True))
        put_at(mol, ids[-1], xyz)
    return ids


def embed(mol, count, seed, threads, free, held, holds):
    """A molecule's conformers embedded: `count` tries, the share `free` of
    them free of ETKDG's rules for torsions, after the others - which are
    those a search of so many made as ETKDG makes them - their double bonds
    laid flat (`lay_flat`). The conformers it now has, by their ids, and
    whether from random coordinates."""
    loose = math.floor(round(count * free, 6))
    # (an N held that RDKit counts trigonal is embedded as a pyramid: a P in its place, at the distances of the molecule with
    #  that N tetrahedral - `shaped`, for them alone)
    flat = [a.GetIdx() for a in mol.GetAtoms() if a.GetChiralTag() in SENSES and flat_to_rdkit(a)]
    stood = pyramids(mol, flat) if flat else mol
    shaped = Chem.Mol(mol) if flat else mol
    for i in flat:
        shaped.GetAtomWithIdx(i).SetHybridization(Chem.HybridizationType.SP3)
    kinds = [(n, let_go, embed_params(shaped, seed, threads, let_go, held, holds, bool(flat))) for n, let_go in ((count - loose, False), (loose, True)) if n]
    mol.RemoveAllConformers()
    stood.RemoveAllConformers()
    # (a crowded cage embeds from random coordinates where it does not otherwise)
    for randomly in (False, True):
        for n, let_go, params in kinds:
            params.useRandomCoords = params.useRandomCoords or randomly
            params.clearConfs = False
            made = list(rdDistGeom.EmbedMultipleConfs(stood, numConfs=n, params=params))
            if flat:
                for cid in made:
                    mol.AddConformer(Chem.Conformer(stood.GetConformer(cid)))
            if let_go:
                lay_flat(mol, made, threads)
        if mol.GetNumConformers():
            return [c.GetId() for c in mol.GetConformers()], params.useRandomCoords
    raise ValueError("no 3D structure could be made of it")


def embed_params(mol, seed, threads, free, held, holds, own_bounds=False):
    """How a molecule's conformers are embedded: by ETKDG v3, `free` of its
    rules for torsions or not, its metals held as Meno's `holds` say and the
    distances of `held` at their values - its own distances set where
    another atom is to be embedded in the place of one of its (`own_bounds`)."""
    eta = holds["eta"] if holds else []
    params = rdDistGeom.ETKDGv3()
    if free:
        free_of_rules(params)
    params.randomSeed = seed
    # (nothing pruned while embedding: ETKDG's raw coordinates are not yet chairs, and two embeddings that would
    # relax into different chairs can sit close to each other there - one was thrown away before the force
    # field could tell them apart, and which of a ring's two chairs survived was arbitrary. Every one optimised
    # is given back, as it came out.)
    params.pruneRmsThresh = -1.0
    params.numThreads = threads  # (0: every core)
    bounds = metal_bounds(mol, holds, free)
    # (each distance held, embedded at its value: an acid held at its base is a part of its own, placed there, not
    #  wherever ETKDG lays a part - laid apart, a weak hold never brought them together, pyridine's BH3 17 A off)
    if held:
        bounds = held_bounds(mol, held, bounds, free)
        params.embedFragmentsSeparately = False
    if bounds is None and own_bounds:
        bounds = rdDistGeom.GetMoleculeBoundsMatrix(mol, useMacrocycle14config=not free, forceTransAmides=not free)
    if bounds is not None:
        params.SetBoundsMat(bounds)
    if eta:
        # (an eta system is a fragment of its own, placed by the bounds to its metal: embedded together, from
        # random coordinates, which a star at no fixed place needs)
        params.embedFragmentsSeparately = False
        params.useRandomCoords = True
    return params


def refused_without_mmff(mol, field, fallback):
    """Raised where MMFF94 or MMFF94s is asked, has no parameters for `mol` - a metal, or an eta system's star,
    which MMFF types as nothing - and UFF in its place was not chosen (`fallback`, FALLBACKS)."""
    if fallback == "refuse" and field in ("MMFF94", "MMFF94s") and not rdForceFieldHelpers.MMFFHasAllMoleculeParams(mol):
        raise ValueError(f"{field} has no parameters for it, and UFF in its place was not chosen: choose UFF, or let UFF stand in")
#: Kilocalories per mole in a hartree: energies go back in hartrees. The hartree (4.3597447222071e-18 J,
#: CODATA 2018) times the Avogadro constant (6.02214076e23 per mole, exact, SI 2019), over the
#: thermochemical calorie (4.184 J, exact).
KCAL_PER_HARTREE = 627.509474


#: How FindPotentialStereo says an element's configuration is drawn, as Meno's requests name it: given, not given, or
#: drawn as not known - a wavy bond, a double bond of either configuration (CFG=2, as Meno writes it).
STATES = {
    Chem.StereoSpecified.Specified: "specified",
    Chem.StereoSpecified.Unspecified: "unspecified",
    Chem.StereoSpecified.Unknown: "unknown",
}


def stereo_read(blocks, axes=None):
    """A structure drawn, its parts read as one (`drawing_of_parts`) and
    sanitised, its stereo assigned from its wedges, its axes those Meno
    gives and no others (`axes_given`) - or what kept it from being: None
    where it cannot be read at all, else RDKit's sanitisation problem by
    name."""
    mol = drawing_of_parts(blocks)
    if mol is None:
        return None, None
    problem = Chem.SanitizeMol(mol, catchErrors=True)
    if problem != Chem.SanitizeFlags.SANITIZE_NONE:
        return None, str(problem).split(".")[-1]
    Chem.AssignChiralTypesFromBondDirs(mol)
    Chem.AssignStereochemistry(mol, cleanIt=True, force=True)
    axes_given(mol, axes)
    return mol, None


def blocks_of(m):
    """The parts a request gives: `molblocks`, or one `molblock`."""
    return m.get("molblocks") or [m["molblock"]]


def op_stereo_elements(m):
    """Every element of a structure that could be stereogenic, as RDKit's
    FindPotentialStereo finds it: its kind (`STEREO_KINDS`), the atom or
    bond it is centred on, by index - its parts' atoms and bonds in their
    order, one after another - and how its configuration is drawn
    (`STATES`). None left out: which are left open, and which never
    chosen, are Meno's (lib/chem/stereoOpen). One that cannot be read:
    `read` false; one RDKit cannot make sense of: its `problem`."""
    mol, problem = stereo_read(blocks_of(m))
    if mol is None:
        return {"read": False} if problem is None else {"read": True, "problem": problem}
    found = Chem.FindPotentialStereo(Chem.Mol(mol), cleanIt=True)
    return {
        "read": True,
        "elements": [
            {"kind": STEREO_KINDS.get(str(si.type).split(".")[-1], "other"), "at": si.centeredOn, "state": STATES.get(si.specified, "unknown")}
            for si in found
        ],
    }


def neighbours_of(atom):
    """An atom's neighbours, by index, in the order of its bonds: the order RDKit's chiral tags are read in."""
    return [b.GetOtherAtomIdx(atom.GetIdx()) for b in atom.GetBonds()]


def parity(named, order):
    """+1 where `named` is an even permutation of `order`, -1 where odd."""
    named, sign = list(named), 1
    for i, want in enumerate(order):
        j = named.index(want)
        if j != i:
            named[i], named[j] = named[j], named[i]
            sign = -sign
    return sign


def without_marks(mol, centres, doubles):
    """`mol` with the wavy bonds its drawing has at `centres` and at either
    end of `doubles` (by index) no longer said to be so, in place. RDKit reads
    a wavy bond as stereo not known, and that stands over a configuration set
    beside it: a double bond given cis or trans would be left with neither, a
    centre given its sense turned as one still open. A double bond left open
    beside one of these stays open."""
    at = set(centres)
    for i in doubles:
        at |= {mol.GetBondWithIdx(i).GetBeginAtomIdx(), mol.GetBondWithIdx(i).GetEndAtomIdx()}
    for bond in mol.GetBonds():
        # (a wavy bond, once read, is no more than this property of the bond)
        if bond.HasProp("_UnknownStereo") and {bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()} & at:
            bond.ClearProp("_UnknownStereo")
    return mol


def configured(mol, given):
    """`mol` with the configurations Meno gives (lib/chem/stereoOpen
    `Configuration`) as RDKit's tags. A centre's: the sign of the volume its
    first three neighbours span, in the order Meno names them - RDKit's
    CHI_TETRAHEDRAL_CCW where that is positive for its neighbours in the
    order of its bonds (measured on RDKit 2026.03.6, 2026-11-04, and held by
    scripts/calc/test_plugin_rdkit.py), turned by the parity of Meno's order
    against that one. A double bond's: cis or trans of the two atoms named.
    A wavy bond the drawing has at any of them is one no more
    (`without_marks`): it is given."""
    given = given or {}
    out = without_marks(Chem.Mol(mol), [int(c["atom"]) for c in given.get("centres") or []], [int(d["bond"]) for d in given.get("doubles") or []])
    for c in given.get("centres") or []:
        atom = out.GetAtomWithIdx(int(c["atom"]))
        order, named = neighbours_of(atom), [int(n) for n in c["neighbours"]]
        if sorted(order) != sorted(named):
            raise ValueError(f"atom {c['atom']}'s neighbours are not {named}")
        sense = int(c["sense"]) * parity(named, order)
        atom.SetChiralTag(Chem.ChiralType.CHI_TETRAHEDRAL_CCW if sense > 0 else Chem.ChiralType.CHI_TETRAHEDRAL_CW)
    for d in given.get("doubles") or []:
        bond = out.GetBondWithIdx(int(d["bond"]))
        bond.SetStereoAtoms(int(d["ends"][0]), int(d["ends"][1]))
        bond.SetStereo(Chem.BondStereo.STEREOCIS if d["cis"] else Chem.BondStereo.STEREOTRANS)
    if given.get("centres") or given.get("doubles"):
        # (written as RDKit writes the stereoisomer it is: the double bonds' cis and trans as their neighbours'
        #  directions, which its perception reads, and then a tag on a centre the rest leave no stereocentre - a
        #  ribitol's middle carbon, its ends alike - taken off, and a ring's as its canonical form has it. Each of
        #  the 250 stereoisomers of a 70-structure set made again so is the one enumerated: 2026-11-04)
        Chem.SetDoubleBondNeighborDirections(out)
        given_senses = {int(c["atom"]): SENSES[out.GetAtomWithIdx(int(c["atom"])).GetChiralTag()] for c in given.get("centres") or []}
        Chem.AssignStereochemistry(out, cleanIt=True, force=True)
        # (a centre Meno names that RDKit's perception leaves out is held beside its tags: a spiro centre's)
        hold_let_go(out, given_senses, given=True)
    return out


def configuration_of_isomer(mol, atoms, bonds):
    """What `configured` gives, read back from a stereoisomer: the
    configuration of each of the centres `atoms` and double bonds `bonds`
    (by index) it has one for, in Meno's terms."""
    centres, doubles = [], []
    for i in atoms:
        atom = mol.GetAtomWithIdx(i)
        tag = atom.GetChiralTag()
        if tag in (Chem.ChiralType.CHI_TETRAHEDRAL_CW, Chem.ChiralType.CHI_TETRAHEDRAL_CCW):
            centres.append({"atom": i, "neighbours": neighbours_of(atom), "sense": 1 if tag == Chem.ChiralType.CHI_TETRAHEDRAL_CCW else -1})
    for i in bonds:
        bond = mol.GetBondWithIdx(i)
        stereo = bond.GetStereo()
        if stereo not in (Chem.BondStereo.STEREOCIS, Chem.BondStereo.STEREOTRANS, Chem.BondStereo.STEREOE, Chem.BondStereo.STEREOZ):
            continue
        # (E and Z as RDKit's enumeration sets them: of the two stereo atoms it names, trans and cis)
        ends = list(bond.GetStereoAtoms())
        if len(ends) != 2:
            continue
        doubles.append({"bond": i, "ends": ends, "cis": stereo in (Chem.BondStereo.STEREOCIS, Chem.BondStereo.STEREOZ)})
    return {"centres": centres, "doubles": doubles}


def held_one_way(mol, moving, cis):
    """`mol` with each C=N in `moving` given a configuration - all cis, or all trans - so that an enumeration of
    what is left open passes them by; where an end of one has nothing else bonded to it, none."""
    out = Chem.Mol(mol)
    for i in moving:
        bond = out.GetBondWithIdx(i)
        a, b = bond.GetBeginAtom(), bond.GetEndAtom()
        na = next((x.GetIdx() for x in a.GetNeighbors() if x.GetIdx() != b.GetIdx()), None)
        nb = next((x.GetIdx() for x in b.GetNeighbors() if x.GetIdx() != a.GetIdx()), None)
        if na is None or nb is None:
            continue
        bond.SetStereoAtoms(na, nb)
        bond.SetStereo(Chem.BondStereo.STEREOCIS if cis else Chem.BondStereo.STEREOTRANS)
    return out


def let_go(mol, moving):
    """`mol` with each C=N in `moving` left without a configuration again: of either, as Meno draws it."""
    for i in moving:
        mol.GetBondWithIdx(i).SetStereo(Chem.BondStereo.STEREOANY)
    return mol


class TooLong(Exception):
    """A structure's stereoisomers not all tried by the time given (`embeddable`'s `deadline`)."""


def stereo_held(mol):
    """Everything of `mol` that tells it from its other stereoisomers, atom by
    atom and bond by bond: each atom's tag (and which arrangement of its
    kind), each bond's stereo - cis or trans, an axis's turn - with the two
    atoms it is said of. A MOL block does not say it all: cis or trans is in
    it by the coordinates alone, so E and Z given to one drawing
    (`configured`) are written as one block."""
    turn = "_chiralPermutation"
    return (
        tuple((int(a.GetChiralTag()), a.GetIntProp(turn) if a.HasProp(turn) else 0) for a in mol.GetAtoms()),
        tuple((int(b.GetStereo()), *b.GetStereoAtoms()) for b in mol.GetBonds()),
    )


def embeddable(mol, moving, most, in_3d=True, deadline=None):
    """Each stereoisomer the stereo `mol` leaves unassigned gives - the ones
    it gives kept as they are - at most `most`, and, `in_3d`, only those
    that can be made in 3D (RDKit's embedding tried, seeded by the isomer:
    the same answer every time): a bridgehead left open gives only the one
    its rings allow. The C=N bonds `moving` are held one way while the rest
    are given (`held_one_way`) - the other way where none of them embeds so
    - and let go again in each: never enumerated, never chosen.

    Worked out once for each structure as it is asked about - its atoms and
    bonds in their order, its stereo as given (`stereo_held`), and how
    (`EMBEDDABLE`): a page asks what to make and then makes it, and trying to embed each
    stereoisomer is slow (a camphor some 10 s). The tries themselves are
    never cut short; but where a `deadline` is given (time.monotonic()),
    TooLong is raised once it has passed, looked at as each stereoisomer
    comes back - between RDKit's tries, never within one - and nothing is
    kept of it. Each caller is given copies of its own."""
    key = (Chem.MolToMolBlock(mol, includeStereo=True, kekulize=False), stereo_held(mol), tuple(moving), most, in_3d)
    made = EMBEDDABLE.get(key)
    if made is None:
        options = StereoEnumerationOptions(onlyUnassigned=True, unique=True, maxIsomers=most, tryEmbedding=in_3d)
        made = []
        for cis in ([False, True] if moving else [None]):
            for isomer in EnumerateStereoisomers(held_one_way(mol, moving, cis) if moving else mol, options=options):
                if deadline is not None and time.monotonic() > deadline:
                    raise TooLong()
                made.append(let_go(isomer, moving))
            if made:
                break
        if deadline is not None and time.monotonic() > deadline:
            raise TooLong()
        if moving:
            unique = {}
            for isomer in made:
                unique.setdefault(Chem.MolToSmiles(isomer), isomer)
            made = list(unique.values())
        if len(EMBEDDABLE) >= EMBEDDABLE_KEPT:
            EMBEDDABLE.pop(next(iter(EMBEDDABLE)))
        EMBEDDABLE[key] = made
    return [Chem.Mol(m) for m in made]


#: What `embeddable` has worked out, by structure and how it was asked, the oldest first - as many as
#: `EMBEDDABLE_KEPT`.
EMBEDDABLE = {}
EMBEDDABLE_KEPT = 64


def op_stereoisomers(m):
    """A structure's stereoisomers, as Meno asks for them (Workspace/chem/
    openStereo): the configurations `configured` gives made first, then
    each stereoisomer the stereo still unassigned gives (`embeddable`) -
    tried in 3D where `inThreeD` - the C=N bonds named in `notEnumerated`
    passed by. At most `most`; where `whole`, one with more than that is
    answered `tooMany`, none made - counted only as far as one past it,
    never all (twenty double bonds left open give a million), with RDKit's
    bound on how many there could be. Not done within `withinMs`, where it
    is given: `tooLong`. Else each made, in the order RDKit gives them:
    its configuration of the open elements Meno names (`open`, its centres
    and double bonds), its SMILES and, with `drawings`, itself as a drawing
    (`drawing_block`) with its whole configuration beside it
    (`configuration_written`) - or why it cannot be one; and `free` where none was
    made: none can be made in 3D with its stereo held. The axes held in 3D
    are those Meno gives (`axes`), and no others (`axes_given`)."""
    started = time.monotonic()
    deadline = started + m["withinMs"] / 1000 if m.get("withinMs") else None
    mol, problem = stereo_read(blocks_of(m), m.get("axes"))
    if mol is None:
        raise ValueError(f"cannot make sense of the structure ({problem})" if problem else "This structure could not be read.")
    mol = configured(mol, m.get("configured"))
    moving = sorted(int(i) for i in m.get("notEnumerated") or [])
    # (each double bond left open is given both ways, a wavy bond beside it or not)
    without_marks(mol, [], [b.GetIdx() for b in mol.GetBonds() if b.GetStereo() == Chem.BondStereo.STEREOANY])
    most = int(m["most"])
    if m.get("whole"):
        # (how many the open elements could give at most, before any is made: over the most, counted only to one past
        #  it, as unique - one past the most is reached at once, but where many of the bound are alike, a symmetric
        #  structure with many left open: rare, and looked at no longer than any other. The C=N bonds passed by held
        #  one way: not counted)
        options = StereoEnumerationOptions(onlyUnassigned=True, unique=True, maxIsomers=0)
        counted_of = held_one_way(mol, moving, False)
        bound = GetStereoisomerCount(counted_of, options=options)
        if bound > most:
            for counted, _ in enumerate(EnumerateStereoisomers(counted_of, options=options), 1):
                if counted > most:
                    return {"tooMany": {"counted": counted, "bound": bound}}
                if deadline is not None and time.monotonic() > deadline:
                    return {"tooLong": True}
    try:
        made = embeddable(mol, moving, most, bool(m.get("inThreeD", True)), deadline)
    except TooLong:
        return {"tooLong": True}
    atoms = [int(i) for i in (m.get("open") or {}).get("atoms") or []]
    bonds = [int(i) for i in (m.get("open") or {}).get("bonds") or []]
    isomers = []
    for iso in made:
        one = {"configured": configuration_of_isomer(iso, atoms, bonds), "smiles": Chem.MolToSmiles(iso)}
        if m.get("drawings"):
            try:
                one["molblock"] = drawing_block(Chem.Mol(iso))
                one["configuration"] = configuration_written(iso)
            except ValueError as e:
                # (an adduct's drawing that cannot be written back as drawn - `as_drawn`)
                one["error"] = str(e)
        isomers.append(one)
    return {"isomers": isomers, "free": not made}


# What FindPotentialStereo calls each kind of element, as Meno's configurations name them.
STEREO_KINDS = {
    "Atom_Tetrahedral": "centre",
    "Bond_Double": "double",
    "Bond_Atropisomer": "axis",
    "Bond_Cumulene_Even": "cumulene",
}


def configuration_of(molblock):
    """Which stereoisomer a molecule in 3D is, read from its own geometry:
    each element that could be stereogenic - a centre, a double bond, an
    axis - its atoms, and whether its configuration is given (from 3D,
    every one that the geometry fixes); and a key that is the same for two
    molecules exactly when they are the same stereoisomer (RDKit's
    canonical SMILES, its hydrogens taken away after the geometry was read).

    The elements are FindPotentialStereo's, which tells apart what a test of
    neighbours' ranks alone would not - cis and trans in a 1,4-disubstituted
    cyclohexane, whose ring carbons each carry the configuration. RDKit
    marks the function experimental: the tests in scripts/calc hold its
    answers on a set of known cases, run whenever the plugin's RDKit
    changes (docs/PLUGINS.md)."""
    mol = read(molblock)
    conf = mol.GetConformer()
    conf.Set3D(True)
    Chem.AssignStereochemistryFrom3D(mol, confId=conf.GetId(), replaceExistingTags=True)
    elements = []
    for s in Chem.FindPotentialStereo(mol, cleanIt=False, flagPossible=True):
        name = str(s.type).split(".")[-1]
        kind = STEREO_KINDS.get(name, "other")
        # (an atom's element is the atom; a bond's, its two atoms)
        if name.startswith("Atom_"):
            atoms = [s.centeredOn]
        else:
            b = mol.GetBondWithIdx(s.centeredOn)
            atoms = sorted([b.GetBeginAtomIdx(), b.GetEndAtomIdx()])
        elements.append({"kind": kind, "atoms": atoms, "specified": s.specified == Chem.StereoSpecified.Specified})
    return {"elements": elements, "key": Chem.MolToSmiles(Chem.RemoveHs(mol))}


def op_configurations(m):
    """Each molecule's configuration (`configuration_of`), in the order given
    - or, for one that cannot be read, why, so that the rest are still
    answered."""
    out = []
    for block in m["molblocks"]:
        try:
            out.append(configuration_of(block))
        except Exception as e:  # noqa: BLE001 - one molecule's failure is said, not raised
            out.append({"error": str(e) or type(e).__name__})
    return {"molecules": out}


def kekule_order(bond):
    # (aromatic rings as alternating bonds: a 3D structure's bonds are drawn
    # as single, double and triple)
    return {Chem.BondType.SINGLE: 1, Chem.BondType.DOUBLE: 2, Chem.BondType.TRIPLE: 3}.get(bond.GetBondType(), 1)


def smiles_of(mol):
    """A stereoisomer's SMILES, any hydrogens drawn left out."""
    return Chem.MolToSmiles(Chem.RemoveHs(mol))


# --- metals ------------------------------------------------------------------

# A metal's bonds, as ETKDG and UFF are given them. ETKDG's bounds for a bond
# to a metal come from radii that put Pd-Cl near 2.7 A, and its ligands may
# meet; UFF types a metal from its hybridization, which RDKit does not perceive
# for one (it said "Unrecognized hybridization" for Pd, and with no terms for
# its bonds pushed it 8 to 25 A away or crashed). So what Meno sends to hold
# (`holds`: lib/chem/metalHolds - a metal's bonds' lengths, how far apart its
# ligands are kept, its eta rings, which metals are square planar, the
# stand-ins it allows) is made RDKit's bounds and UFF's restraints here, and a
# metal typed for UFF as a geometry UFF has for it; where UFF has none,
# nothing is optimised, and the chip says so.


def holds_of(m):
    """What Meno sends to hold a structure with metals (lib/chem/metalHolds
    `MetalHolds`), as the worker uses it - or None, where it sends none."""
    h = m.get("holds")
    if not h:
        return None
    pair = lambda i, j: (min(int(i), int(j)), max(int(i), int(j)))
    geometry = {int(g["metal"]): g["as"] for g in h.get("geometry") or []}
    return {
        "slack": float(h["slack"]),
        "length": {pair(b["i"], b["j"]): float(b["length"]) for b in h.get("bonds") or []},
        "floors": [(int(f["metal"]), int(f["j"]), int(f["k"]), float(f["angle"])) for f in h.get("floors") or []],
        "floor_rule": [(int(most), float(angle)) for most, angle in h.get("floorRule") or []],
        "eta": [(int(e["metal"]), int(e["star"]), [int(c) for c in e["atoms"]]) for e in h.get("eta") or []],
        "eta_length": {(int(e["metal"]), int(c)): float(d) for e in h.get("eta") or [] for c, d in zip(e["atoms"], e["lengths"]) if d is not None},
        "eta_clear": float(h.get("etaClear", 0)),
        "eta_apart": float(h.get("etaApart", 0)),
        "eta_near": float(h.get("etaNear", 0)),
        "anions": [(int(a["atom"]), int(a["hydrogens"]), int(a["metal"])) for a in h.get("anions") or []],
        "geometry": geometry,
        "trans": tuple(h["planar"]["trans"]) if h.get("planar") else (172.0, 180.0),
        "cis": tuple(h["planar"]["cis"]) if h.get("planar") else (85.0, 95.0),
        "hydrides": {int(x["metal"]): float(x["length"]) for x in h.get("hydrides") or []},
        "bridges": [(int(b["metals"][0]), int(b["halogen"]), int(b["metals"][1])) for b in h.get("bridges") or []],
        "bridge_slack": float(h.get("bridgeSlack", 0)),
        "stand_in": {s["el"]: s["as"] for s in h.get("standIn") or []},
    }


def with_hydrides(mol, holds):
    """`holds` with each hydrogen RDKit put on a metal of `mol` (one its file gives it that is not drawn as an atom:
    a hydride) given the length Meno gives that metal's hydrides."""
    for metal, d in (holds or {}).get("hydrides", {}).items():
        for x in mol.GetAtomWithIdx(metal).GetNeighbors():
            key = (min(metal, x.GetIdx()), max(metal, x.GetIdx()))
            if x.GetAtomicNum() == 1 and key not in holds["length"]:
                holds["length"][key] = d
    return holds


def bond_length(holds, i, j):
    """The length Meno gives a metal's bond between atoms `i` and `j` (A), or None."""
    return (holds or {}).get("length", {}).get((min(i, j), max(i, j)))


#: UFF's geometries for a metal, in the digit its atom types use, and the
#: hybridization RDKit types each from: tetrahedral, square planar, octahedral,
#: then the rest - tried in this order for up to four bonds, octahedral first
#: for more; a geometry Meno gives the metal first.
UFF_GEOMETRY = {
    "3": Chem.HybridizationType.SP3,
    "4": Chem.HybridizationType.SP2D,
    "6": Chem.HybridizationType.SP3D2,
    "5": Chem.HybridizationType.SP3D,
    "1": Chem.HybridizationType.SP,
    "2": Chem.HybridizationType.SP2,
}
#: What each geometry is called on the chip, and the digit of each geometry Meno names.
GEOMETRY_WORDS = {"1": "linear", "2": "trigonal", "3": "tetrahedral", "4": "square planar", "5": "trigonal bipyramidal", "6": "octahedral"}
GEOMETRY_DIGITS = {words: digit for digit, words in GEOMETRY_WORDS.items()}


def is_metal(atom):
    """A d- or f-block atom: one ETKDG and UFF need told about."""
    z = atom.GetAtomicNum()
    return 21 <= z <= 30 or 39 <= z <= 48 or 57 <= z <= 80 or 89 <= z <= 112


def as_ligand_anions(mol, holds):
    """Each ring or chain Meno takes as the anion it is bound as (`anions`: a
    cyclopentadienide's or allyl's carbon drawn neutral, given a charge of -1
    and its hydrogens, its metal one charge higher) made so. Whether any was."""
    anions = (holds or {}).get("anions") or []
    for atom, hydrogens, metal in anions:
        c = mol.GetAtomWithIdx(atom)
        c.SetFormalCharge(-1)
        c.SetNumRadicalElectrons(0)
        c.SetNoImplicit(True)
        c.SetNumExplicitHs(hydrogens)
        m = mol.GetAtomWithIdx(metal)
        m.SetFormalCharge(m.GetFormalCharge() + 1)
    if anions:
        mol.UpdatePropertyCache(strict=False)
        problem = Chem.SanitizeMol(mol, catchErrors=True)
        if problem != Chem.SanitizeFlags.SANITIZE_NONE:
            raise ValueError(f"cannot make sense of the structure ({problem})")
    return bool(anions)


def eta_apart(holds):
    """Two eta systems of one metal kept from overlapping, as Meno keeps them: each pair of their heavy atoms at
    least `etaApart` apart, [(i, j, low)]."""
    by_metal = {}
    for metal, _, atoms in holds["eta"]:
        by_metal.setdefault(metal, []).append(atoms)
    out = []
    for systems in by_metal.values():
        for x, a in enumerate(systems):
            for b in systems[x + 1:]:
                out += [(i, j, holds["eta_apart"]) for i in a for j in b]
    return out


def metal_bounds(mol, holds, free=False):
    """RDKit's bounds for a molecule with metals (`free`: its amides, esters
    and acids not held trans by them), as Meno holds them: each
    metal's bonds at the lengths it gives, within its `slack`, and the
    ligands its floors name at least their angle apart as seen from their
    metal; each eta system's atoms at their lengths from the metal, its star
    anywhere, the atoms on it let come within `etaNear` of the metal, other
    donors `etaClear` off it, two systems `etaApart`. None where it has no
    metal bonded, or the bounds cannot be made to agree."""
    from rdkit import DistanceGeometry
    metals = [a for a in mol.GetAtoms() if is_metal(a) and a.GetDegree()]
    if not metals or holds is None:
        return None
    slack = holds["slack"]
    eta = holds["eta"]
    stars = {star for _, star, _ in eta}
    # (the molecule with the metals' bonds left out)
    apart = Chem.RWMol(mol)
    for m in sorted((m.GetIdx() for m in metals), reverse=True):
        for n in [n.GetIdx() for n in apart.GetAtomWithIdx(m).GetNeighbors()]:
            apart.RemoveBond(m, n)
    try:
        bm = rdDistGeom.GetMoleculeBoundsMatrix(mol, forceTransAmides=not free)
    except RuntimeError:
        # (RDKit's own bounds can fail for a ring closed only through metals - two metals bridged by
        # two halides: then those of the molecule without its metals' bonds, which the rest sets)
        loose = apart.GetMol()
        loose.UpdatePropertyCache(strict=False)
        Chem.GetSymmSSSR(loose)
        bm = rdDistGeom.GetMoleculeBoundsMatrix(loose, forceTransAmides=not free)

    def put(i, j, low, high):
        i, j = min(i, j), max(i, j)
        bm[i][j] = high  # (upper bounds above the diagonal, lower below)
        bm[j][i] = low

    floor = {}
    for m, j, k, angle in holds["floors"]:
        floor.setdefault(m, []).append((j, k, angle))
    for m in metals:
        i = m.GetIdx()
        floor.setdefault(i, [])
        length = {}
        for bond in m.GetBonds():
            j = bond.GetOtherAtomIdx(i)
            d = bond_length(holds, i, j)
            if d is None:
                continue
            length[j] = d
            put(i, j, d - slack, d + slack)
        for j, k, angle in floor[i]:
            if j not in length or k not in length:
                continue
            cos = math.cos(math.radians(angle))
            dj, dk = length[j], length[k]
            low = math.sqrt(dj * dj + dk * dk - 2 * dj * dk * cos)
            lo, hi = min(j, k), max(j, k)
            put(j, k, max(bm[hi][lo], low), max(dj + dk + 2 * slack, low))
    # an eta system over its metal: each of its atoms at its eta length, its star anywhere (set at its
    # centre after), the atoms on it let come near the metal, and other ligands' donors kept off it
    n = mol.GetNumAtoms()
    for metal, star, atoms in eta:
        for k in range(n):
            if k != star:
                put(k, star, 0.0, 100.0)
        donors = [x.GetIdx() for x in mol.GetAtomWithIdx(metal).GetNeighbors() if x.GetIdx() not in stars]
        for c in atoms:
            d = holds["eta_length"].get((metal, c))
            if d is not None:
                put(metal, c, d - slack, d + slack)
            for x in mol.GetAtomWithIdx(c).GetNeighbors():
                k = x.GetIdx()
                if k not in atoms and k != metal and k != star:
                    lo, hi = min(k, metal), max(k, metal)
                    bm[hi][lo] = min(bm[hi][lo], holds["eta_near"])
            for k in donors:
                lo, hi = min(k, c), max(k, c)
                bm[hi][lo] = max(bm[hi][lo], holds["eta_clear"])
                bm[lo][hi] = max(bm[lo][hi], holds["eta_clear"])
    # (two eta systems of one metal kept from overlapping: eta_apart)
    for i, j, low in eta_apart(holds):
        lo, hi = min(i, j), max(i, j)
        bm[hi][lo] = max(bm[hi][lo], low)
        bm[lo][hi] = max(bm[lo][hi], low)
    if not DistanceGeometry.DoTriangleSmoothing(bm):
        return None
    return bm


def planar_angles(mol, cid, holds):
    """The angles to hold at each square-planar metal with four bonds, in one
    conformer, as Meno holds them: its two trans pairs those of its ligands
    that are furthest apart there as embedded (`trans`), the rest `cis` -
    so that cis and trans isomers both come out of a search, as embedding
    left them. A metal UFF types square planar whose four Meno says lie
    tetrahedral (d10) is held so by nothing. [(i, metal, j, (low, high))]"""
    pos = mol.GetConformer(cid).GetPositions()
    held = []
    for atom in mol.GetAtoms():
        if not is_metal(atom) or atom.GetDegree() != 4 or atom.GetHybridization() != Chem.HybridizationType.SP2D:
            continue
        c = atom.GetIdx()
        if holds["geometry"].get(c) == "tetrahedral":
            continue
        nb = [n.GetIdx() for n in atom.GetNeighbors()]

        def angle(i, j):
            u, v = pos[i] - pos[c], pos[j] - pos[c]
            cos = float((u * v).sum() / math.sqrt(float((u * u).sum() * (v * v).sum())))
            return math.degrees(math.acos(max(-1.0, min(1.0, cos))))

        pairings = [((0, 1), (2, 3)), ((0, 2), (1, 3)), ((0, 3), (1, 2))]
        trans = max(pairings, key=lambda pr: sum(angle(nb[a], nb[b]) for a, b in pr))
        for x in range(4):
            for y in range(x + 1, 4):
                held.append((nb[x], c, nb[y], holds["trans"] if (x, y) in trans else holds["cis"]))
    return held


#: How strongly a stood-in metal's bonds, and any metal's ligands' distance
#: apart, are held (kcal/mol/A^2): UFF's octahedral and square-planar angle
#: terms have a minimum at 0 degrees too, and two ligands of a metal are
#: never kept apart by their van der Waals terms (they are 1-3), so without
#: this two ligands could settle 30 degrees apart.
HOLD_BOND = 500.0
HOLD_APART = 100.0


def ligands_apart(holds):
    """Each metal's ligands held at least their floor's angle apart as seen
    from it (`floors`), as metal_bounds keeps them while embedding: [(j, k,
    low, high)]."""
    held = []
    for m, j, k, angle in holds["floors"]:
        cos = math.cos(math.radians(angle))
        dj, dk = bond_length(holds, m, j), bond_length(holds, m, k)
        if dj is not None and dk is not None:
            held.append((j, k, math.sqrt(dj * dj + dk * dk - 2 * dj * dk * cos), dj + dk + 1.0))
    return held


def angle_at(mol, cid, m, j, k):
    """The angle j-m-k in conformer `cid` (degrees)."""
    p = mol.GetConformer(cid).GetPositions()
    u, v = p[j] - p[m], p[k] - p[m]
    cos = float((u * v).sum() / math.sqrt(float((u * u).sum() * (v * v).sum())))
    return math.degrees(math.acos(max(-1.0, min(1.0, cos))))


def floor_words(mol, symbol, holds):
    """What the floor did at the metals of `symbol`, for its row: the angle held, or why none was."""
    at = {m: angle for m, _, _, angle in holds["floors"]}
    metals = [a for a in mol.GetAtoms() if a.GetSymbol() == symbol and a.GetDegree() > 1]
    if not metals:
        return ""
    held = sorted({at[a.GetIdx()] for a in metals if a.GetIdx() in at})
    if held:
        return ", ligands at least " + " or ".join(f"{x:g}°" for x in held) + " apart"
    a = metals[0]
    most = max((m for m, _ in holds["floor_rule"]), default=None)
    if most is not None and a.GetDegree() > most:
        return f", no angle held between ligands: {a.GetDegree()} atoms bonded to it"
    near = list(a.GetNeighbors())
    if any(x.GetAtomicNum() == 0 for x in near) or any(
        mol.GetBondBetweenAtoms(x.GetIdx(), y.GetIdx()) for i, x in enumerate(near) for y in near[i + 1:]
    ):
        return ", no angle held between ligands: a ligand bound through atoms side by side"
    return ""


def bridge_angles(mol, cid, holds):
    """The angles to hold at each bridging halogen in one conformer, as Meno
    holds them: as embedded there, `bridgeSlack` either way. [(i, halogen,
    j, (low, high))]"""
    pos = mol.GetConformer(cid).GetPositions()
    held = []
    slack = holds["bridge_slack"]
    for i, c, j in holds["bridges"]:
        u, v = pos[i] - pos[c], pos[j] - pos[c]
        cos = float((u * v).sum() / math.sqrt(float((u * u).sum() * (v * v).sum())))
        a = math.degrees(math.acos(max(-1.0, min(1.0, cos))))
        held.append((i, c, j, (max(0.0, a - slack), min(180.0, a + slack))))
    return held


def uff_with_metals(mol, ids, holds, iters, ff_mol=None, bonds=(), apart=(), interfrag=False, threads=THREADS, ends=None):
    """UFF's optimisation of each conformer of a molecule with metals: its
    metals' ligands kept apart, its square-planar metals' angles held
    (planar_angles), a halogen bridging two metals given UFF's linear form
    (whose angle term stays finite there: its natural angle is 180 degrees,
    and RDKit's term for an atom it does not take as linear divides by its
    sine) with its bonds held and its angle as embedded (bridge_angles),
    `bonds` held at their lengths and `apart` [(i, j, low, high)] kept so -
    done on `ff_mol`, the molecule with stand-ins, where one is given, and
    the places taken back; with `interfrag`, nothing between its fragments
    counted but these (an eta system's metal and ring are); and the ends of
    each conformer's cumulated double bonds held as `ends` says (`ends_held`).
    As UFFOptimizeMoleculeConfs answers: (not converged, energy) each, the
    energy UFF's own, without the holding terms."""
    ff_mol = ff_mol or mol
    apart = ligands_apart(holds) + list(apart)
    bridged = holds["bridges"]
    if bridged:
        if ff_mol is mol:
            ff_mol = Chem.Mol(mol)
        for _, x, _ in bridged:
            ff_mol.GetAtomWithIdx(x).SetHybridization(Chem.HybridizationType.SP)
        # (and its bonds to the metals held at their lengths, as a stood-in metal's are)
        held = {(min(i, j), max(i, j)) for i, j, _ in bonds}
        bonds = list(bonds)
        for i, x, j in bridged:
            for m in (i, j):
                d = bond_length(holds, m, x)
                if d is not None and (min(m, x), max(m, x)) not in held:
                    held.add((min(m, x), max(m, x)))
                    bonds.append((m, x, d))

    distances = [(i, j, d, d, HOLD_BOND) for i, j, d in bonds] + [(j, k, low, high, HOLD_APART) for j, k, low, high in apart]
    angles = {cid: planar_angles(ff_mol, cid, holds) + bridge_angles(ff_mol, cid, holds) for cid in ids}
    if any(angles.values()) or any(ends or ()):
        return uff_each(mol, ids, iters, ff_mol, interfrag, distances, [angles[cid] for cid in ids], ends, threads)

    def uff(cid):
        return rdForceFieldHelpers.UFFGetMoleculeForceField(ff_mol, confId=cid, ignoreInterfragInteractions=interfrag)

    # (the same terms for every conformer: optimised at once, on every core)
    ff = uff(ids[0])
    for i, j, low, high, k in distances:
        ff.UFFAddDistanceConstraint(i, j, False, low, high, k)
    done = rdForceFieldHelpers.OptimizeMoleculeConfs(ff_mol, ff, numThreads=threads, maxIters=iters)
    if ff_mol is not mol:
        for cid in ids:
            put_at(mol, cid, ff_mol.GetConformer(cid).GetPositions().flatten().tolist())
    return [(more, uff(cid).CalcEnergy()) for cid, (more, _) in zip(ids, done)]


def uff_each(mol, ids, iters, ff_mol, interfrag, distances, angles, ends, threads):
    """Each conformer optimised in UFF alone, its `angles` and its `ends` its
    own, in processes of their own where there are many (uff_held.py): on
    `ff_mol`, the places taken back. As `uff_with_metals` answers."""
    binary = Chem.Mol(ff_mol, confId=ids[0]).ToBinary()
    each = [(ff_mol.GetConformer(cid).GetPositions().flatten().tolist(), a, e) for cid, a, e in zip(ids, angles, ends or [[]] * len(ids))]
    done = shared_out(uff_child.optimised, (binary, iters, interfrag, distances), each, threads, UFF_POOL_LEAST)
    for cid, (_, _, xyz) in zip(ids, done):
        put_at(mol, cid, xyz)
    return [(more, energy) for more, energy, _ in done]


def uff_stood_in(mol, ids, holds, iters, threads=THREADS, ends=None):
    """Each conformer optimised by UFF with the metals Meno lets stand in
    (`standIn`: a lighter one of the group) for those it has no type for,
    their bonds held at their own lengths; and each eta system's star taken
    out of it (a lone hydrogen with no interactions: the force field has no
    star), the system held at its eta lengths over its metal, the metal
    typed for its sites - an eta system one - and nothing between fragments
    counted but what is held. As UFFOptimizeMoleculeConfs answers, with the
    stand-ins' energies; None where a metal has no stand-in, or UFF still
    lacks a parameter."""
    eta = holds["eta"]
    stand_in = holds["stand_in"]
    rw = Chem.RWMol(mol)
    sites = {}
    for metal, star, _ in eta:
        rw.RemoveBond(metal, star)
        sites[metal] = sites.get(metal, 0) + 1
    for metal in sites:
        sites[metal] += rw.GetAtomWithIdx(metal).GetDegree()
    for _, star, _ in eta:
        a = rw.GetAtomWithIdx(star)
        a.SetAtomicNum(1)
        a.SetNoImplicit(True)
    ff_mol = rw.GetMol()
    ff_mol.UpdatePropertyCache(strict=False)
    Chem.GetSymmSSSR(ff_mol)  # (its rings found again, its bonds to the stars gone)
    for atom in ff_mol.GetAtoms():
        if atom.GetSymbol() in stand_in and sites.get(atom.GetIdx(), atom.GetDegree()) <= 6:
            atom.SetAtomicNum(Chem.GetPeriodicTable().GetAtomicNumber(stand_in[atom.GetSymbol()]))
    typed = typed_for_uff(ff_mol, holds, sites)
    if any(digit is None for _, digit in typed) or not rdForceFieldHelpers.UFFHasAllMoleculeParams(ff_mol):
        return None
    stars = {star for _, star, _ in eta}
    bonds = [(b.GetBeginAtomIdx(), b.GetEndAtomIdx(), bond_length(holds, b.GetBeginAtomIdx(), b.GetEndAtomIdx())) for b in mol.GetBonds()
             if (b.GetBeginAtom().GetSymbol() in stand_in or b.GetEndAtom().GetSymbol() in stand_in)
             and bond_length(holds, b.GetBeginAtomIdx(), b.GetEndAtomIdx()) is not None]
    apart = []
    for metal, star, atoms in eta:
        for c in atoms:
            d = holds["eta_length"].get((metal, c))
            if d is not None:
                bonds.append((metal, c, d))
            for k in (x.GetIdx() for x in mol.GetAtomWithIdx(metal).GetNeighbors()):
                if k not in stars:
                    apart.append((c, k, holds["eta_clear"], 100.0))
    # (and its systems kept from overlapping, as while embedding: the force field counts nothing between them)
    apart += [(i, j, low, 100.0) for i, j, low in eta_apart(holds)]
    return uff_with_metals(mol, ids, holds, iters, ff_mol=ff_mol, bonds=bonds, apart=apart, interfrag=bool(eta), threads=threads, ends=ends)


def typed_for_uff(mol, holds, sites=None):
    """Each metal given the hybridization UFF types it from, as the geometry
    UFF has for it that suits its number of bonds - or of `sites`, by atom,
    where given (an eta system one site) - the one Meno gives it first; and
    what each was taken as, for the chip: [(symbol, geometry digit or None)]."""
    said = []
    for atom in mol.GetAtoms():
        bound = (sites or {}).get(atom.GetIdx(), atom.GetDegree())
        if not is_metal(atom) or not bound:
            continue
        if bound > 6:
            # (a ring bound through each of its atoms: no geometry of UFF's fits it)
            said.append((atom.GetSymbol(), None))
            continue
        order = "3465" + "12" if bound <= 4 else "6534" + "12"
        given = GEOMETRY_DIGITS.get(((holds or {}).get("geometry") or {}).get(atom.GetIdx(), ""))
        if given:
            order = given + order.replace(given, "")
        took = None
        for digit in order:
            trial = Chem.Mol(mol)
            trial.GetAtomWithIdx(atom.GetIdx()).SetHybridization(UFF_GEOMETRY[digit])
            if rdForceFieldHelpers.GetUFFVdWParams(trial, atom.GetIdx(), atom.GetIdx()) is not None:
                took = digit
                break
        if took:
            atom.SetHybridization(UFF_GEOMETRY[took])
        said.append((atom.GetSymbol(), took))
    return said


def method_of(mol, ids, field, stood_in, metals, holds, embedded, chains=()):
    """How a structure's conformers were made, in one line: what they were
    `embedded` with (`embedding`), the force field, and each thing held while
    it optimised that is no term of the force field's - so that a shape is
    read as what made it, a starting geometry, not taken for one found."""
    made = f"{embedded} + " + (field or ("UFF" if stood_in else "no force field"))
    held = []
    # (a metal's own bonds - not to an eta system's star, which is no atom)
    if any(is_metal(a) and any(x.GetAtomicNum() > 0 for x in a.GetNeighbors()) for a in mol.GetAtoms()):
        held.append("metal bonds at covalent lengths")
    if holds and holds["eta"]:
        held.append("η rings: metal–ring atom distances, rings ≥ %g Å apart" % holds["eta_apart"])
    if holds and metals and any(planar_angles(mol, cid, holds) for cid in ids[:1]):
        held.append("square-planar angles")
    if holds and holds["bridges"]:
        held.append("bridging halides' angles as embedded")
    if chains and (field or stood_in):
        held.append(ends_words(mol, chains))
    return made + ("; restrained: " + ", ".join(held) if held else "")


#: Fewer conformers than this are optimised on in MMFF here, not in processes of their own: starting them would take longer.
POOL_LEAST = 32
#: And in UFF with angles held, or in either with ends held (`ends_held`), each from its embedding on and not from close to its minimum: fewer than this.
UFF_POOL_LEAST = 8
#: How many chunks each process is given in a round, about: so that one slow chunk does not hold the rest back.
CHUNKS_EACH = 4
# (the processes conformers are optimised in, kept while the worker runs: started once, as many as asked)
_pool = {"size": 0, "pool": None}


def windowless_python():
    """The Python without a console that the processes are started with on Windows: the one beside the Python this environment
    was made from. Not the environment's own `pythonw.exe`, which is a launcher that starts the other: the pool's
    handles are given to the launcher, and the Python behind it cannot use them and dies. None where there is none."""
    found = os.path.join(os.path.dirname(getattr(sys, "_base_executable", None) or sys.executable), "pythonw.exe")
    return found if os.path.isfile(found) else None


def tight_pool(n):
    """Processes of their own, `n` of them, to optimise conformers in (`shared_out`): the same ones while `n` is the same."""
    if _pool["pool"] is None or _pool["size"] != n:
        if _pool["pool"] is not None:
            _pool["pool"].shutdown(wait=False, cancel_futures=True)
        context = multiprocessing.get_context("spawn")
        # (on Windows, the worker has no console, and a process of Python's own would open one of its own)
        windowless = windowless_python() if os.name == "nt" else None
        if windowless:
            context.set_executable(windowless)
        # (each ended once the worker is gone, however it went: mmff_tight `watch`)
        _pool["pool"] = ProcessPoolExecutor(max_workers=n, mp_context=context, initializer=mmff_child.watch, initargs=(os.getpid(),))
        _pool["size"] = n
    return _pool["pool"]


def shared_out(job, given, each, threads, least):
    """`job` - mmff_tight's or uff_held's, which takes a chunk: what is `given` for all, then some of `each` - done for all
    of `each`, its answers in their order: in chunks, in as many processes as threads it may use (on Windows 61 at most, as
    many as Python's pool there takes), where there are `least` of them or more; here where there are fewer, where it may
    use one alone, or where no processes can be had. Its answer is the same either way."""
    n = min(threads or os.cpu_count() or 1, MOST_THREADS, 61 if os.name == "nt" else MOST_THREADS)
    if n > 1 and len(each) >= least:
        size = max(1, -(-len(each) // (n * CHUNKS_EACH)))
        try:
            return [r for part in tight_pool(n).map(job, [(*given, each[k : k + size]) for k in range(0, len(each), size)]) for r in part]
        except (BrokenProcessPool, OSError):
            # (processes that could not be started, or died: done here, as they would have done it)
            _pool["pool"], _pool["size"] = None, 0
    return job((*given, each))


def put_at(mol, cid, xyz):
    """Conformer `cid` of `mol` put at `xyz`: each atom's x, y and z in turn."""
    conf = mol.GetConformer(cid)
    for i in range(mol.GetNumAtoms()):
        conf.SetAtomPosition(i, Point3D(xyz[3 * i], xyz[3 * i + 1], xyz[3 * i + 2]))


def mmff_tight(mol, ids, field, iters, threads=THREADS, ends=None):
    """Each conformer of `mol` optimised in MMFF (`field`, MMFF94 or MMFF94s) to FORCE_TOL and ENERGY_TOL: all of them
    as RDKit optimises them at once, on as many threads as it may use, at most `iters` steps; then each on from there,
    at most `iters` steps more (mmff_tight.py) - in as many processes of their own, where there are many: its
    ForceField.Minimize holds Python's lock, so threads would take turns. Each conformer is optimised alike, here or
    in a process: the answer is the same. As MMFFOptimizeMoleculeConfs answers: (not converged, energy) each, in the
    order of `ids`, the places where they ended. Where the ends of cumulated double bonds are held (`ends_held`, for
    each conformer), which RDKit's optimisation of them all cannot, both are done in mmff_tight.py: the energy MMFF's own."""
    held = any(ends or ())
    if not held:
        rdForceFieldHelpers.MMFFOptimizeMoleculeConfs(mol, numThreads=threads, maxIters=iters, mmffVariant=field)
    binary = Chem.Mol(mol, confId=ids[0]).ToBinary()
    each = list(zip([mol.GetConformer(cid).GetPositions().flatten().tolist() for cid in ids], ends or [[]] * len(ids)))
    done = shared_out(mmff_child.tightened, (binary, field, iters, FORCE_TOL, ENERGY_TOL), each, threads, UFF_POOL_LEAST if held else POOL_LEAST)
    for cid, (_, _, xyz) in zip(ids, done):
        put_at(mol, cid, xyz)
    return [(more, energy) for more, energy, _ in done]


def conformers_of(iso, how, made):
    """A stereoisomer's conformers, as RDKit makes them (`conformers`): each
    stereoisomer made itself, an enantiomer as much as any. `made` keeps
    what has been made, by SMILES, for the rest of the request - and by the
    centres held that the SMILES does not tell (`held_centres`)."""
    which = (smiles_of(iso), held_centres(iso))
    if which not in made:
        made[which] = conformers(iso, **how)
    return made[which]


def conformers(mol, count=None, seed=SEED, field="MMFF94", iters=STEPS, rows=(), holds=None, fallback="UFF", threads=THREADS, free=0, starts=None, axes=()):
    """A stereoisomer's conformers, embedded (ETKDG v3 - the share `free` of
    them without its rules for torsions: `free_of_rules`) and optimised (MMFF94,
    MMFF94s or UFF, as asked - UFF where MMFF has no parameters, or the
    molecule refused before anything is embedded, as `fallback` says) - every one
    RDKit made, as it made it, in the order it embedded them, with their
    energies; and how they were made, said as rows to show (`how`). How many
    are tried is `count`, as Meno sends it. Where Meno gives geometries
    instead (`starts`: `put_in`), none is embedded: each of them is optimised,
    just as one embedded is, nothing of its shape held - one that is no
    minimum falls to the one it leads to - and comes back in its place in
    their order. A molecule with metals is held as
    Meno's `holds` say (holds_of; lib/chem/metalHolds): its metals' bonds at
    the lengths given, its ligands a floor's angle apart, its eta systems over
    their metals, each star set at its system's centre (which `stars` names);
    where no force field has parameters for a metal, a lighter one of its
    group stands in where Meno allows it: its energies are given as the
    model's (`modelEnergies`), none as the molecule's; where none may, the
    embedded shapes are kept as they are, with no energies, and the rows say
    why. The two ends of cumulated double bonds, across which no force field
    here has a term, are held as they must stand while it is optimised - an
    allene's at right angles, by the hand of `axes`, or that of the molecule
    in 3D it is searched from (`ends_asked`), or each conformer's own
    (`ends_held`) - the energies without it, and said. Each is looked at as it came out (`is_as_configured`): one a force
    field took over to another stereoisomer - Z-1-phenyl-3,3-dimethyltriazene
    has no minimum in MMFF94, every try is E - is no conformer of the
    molecule asked for, and is left out, how many said (`setAside`, and in
    its row); a geometry given that came out so is refused, saying which, and
    where none is left the search is, saying that. Nothing else made is
    dropped: which are kept is Meno's."""
    if not count and starts is None:
        raise ValueError("How many conformers to try was not given.")
    eta = holds["eta"] if holds else []
    mol = with_held(Chem.AddHs(mol))
    holds = with_hydrides(mol, holds)
    # (an eta system's are where its metal holds them)
    chains = [c for c in cumulated(mol, rows) if not any(set(c["atoms"]) & set(atoms) for _, _, atoms in eta)]
    chains_asked = ends_asked(mol, chains, axes)
    refused_without_mmff(mol, field, fallback)
    if rows:
        # (refused before anything is embedded: none fixed - a search moves every atom - and only where it has no
        #  metal, whose own holds are not yet combined with them)
        if any(r["kind"] == "fixed" for r in rows):
            raise ValueError("A conformer search moves every atom, so it holds no atoms fixed: take them out of its restraints, or minimise with them instead")
        if eta or any(is_metal(a) and a.GetDegree() for a in mol.GetAtoms()):
            raise ValueError("A conformer search holds restraints only where the molecule has no metal: search without them, then minimise with them")
    # (from random coordinates, where it was: said on its row)
    ids, randomly = (put_in(mol, starts), False) if starts is not None else embed(mol, count, seed, threads, free, [r for r in rows if r["kind"] == "distance"], holds)
    ends = ends_held(mol, ids, chains, chains_asked, starts is not None) if chains else None
    asked = field
    metals = typed_for_uff(mol, holds)
    stand_in = holds["stand_in"] if holds else {}
    eta_metals = {mol.GetAtomWithIdx(metal).GetSymbol() for metal, _, _ in eta}
    stood = None
    untyped = sorted({el for el, digit in metals if digit is None})
    if rows:
        # (its restraints held while each conformer is optimised, as Minimise with restraints holds them)
        field, make = restrained_field(mol, rows, field, fallback)
        stood_in, results = False, []
        for k, cid in enumerate(ids):
            ff = make(cid, list(rows) + ends_as_rows(ends[k] if ends else ()))
            more = ff.Minimize(maxIts=iters, forceTol=FORCE_TOL, energyTol=ENERGY_TOL) if field.startswith("MMFF") else ff.Minimize(maxIts=iters)
            places = list(ff.Positions())
            conf = mol.GetConformer(cid)
            for i in range(mol.GetNumAtoms()):
                conf.SetAtomPosition(i, Point3D(places[3 * i], places[3 * i + 1], places[3 * i + 2]))
            # (its energy the force field's own: the restraints' not counted in)
            results.append((more, make(cid, ()).CalcEnergy(places)))
    elif eta:
        # (the stars and the systems' bonds are not UFF's: held, as uff_stood_in holds them, with no energies)
        field, results = None, None
        stood = uff_stood_in(mol, ids, holds, iters, threads, ends)
        stood_in = stood is not None
        untyped = sorted({el for el, digit in metals if digit is None and el in stand_in})
    elif field in ("MMFF94", "MMFF94s") and rdForceFieldHelpers.MMFFHasAllMoleculeParams(mol):
        stood_in = False
        results = mmff_tight(mol, ids, field, iters, threads, ends)
    elif not untyped and rdForceFieldHelpers.UFFHasAllMoleculeParams(mol):
        field, stood_in = "UFF", False
        results = uff_with_metals(mol, ids, holds, iters, threads=threads, ends=ends) if metals and holds else uff_each(
            mol, ids, iters, mol, True, [], [[]] * len(ids), ends, threads) if ends else rdForceFieldHelpers.UFFOptimizeMoleculeConfs(mol, numThreads=threads, maxIters=iters)
    else:
        # (UFF with no terms for an atom pushed it far off, or stopped on a missing parameter: it is not used
        # as it is - a lighter metal of the group stands in where one may, and no energies are given)
        field, results = None, None
        stood = uff_stood_in(mol, ids, holds, iters, threads, ends) if holds else None
        stood_in = stood is not None
    energy = {cid: e for cid, (_, e) in zip(ids, results)} if results else None
    # (the energies of the model they were optimised in, where that is not the molecule - a lighter metal of the
    # group standing in, eta rings held: not the molecule's, so not given as its energies, but given as the
    # model's, and the model said in the line that says how they were made)
    model = {cid: e for cid, (_, e) in zip(ids, stood)} if stood else None
    method = method_of(mol, ids, field, stood_in, metals, holds, embedding(free, starts), chains)
    if stood:
        method += "; modelled: " + ", ".join([f"{stand_in[el]} for {el}" for el in untyped] + (["the \u03b7 rings held"] if eta else []))
    for _, star, atoms in eta:
        for cid in ids:
            conf = mol.GetConformer(cid)
            c = conf.GetPositions()[atoms].mean(axis=0)
            conf.SetAtomPosition(star, Point3D(float(c[0]), float(c[1]), float(c[2])))
    # (every conformer as RDKit made it, in the order it embedded them - none taken for another, moved, renumbered
    #  or ranked - but those that came out as another stereoisomer; a double bond a restraint turns is as it was asked)
    stated = stated_by(mol, {bond.GetIdx() for r in rows if r["kind"] == "dihedral" for bond in [mol.GetBondBetweenAtoms(*r["atoms"][1:3])] if bond})
    kept = [cid for cid in ids if is_as_configured(mol, mol.GetConformer(cid).GetPositions().tolist(), stated)]
    aside = len(ids) - len(kept)
    if aside and (starts is not None or not kept):
        which = f"Geometry {next(k for k, cid in enumerate(ids, 1) if cid not in kept)} to start from" if starts is not None else (
            f"all {aside} structures made of it" if aside > 1 else "the structure made of it")
        out_of = field or ("UFF" if stood_in else None)
        raise ValueError(f"{which} came out{f' of {out_of}' if out_of else ''} as another stereoisomer than the one asked for")
    # (how far the conformers kept missed what their restraints hold, the largest of each kind over them all)
    misses = [restraints_missed([v for p in mol.GetConformer(cid).GetPositions() for v in p], rows) for cid in kept] if rows else []
    missed = [max((m[k] for m in misses if m[k] is not None), default=None) for k in (0, 1)]
    held = [w for w in (restraints_words(rows), missed_words(missed)) if w] if rows else []
    if chains and (field or stood_in):
        held.append(f"{ends_words(mol, chains)}, the energies without it")
    shown = Chem.Mol(mol)
    Chem.Kekulize(shown, clearAromaticFlags=True)
    return {
        # (each charge as drawn, where RDKit held a coordination bond in its dipolar form)
        "atoms": [{"el": a.GetSymbol(), "charge": drawn_charge(a)} for a in mol.GetAtoms()],
        "bonds": [
            {"a1": b.GetBeginAtomIdx(), "a2": b.GetEndAtomIdx(), "order": kekule_order(b)}
            for b in shown.GetBonds()
        ],
        "frames": [
            [round(v, 4) for p in mol.GetConformer(cid).GetPositions() for v in p] for cid in kept
        ],
        **({"energies": [energy[cid] / KCAL_PER_HARTREE for cid in kept]} if energy else {}),
        **({"modelEnergies": [model[cid] / KCAL_PER_HARTREE for cid in kept]} if model and not energy else {}),
        **({"stars": sorted(star for _, star, _ in eta)} if eta else {}),
        **({"setAside": aside} if aside else {}),
        "field": field or ("UFF" if stood_in else "none"),
        # (how they were made, in one line - and what was held that the force field does not say: shown with them)
        "method": method,
        # (short rows: the chip says them in a narrow card)
        "how": [
            *([{"label": "Started from", "text": f"{len(ids)} geometries given" if len(ids) > 1 else "the geometry given"}] if starts is not None else [
                {"label": "Embedded", "text": embedding_words(free, randomly)},
                {"label": "Random seed", "text": f"{seed}"},
            ]),
            *([{"label": "Optimised", "text": f"{field}, at most {iters} steps" + ((f", to a gradient of {FORCE_TOL:g}" if rows else f" and {iters} more to a gradient of {FORCE_TOL:g}") if field.startswith("MMFF") else "")}] if field else [
                {"label": "Optimised", "text": f"UFF, at most {iters} steps"
                 + "".join(f", {stand_in[el]} standing in for {el}" for el in untyped)} if stood_in else
                {"label": "Optimised", "text": "not: no force field here has parameters for " + " or ".join(untyped or ["it"])},
                {"label": "Energies", "text": "none: \u03b7-bound rings are held, not modelled" if eta
                 else "none: UFF has no parameters for " + " or ".join(untyped or ["it"])},
            ]),
            *([{"label": "Asked for", "text": f"{asked}, which has no parameters for this molecule"}] if field and field != asked else []),
            *([{"label": "Held", "text": "; ".join(held)}] if held else []),
            *([{"label": "Coordination bonds", "text": dipolar_words(mol)}] if dipolar_words(mol) else []),
            *[{"label": el, "text": ("bonds at covalent lengths, \u03b7 rings held over it" if el in eta_metals
               else f"bonds at covalent lengths, {GEOMETRY_WORDS[d]} in UFF" if d and field == "UFF" else "bonds at covalent lengths")
               + (floor_words(mol, el, holds) if holds else "")}
              for el, d in sorted(set(metals), key=lambda x: (x[0], x[1] or ""))],
            # (all of them, as made, but those of another stereoisomer: which are kept is Meno's - lib/chem/metalHolds
            #  `keptMade` - who says so here)
            {"label": "Kept", "text": f"{len(kept)} of {len(ids)} " + ("given" if starts is not None else f"embedded ({count} sought)") + (f"; {aside} {SET_ASIDE}" if aside else "")},
            {"label": "Made by", "text": f"RDKit {rdBase.rdkitVersion}"},
        ],
    }


def op_conformers(m):
    """Conformers of a structure drawn in 2D: of each stereoisomer `isomers`
    names, in its order - its configuration of what the drawing leaves
    open, in Meno's terms (`configured`), which Meno chose (Workspace/chem/
    openStereo) - or, none named, of the structure as drawn. Each goes back
    with the CIP label of every stereocentre and double bond (`cip`), atom
    by atom and bond by bond, and its SMILES. Each is every conformer RDKit
    made, in the order it embedded them (`conformers`), each made itself;
    or, where Meno gives geometries to start from (`starts`), what each of
    them led to - those of one stereoisomer, so of one at a time.
    Its axes held as Meno gives them (`axes`: those it reads from the
    drawing's wedges), and no others (`axes_given`): none given - by a
    Meno that sends none - and none is held. An allene's is the hand its
    ends are held to (`ends_held`)."""
    drawn = read(m["molblock"], axes=m.get("axes"))
    holds = holds_of(m)
    as_ligand_anions(drawn, holds)
    made, cache = [], {}
    how = {**options_of(m), "holds": holds, "axes": m.get("axes") or []}
    isomers = m.get("isomers") or [None]
    if how["starts"] is not None and len(isomers) > 1:
        raise ValueError("The geometries to start from are one stereoisomer's: ask for each stereoisomer by itself")
    for given in isomers:
        iso = configured(drawn, given)
        entry = dict(conformers_of(iso, how, cache))
        rdCIPLabeler.AssignCIPLabels(iso)
        entry["cip"] = {
            "atoms": {str(a.GetIdx()): a.GetProp("_CIPCode") for a in iso.GetAtoms() if a.HasProp("_CIPCode")},
            "bonds": {str(b.GetIdx()): b.GetProp("_CIPCode") for b in iso.GetBonds() if b.HasProp("_CIPCode")},
        }
        entry["smiles"] = Chem.MolToSmiles(iso)
        made.append(entry)
    return {"isomers": made}


def op_drawing_of(m):
    """A molecule in 3D as a formula to draw: its heavy atoms, in their
    order, laid out in 2D, wedged as its 3D structure says (for Meno's engine
    to draw afresh), with its configuration beside it (`configuration_written`). Where its bonds' orders are not known - all single, as a
    file of coordinates alone gives them - they are found from where its
    atoms are, if they can be."""
    mol = Chem.MolFromMolBlock(m["molblock"], sanitize=False, removeHs=False)
    if mol is None:
        raise ValueError("This structure could not be read.")
    # (whether its bonds' orders were found: DetermineBondOrders works from
    # each atom's electrons as what is bonded to it gives them, hydrogens
    # and all, so they are sought only where the molecule has its hydrogens)
    perceived = False
    if m.get("perceive") and any(a.GetAtomicNum() == 1 for a in mol.GetAtoms()):
        from rdkit.Chem import rdDetermineBonds

        try:
            found = Chem.Mol(mol)
            rdDetermineBonds.DetermineBondOrders(found, charge=int(m.get("charge", 0)))
            mol = found
            perceived = True
        except Exception:
            pass  # (as the file has them, then)
    problem = Chem.SanitizeMol(mol, catchErrors=True)
    if problem != Chem.SanitizeFlags.SANITIZE_NONE:
        raise ValueError(f"cannot make sense of the structure ({problem})")
    Chem.AssignStereochemistryFrom3D(mol)
    heavy = Chem.RemoveHs(mol)
    heavy.RemoveAllConformers()
    lay_out_2d(heavy)
    return {"molblock": Chem.MolToV3KMolBlock(heavy), "configuration": configuration_written(heavy), "perceived": perceived}


def op_orders_from_smiles(m):
    """A molecule in 3D whose bonds' orders its file does not give - a PDB
    entry's ligand, its hydrogens left out - given them from a SMILES of the
    same molecule: RDKit's AssignBondOrdersFromTemplate, matching the
    SMILES's heavy atoms to its own. Back with its atoms in their order, its
    bonds' orders (kekulized) and charges as the SMILES has them."""
    from rdkit.Chem import AllChem

    mol = Chem.MolFromMolBlock(m["molblock"], sanitize=False, removeHs=False)
    if mol is None:
        raise ValueError("This structure could not be read.")
    template = Chem.MolFromSmiles(m["smiles"])
    if template is None:
        raise ValueError("This SMILES could not be read.")
    # (the whole of it, not a part: as many heavy atoms either way)
    heavy = sum(1 for a in mol.GetAtoms() if a.GetAtomicNum() != 1)
    if template.GetNumHeavyAtoms() != heavy:
        raise ValueError("the SMILES is not this molecule's: its atoms and bonds do not match")
    try:
        given = AllChem.AssignBondOrdersFromTemplate(template, mol)
    except Exception as e:
        raise ValueError("the SMILES is not this molecule's: its atoms and bonds do not match") from e
    implicit(given)
    Chem.Kekulize(given, clearAromaticFlags=True)
    return {"molblock": Chem.MolToV3KMolBlock(given, kekulize=True)}


def implicit(mol):
    """Each atom left to carry the hydrogens its valence leaves it, none
    taken as an unpaired electron: a file of coordinates that leaves its
    hydrogens out says nothing either way."""
    for a in mol.GetAtoms():
        a.SetNoImplicit(False)
        a.SetNumRadicalElectrons(0)
    problem = Chem.SanitizeMol(mol, catchErrors=True)
    if problem != Chem.SanitizeFlags.SANITIZE_NONE:
        raise ValueError(f"cannot make sense of the structure ({problem})")


def op_add_hydrogens(m):
    """A molecule in 3D with its bonds' orders known, given the hydrogens its
    file leaves out: RDKit's AddHs, each placed where its atom's geometry
    puts it (addCoords). How many each atom carries is `hydrogens`, by atom,
    where it is given - as the chemist chose them, a bond to a metal in
    place of a hydrogen or not - and its unpaired electrons are the file's;
    else as many as its valence leaves room for. Back with its atoms in
    their order and the hydrogens after them."""
    mol = Chem.MolFromMolBlock(m["molblock"], sanitize=False, removeHs=False)
    if mol is None:
        raise ValueError("This structure could not be read.")
    counts = m.get("hydrogens")
    if counts is None:
        implicit(mol)
    else:
        if len(counts) != mol.GetNumAtoms():
            raise ValueError("a count of hydrogens for each atom is wanted")
        for a, h in zip(mol.GetAtoms(), counts):
            a.SetNoImplicit(True)
            a.SetNumExplicitHs(int(h))
        # (each atom's valence not checked: its hydrogens are the chemist's, a dative bond to a metal among its bonds)
        problem = Chem.SanitizeMol(mol, Chem.SanitizeFlags.SANITIZE_ALL ^ Chem.SanitizeFlags.SANITIZE_PROPERTIES, catchErrors=True)
        if problem != Chem.SanitizeFlags.SANITIZE_NONE:
            raise ValueError(f"cannot make sense of the structure ({problem})")
    with_h = Chem.AddHs(mol, addCoords=True)
    return {"molblock": Chem.MolToV3KMolBlock(with_h, kekulize=True)}


# --- a workflow's steps --------------------------------------------------------

#: The script a conformer search runs as a job, beside this one.
CONFORMERS_JOB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "conformers_job.py")
#: What a conformer search's job writes, and is read back from.
CONFORMERS_OUT = "conformers.json"

BOND_TYPES = {1: Chem.BondType.SINGLE, 2: Chem.BondType.DOUBLE, 3: Chem.BondType.TRIPLE, 4: Chem.BondType.AROMATIC}
RADICALS = {"doublet": 1, "triplet": 2, "singlet": 2}


def held_apart(entry, rows):
    """The coordination bonds of an entry a distance restraint holds, as
    pairs of atoms: held by that restraint alone - no bond of the force
    field's - as case F's protocol holds an acid at a base (docs/PLUGINS.md)."""
    pairs = {frozenset(r["atoms"]) for r in rows if r["kind"] == "distance"}
    return {frozenset((int(b["a1"]), int(b["a2"]))) for b in entry.get("bonds") or [] if b.get("coordination") and frozenset((int(b["a1"]), int(b["a2"]))) in pairs}


#: The least volume, in cubic angstroms, the first three neighbours of a centre span in 3D for it to have a sense: a carbon's
#: span about 2.6 at bonds of 1.5, a flat one's none.
LEAST_VOLUME = 0.1


def senses_in_3d(mol):
    """The sense of each centre RDKit's perception leaves out (`left_out`), by
    atom, as the molecule's own geometry has it; none for one laid flat."""
    places, senses = mol.GetConformer().GetPositions().tolist(), {}
    for atom in mol.GetAtoms():
        if atom.GetDegree() >= 3:
            v = volume(places, atom.GetIdx(), *neighbours_of(atom)[:3])
            if abs(v) > LEAST_VOLUME:
                senses[atom.GetIdx()] = 1 if v > 0 else -1
    return senses


def mol_of(entry, apart=()):
    """A molecule in 3D as Meno gives one: its atoms - element, isotope, place
    in angstroms, charge, radical - and its bonds by index with their orders;
    its stereo read from where its atoms are. A coordination bond in
    `apart` (`held_apart`) is left out: a restraint holds it."""
    atoms = entry.get("atoms") or []
    if not atoms:
        raise ValueError("a molecule has no atoms")
    rw = Chem.RWMol()
    for a in atoms:
        atom = Chem.Atom(str(a.get("el", "")))
        atom.SetFormalCharge(int(a.get("charge") or 0))
        # (an isotope is what the atom is: its weight, and - a CHD carbon - the configuration it has)
        if a.get("isotope"):
            atom.SetIsotope(int(a["isotope"]))
        if a.get("radical") in RADICALS:
            atom.SetNumRadicalElectrons(RADICALS[a["radical"]])
            atom.SetNoImplicit(True)
        rw.AddAtom(atom)
    for b in entry.get("bonds") or []:
        if b.get("coordination") and frozenset((int(b["a1"]), int(b["a2"]))) in apart:
            continue
        # (a coordination bond as RDKit's dative, from the atom that lends its pair - never a covalent single)
        kind = Chem.BondType.DATIVE if b.get("coordination") else BOND_TYPES.get(int(b.get("order", 1)), Chem.BondType.SINGLE)
        rw.AddBond(int(b["a1"]), int(b["a2"]), kind)
    mol = acceptors_as_drawn(rw.GetMol())
    conf = Chem.Conformer(len(atoms))
    for i, a in enumerate(atoms):
        conf.SetAtomPosition(i, Point3D(float(a["x"]), float(a["y"]), float(a["z"])))
    mol.AddConformer(conf, assignId=True)
    sanitized(mol)
    Chem.AssignStereochemistryFrom3D(mol)
    hold_let_go(mol, senses_in_3d(mol))
    return mol


MINIMISE_JOB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "minimise_job.py")
#: What a restrained minimisation's job writes, for `collect` to read back.
MINIMISE_OUT = "minimised.json"

#: RDKit's torsion constraint holds by k (the angle off, in degrees) squared; the entry record's dihedral by
#: k (the angle off, in radians) squared, halved (src/lib/entry.ts `Restraint`): the record's k, times this, is RDKit's.
TORSION_K = 0.5 * (math.pi / 180.0) ** 2


def restraint_rows(rows, n):
    """An entry's restraints (the entry record's `Restraint`, docs/PLUGINS.md)
    as they are held here, each checked - or why one cannot be, in words."""
    held = []
    for k, r in enumerate(rows or []):
        kind, atoms = r.get("kind"), list(r.get("atoms") or [])
        want = {"distance": 2, "dihedral": 4}.get(kind)
        if kind not in ("distance", "dihedral", "fixed") or (want and len(atoms) != want) or not atoms:
            raise ValueError(f"Restraint {k + 1} is no distance, dihedral or atoms fixed that can be held")
        if any(not isinstance(a, int) or a < 0 or a >= n for a in atoms):
            raise ValueError(f"Restraint {k + 1} names an atom the molecule does not have")
        # (held exactly, by a program that constrains: never held here by some strength in its place)
        if kind != "fixed" and r.get("exact"):
            raise ValueError(f"Restraint {k + 1}, a {kind}, is to be held exactly, and this plugin holds one only by a strength")
        if kind != "fixed":
            value, strength = r.get("value"), r.get("strength")
            if not isinstance(value, (int, float)) or not math.isfinite(value) or not isinstance(strength, (int, float)) or not strength > 0:
                raise ValueError(f"Restraint {k + 1}, a {kind}, has no value or strength to hold it by")
        held.append({"kind": kind, "atoms": atoms, "value": r.get("value"), "strength": r.get("strength")})
    return held


def minimised(mol, rows, field="MMFF94", iters=STEPS, start=None, fallback="UFF"):
    """`mol` minimised in a force field with its restraints held (Minimise
    with restraints): a distance by RDKit's distance constraint, k d^2 / 2 as
    the record has it (kcal mol-1 A-2, the same k); a dihedral by RDKit's
    torsion constraint, its k the record's times TORSION_K; atoms fixed as
    fixed points. The ends of cumulated double bonds are held as they stand
    where it starts (`ends_held`). MMFF94 or MMFF94s as asked, UFF where MMFF has no
    parameters (or refused, as `fallback` says); none where UFF has none
    either - said. From `start`, the
    places the restraints were first held at, where given; else from where
    its atoms are. Nothing between its parts is left out. Its energy is the
    force field's, without the restraints' own. Whether it converged within
    `iters` steps is said, and how far it missed what its restraints hold
    (`restraints_missed`)."""
    conf = mol.GetConformer()
    if start is not None:
        if len(start) != 3 * mol.GetNumAtoms():
            raise ValueError("Where its restraints were first held is not the molecule's atoms")
        for i in range(mol.GetNumAtoms()):
            conf.SetAtomPosition(i, Point3D(float(start[3 * i]), float(start[3 * i + 1]), float(start[3 * i + 2])))
    field, make = restrained_field(mol, rows, field, fallback)
    (ends,) = ends_held(mol, [conf.GetId()], cumulated(mol, rows))
    ff = make(-1, list(rows) + ends_as_rows(ends))
    converged = ff.Minimize(maxIts=iters) == 0
    places = list(ff.Positions())
    # (its energy the force field's own, at the places reached: the restraints' not counted in)
    energy = make(-1, ()).CalcEnergy(places)
    return {"frame": [round(v, 5) for v in places], "energy": energy / KCAL_PER_HARTREE, "field": field, "converged": converged, "iters": iters,
            "missed": restraints_missed(places, rows)}


def held_bounds(mol, held, bounds=None, free=False):
    """A molecule's bounds for embedding (its own - `free`: its amides, esters
    and acids not held trans by them - or `bounds`, a metal's already set)
    with each distance held at its value, upper and lower, and smoothed; or
    why the distances held cannot all be met together."""
    from rdkit import DistanceGeometry

    bounds = rdDistGeom.GetMoleculeBoundsMatrix(mol, forceTransAmides=not free) if bounds is None else bounds.copy()
    for r in held:
        i, j = sorted(r["atoms"])
        bounds[i][j] = bounds[j][i] = float(r["value"])
    if not DistanceGeometry.DoTriangleSmoothing(bounds):
        raise ValueError("The distances held cannot all be met together in one structure")
    return bounds


def restraints_words(rows):
    """What restraints were held, in a row's words: "2 distances, 1 torsion"."""
    count = lambda kind: sum(1 for r in rows if r["kind"] == kind)
    said = [f"{n} {word}{'' if n == 1 else 's'}" for n, word in ((count("distance"), "distance"), (count("dihedral"), "torsion")) if n]
    fixed = sum(len(r["atoms"]) for r in rows if r["kind"] == "fixed")
    if fixed:
        said.append(f"{fixed} atom{'' if fixed == 1 else 's'} fixed")
    return ", ".join(said) + " held, the energies without them"


def dihedral_deg(places, a, b, c, d):
    """The dihedral of four atoms at `places` (x, y and z by atom in turn), in degrees from -180 to 180."""
    P = [places[3 * i:3 * i + 3] for i in (a, b, c, d)]
    sub = lambda u, v: [u[0] - v[0], u[1] - v[1], u[2] - v[2]]
    cross = lambda u, v: [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]]
    dot = lambda u, v: u[0] * v[0] + u[1] * v[1] + u[2] * v[2]
    b1, b2, b3 = sub(P[1], P[0]), sub(P[2], P[1]), sub(P[3], P[2])
    n1, n2 = cross(b1, b2), cross(b2, b3)
    return math.degrees(math.atan2(math.sqrt(dot(b2, b2)) * dot(b1, n2), dot(n1, n2)))


def restraints_missed(places, rows):
    """How far `places` came from what `rows` hold: the largest miss of a
    distance, in A, and of a dihedral, in degrees the shorter way round -
    each None where none of its kind is held. Atoms fixed do not move."""
    at = lambda i: places[3 * i:3 * i + 3]
    distances = [abs(math.dist(at(r["atoms"][0]), at(r["atoms"][1])) - r["value"]) for r in rows if r["kind"] == "distance"]
    torsions = [abs((dihedral_deg(places, *r["atoms"]) - r["value"] + 180.0) % 360.0 - 180.0) for r in rows if r["kind"] == "dihedral"]
    return [max(distances) if distances else None, max(torsions) if torsions else None]


def missed_words(missed):
    """The largest misses, in a row's words: "missed by at most 0.004 Å and 1.2°"; none where nothing was measured."""
    said = [f"{missed[0]:.3f} \u00c5" if missed[0] is not None else "", f"{missed[1]:.1f}\u00b0" if missed[1] is not None else ""]
    said = [w for w in said if w]
    return "missed by at most " + " and ".join(said) if said else ""


def restrained_field(mol, rows, field="MMFF94", fallback="UFF"):
    """The force field a molecule is minimised in with restraints held - MMFF94
    or MMFF94s as asked, UFF where MMFF has no parameters (or refused, as
    `fallback` says: FALLBACKS), neither said where UFF has none - and how to
    make it for a conformer with restraints held
    (`make(cid, rows)`, initialised), each as the entry record states it: a
    distance by RDKit's distance constraint (k d^2 / 2, the same k), a
    dihedral by its torsion constraint (the record's k times TORSION_K),
    atoms fixed as fixed points. Nothing between the molecule's parts is
    left out."""
    refused_without_mmff(mol, field, fallback)
    if field in ("MMFF94", "MMFF94s") and rdForceFieldHelpers.MMFFHasAllMoleculeParams(mol):
        props = rdForceFieldHelpers.MMFFGetMoleculeProperties(mol, mmffVariant=field)
        base = lambda cid: rdForceFieldHelpers.MMFFGetMoleculeForceField(mol, props, confId=cid, ignoreInterfragInteractions=False)
        distance, torsion = "MMFFAddDistanceConstraint", "MMFFAddTorsionConstraint"
    elif rdForceFieldHelpers.UFFHasAllMoleculeParams(mol):
        field = "UFF"
        base = lambda cid: rdForceFieldHelpers.UFFGetMoleculeForceField(mol, confId=cid, ignoreInterfragInteractions=False)
        distance, torsion = "UFFAddDistanceConstraint", "UFFAddTorsionConstraint"
    else:
        raise ValueError("No force field here has parameters for it: neither MMFF94 nor UFF")

    def make(cid, held):
        ff = base(cid)
        for r in held:
            a = r["atoms"]
            if r["kind"] == "distance":
                getattr(ff, distance)(a[0], a[1], False, float(r["value"]), float(r["value"]), float(r["strength"]))
            elif r["kind"] == "dihedral":
                getattr(ff, torsion)(a[0], a[1], a[2], a[3], False, float(r["value"]), float(r["value"]), float(r["strength"]) * TORSION_K)
            else:
                for i in a:
                    ff.AddFixedPoint(i)
        ff.Initialize()
        return ff

    return field, make


def op_prepare(m):
    """A conformer search's jobs, or a restrained minimisation's: one for
    each molecule, its molecule - its restraints with it, and where they
    were first held - and the options written into its folder, run by this
    environment's Python."""
    step = m.get("step")
    if step not in ("conformers", "minimise"):
        raise ValueError(f"There is no step {step!r} to run as a job.")
    options = m.get("options") or {}
    jobs = []
    for i, entry in enumerate(m.get("entries") or []):
        rows = restraint_rows(entry.get("restraints"), len(entry.get("atoms") or []))
        mol_of(entry, held_apart(entry, rows))  # (one RDKit cannot make sense of, said now - not in its job)
        given = {"atoms": entry["atoms"], "bonds": entry.get("bonds") or [], "options": options, "count": entry.get("count")}
        if entry.get("free") is not None:
            given["free"] = entry["free"]
        if step == "conformers" and entry.get("starts") is not None:
            given["starts"] = entry["starts"]
        if entry.get("holds"):
            given["holds"] = entry["holds"]
        if rows:
            given["restraints"] = rows
        if step == "minimise" and entry.get("start") is not None:
            given["start"] = entry["start"]
        jobs.append({
            "entries": [i],
            "program": "python",
            "args": ["-u", MINIMISE_JOB if step == "minimise" else CONFORMERS_JOB, "molecule.json"],
            "files": [{"name": "molecule.json", "text": json.dumps(given)}],
            "reads": [MINIMISE_OUT if step == "minimise" else CONFORMERS_OUT],
        })
    if not jobs:
        raise ValueError("nothing came in")
    return {"jobs": jobs}


def missed_results(missed):
    """A restrained minimisation's largest misses, as results on its molecule (the general form, docs/PLUGINS.md)."""
    d, t = missed or [None, None]
    return [
        *([{"id": "restraint-distance-missed", "on": "molecule", "group": "Restraints", "label": "Largest distance miss", "value": round(d, 4), "quantity": "length"}] if d is not None else []),
        *([{"id": "restraint-torsion-missed", "on": "molecule", "group": "Restraints", "label": "Largest torsion miss", "value": round(t, 2), "quantity": "angle"}] if t is not None else []),
    ]


def op_collect(m):
    """What a conformer search's job wrote, as Meno's output form: each
    conformer a geometry, in the order RDKit embedded them, with its
    energy. Or a restrained minimisation's: the geometry it reached, its
    energy, and whether it converged."""
    if m.get("step") not in ("conformers", "minimise"):
        raise ValueError(f"There is no step {m.get('step')!r} to run as a job.")
    if m.get("ended") != "done":
        lines = [line.strip() for line in (m.get("log") or "").splitlines() if line.strip()]
        return {"why": lines[-1] if lines else "it said nothing"}
    if m.get("step") == "minimise":
        text = (m.get("files") or {}).get(MINIMISE_OUT)
        if not text:
            raise ValueError("the minimisation wrote nothing")
        made = json.loads(text)
        return {"outputs": [{
            "schema": 1,
            "program": "RDKit",
            "version": made.get("version"),
            "method": f"{made['field']}, restrained",
            "atoms": [a["el"] for a in made["atoms"]],
            "frames": [made["frame"]],
            "energies": [made["energy"]],
            "optimised": bool(made.get("converged")),
            # (how far it missed what its restraints hold: a weak strength set by hand shows here, not silently)
            "results": missed_results(made.get("missed")),
        } for _ in m.get("entries") or []]}
    text = (m.get("files") or {}).get(CONFORMERS_OUT)
    if not text:
        raise ValueError("the search wrote no conformers")
    made = json.loads(text)
    # (what they were embedded with, as the job wrote it: one begun by a version before this wrote none)
    embedded = made.get("embedded", embedding(False))
    outputs = []
    for entry in m.get("entries") or []:
        outputs.append({
            "schema": 1,
            "program": "RDKit",
            "version": made.get("version"),
            "method": f"{embedded}, " + (made.get("field", "MMFF94") if made.get("field") != "none" else "not optimised"),
            "atoms": [a["el"] for a in made["atoms"]],
            "frames": made["frames"],
            "energies": made.get("energies"),
            # (how many came out as another stereoisomer, where any did: said with the molecule, as the page's rows say it)
            "results": [{"id": "other-stereoisomer", "on": "molecule", "group": "Conformer search", "label": "Set aside, another stereoisomer", "value": made["setAside"], "quantity": "number", "digits": 0}] if made.get("setAside") else [],
        })
    return {"outputs": outputs}


def op_run(m):
    """A step done at once: one on structures drawn (`STRUCTURE_STEPS`), or
    one on molecules in 3D and conformer sets (`ENTRY_STEPS`) - which, as
    `holds` says what came in."""
    holds = m.get("holds")
    steps = STRUCTURE_STEPS if holds == "structures" else ENTRY_STEPS if holds in ("molecules", "conformers") else {}
    if m.get("step") in steps:
        return steps[m["step"]](m.get("entries") or [], m.get("options") or {})
    raise ValueError(f"There is no step {m.get('step')!r} to run at once on {holds!r}.")


# --- Steps on structures drawn ------------------------------------------------
#
# Each is given the structures of a set, each as its MOL blocks - one for
# each of its parts - and answers for each, in their order: kept as drawn
# ({"as": "drawn"}), made anew ({"made": [block, ...]}: its stereoisomers,
# drawings for Meno's engine to lay out again), or set aside, saying why
# and what kind of reason it is ({"aside": why, "kind": kind}). Nothing is
# changed in a structure kept, and nothing is chosen for one: what cannot
# be decided from the drawing is set aside.


def drawing_of_parts(blocks):
    """A structure drawn, its parts read as one molecule - unsanitised, as
    drawn, but read as every op of the worker reads a drawing (`read`): a
    coordination bond takes no hydrogen (`acceptors_as_drawn`), and one to
    a full group-13 acceptor is held in its dipolar form (`dipolar_adducts`)
    - or None where it cannot be read at all."""
    mols = [Chem.MolFromMolBlock(b, sanitize=False, removeHs=False) for b in blocks]
    if not mols or any(x is None for x in mols):
        return None
    mol = mols[0]
    for more in mols[1:]:
        mol = Chem.CombineMols(mol, more)
    acceptors_as_drawn(mol)
    dipolar_adducts(mol)
    return mol


def op_structure_facts(m):
    """What RDKit makes of each structure drawn, its parts read as one
    (`drawing_of_parts`), as facts for Meno's *Check structures* to decide
    on - none of it judged here: each atom's element, atomic number and
    charge, the valence RDKit gives it and the most it could be
    (`too_many`), its unpaired electrons, and which part of the structure it
    is in; and where RDKit cannot make sense of the whole, what its
    sanitisation said (`problem`). One it cannot read at all: `read` false.
    A lone H+ written as V2000 is not read (Meno writes V3000, which it
    is)."""
    out = []
    for e in m.get("structures") or []:
        mol = drawing_of_parts(e.get("molblocks") or [])
        if mol is None:
            out.append({"read": False})
            continue
        mol.UpdatePropertyCache(strict=False)
        part = {i: k for k, frag in enumerate(Chem.GetMolFrags(mol, asMols=False, sanitizeFrags=False)) for i in frag}
        atoms = [
            {"el": a.GetSymbol(), "z": a.GetAtomicNum(), "charge": a.GetFormalCharge(), "radicals": a.GetNumRadicalElectrons(), "part": part[a.GetIdx()], **too_many(a)}
            for a in mol.GetAtoms()
        ]
        facts = {"read": True, "atoms": atoms}
        problem = Chem.SanitizeMol(Chem.Mol(mol), catchErrors=True)
        if problem != Chem.SanitizeFlags.SANITIZE_NONE:
            facts["problem"] = str(problem).split(".")[-1]
        out.append(facts)
    return {"structures": out}


#: The descriptors *Descriptors* gives each structure: its name, unit (Meno's units table, or "none"), how
#: RDKit works it out, and the function. Each of the molecule as drawn, its hydrogens counted as its atoms have
#: them.
DESCRIPTORS = [
    ("mw", "g/mol", "average molecular weight (Descriptors.MolWt)", lambda m: Descriptors.MolWt(m)),
    ("logp", "none", "Wildman-Crippen logP (Crippen.MolLogP)", lambda m: Crippen.MolLogP(m)),
    ("tpsa", "Å2", "topological polar surface area, Ertl (rdMolDescriptors.CalcTPSA)", lambda m: rdMolDescriptors.CalcTPSA(m)),
    ("hbd", "none", "hydrogen-bond donors (rdMolDescriptors.CalcNumHBD)", lambda m: rdMolDescriptors.CalcNumHBD(m)),
    ("hba", "none", "hydrogen-bond acceptors (rdMolDescriptors.CalcNumHBA)", lambda m: rdMolDescriptors.CalcNumHBA(m)),
    ("rotatable", "none", "rotatable bonds, strict (rdMolDescriptors.CalcNumRotatableBonds)", lambda m: rdMolDescriptors.CalcNumRotatableBonds(m)),
]


def counted_of(mol):
    """`mol` as its atoms are counted: each hydrogen written out as an atom
    folded into the atom it stands on, a deuterium and a tritium as an H.
    RDKit keeps one that has a mass number an atom of its own, and counts
    ethanol-OD's O-D a rotatable bond and acetic acid-OD's oxygen an
    acceptor more. One that stands on no other atom stays: dihydrogen's, a
    lone proton."""
    plain = Chem.Mol(mol)
    for atom in plain.GetAtoms():
        if atom.GetAtomicNum() == 1:
            atom.SetIsotope(0)
    return Chem.RemoveHs(plain)


#: The types of the Wildman-Crippen table (S. A. Wildman, G. M. Crippen, J. Chem. Inf. Comput. Sci. 39, 868-873, 1999) that say
#: nothing of the atom they are given: none, which an element with no row in it gets, and counts as nothing; and Me2, the one
#: row, of one value, for every element of the d block.
NO_LOGP_TYPE = ("", "Me2")


def without_logp(mol):
    """The elements of a molecule the logP's own table has no value of
    (NO_LOGP_TYPE), as it types each atom, in order: a sum with one of them
    in it is the logP of what stands about it, not of the molecule."""
    n = mol.GetNumAtoms()
    types, labels = [0] * n, [""] * n
    rdMolDescriptors._CalcCrippenContribs(mol, True, types, labels)
    return sorted({a.GetSymbol() for a, label in zip(mol.GetAtoms(), labels) if label in NO_LOGP_TYPE})


def descriptors_of(mol):
    """RDKit's descriptors of a molecule (`DESCRIPTORS`), each its value, its
    unit and how it was worked out - of the molecule, its hydrogens counted
    as its atoms have them, whether they are written out or not, and those
    of any isotope alike (`counted_of`); its weight alone has its isotopes'
    masses. A lone atom
    or ion - Na+, Cl-, a lone metal: one atom, no bond, no hydrogen - has no
    logP of its own: Crippen's is a sum over atoms typed by what they are
    bonded to, and gives every lone ion one type's value. Nor has a molecule
    with an atom that table has no value of (`without_logp`): cisplatin's Pt,
    a lanthanide. Left out, and said so; its weight and the rest, as for any -
    its polar surface too, which is by its method that of the N and O alone."""
    counted = counted_of(mol)
    lone = counted.GetNumAtoms() == 1 and counted.GetAtomWithIdx(0).GetTotalNumHs() == 0
    unknown = [] if lone else without_logp(counted)
    given = [d for d in DESCRIPTORS if not ((lone or unknown) and d[0] in UNDEFINED_ALONE)]
    values = {name: f(mol if name == "mw" else counted) for name, _, _, f in given}
    properties = {name: {"value": round(float(values[name]), 4) if unit != "none" or name == "logp" else int(values[name]), "unit": unit, "method": how} for name, unit, how, _ in given}
    if lone:
        properties["not_given"] = {"value": f"{', '.join(UNDEFINED_ALONE)}: not defined for a lone ion", "unit": "none", "method": "what Descriptors leaves out of a lone atom or ion"}
    if unknown:
        properties["not_given"] = {"value": f"{', '.join(UNDEFINED_ALONE)}: not defined for a structure with {' or '.join(unknown)}", "unit": "none", "method": "what Descriptors leaves out where its method has no value of an atom"}
    return properties


def step_descriptors(entries, options):
    """*Descriptors* on structures drawn: each structure kept as drawn, with
    RDKit's descriptors of it (`descriptors_of`); set aside, saying why,
    where RDKit cannot make sense of it - nothing worked out of a structure
    it does not read as drawn."""
    out = []
    for e in entries:
        mol = drawing_of_parts(e.get("molblocks") or [])
        if mol is None:
            out.append({"aside": "it could not be read", "kind": "unreadable"})
            continue
        problem = Chem.SanitizeMol(mol, catchErrors=True)
        if problem != Chem.SanitizeFlags.SANITIZE_NONE:
            out.append({"aside": f"RDKit cannot make sense of it ({str(problem).split('.')[-1]})", "kind": "valence"})
            continue
        out.append({"as": "drawn", "properties": descriptors_of(mol)})
    return {"structures": out}


def step_descriptors_3d(entries, options):
    """*Descriptors* on molecules in 3D and on conformers: each entry kept
    with RDKit's descriptors of its molecule (`descriptors_of`) - the same
    values the same molecule drawn gives, none of them read from where its
    atoms stand, its hydrogens written out or not (`counted_of`). One RDKit cannot
    make sense of is set aside in its own words, nothing worked out of it."""
    out = []
    for e in entries:
        try:
            properties = descriptors_of(mol_of(e))
        except Exception as x:  # (this entry alone, in the words it was refused in)
            out.append({"aside": str(x) or type(x).__name__, "kind": "unreadable"})
            continue
        out.append({"properties": properties})
    return {"entries": out}


#: The descriptors not defined for a lone atom or ion, nor with an atom they have no value of: Wildman-Crippen logP, a sum over atoms typed by their bonds.
UNDEFINED_ALONE = ("logp",)


#: The steps on structures drawn, by kind.
STRUCTURE_STEPS = {"descriptors": step_descriptors}

#: The steps on entries in 3D - a set of molecules, or of conformers - by kind.
ENTRY_STEPS = {"descriptors": step_descriptors_3d}


OPS = {
    "prepare": op_prepare,
    "collect": op_collect,
    "run": op_run,
    "to_smiles": op_to_smiles,
    "rxn_to_smiles": op_rxn_to_smiles,
    "from_smiles": op_from_smiles,
    "smiles_read": op_smiles_read,
    "analyse": op_analyse,
    "structure_facts": op_structure_facts,
    "stereo_elements": op_stereo_elements,
    "stereoisomers": op_stereoisomers,
    "configurations": op_configurations,
    "conformers": op_conformers,
    "drawing_of": op_drawing_of,
    "orders_from_smiles": op_orders_from_smiles,
    "add_hydrogens": op_add_hydrogens,
}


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
    print(json.dumps({"event": "ready", "version": rdBase.rdkitVersion}), flush=True)
    for line in sys.stdin:
        line = line.strip()
        if line:
            print(json.dumps(answer(line)), flush=True)


if __name__ == "__main__":
    main()
