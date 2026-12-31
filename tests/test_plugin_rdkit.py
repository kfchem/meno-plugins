"""Tests for the RDKit plugin's worker (plugins/rdkit/worker.py).

The worker needs RDKit: these run in the plugin's own environment, installed
from its lock - in CI's job "plugins" on every push, and by hand with

    <the RDKit plugin's Python> -m unittest tests/test_plugin_rdkit.py

(The app's environment for it, under its data folder at uv/plugin-rdkit/venv,
will do.)
"""

import importlib.util
import math
import os
import pathlib
import sys
import time
import unittest
import unittest.mock

try:
    from rdkit import Chem
    from rdkit.Chem import rdDistGeom
except ImportError:  # (CI's Python)
    Chem = None

ROOT = pathlib.Path(__file__).resolve().parents[1]
WORKER = ROOT / "plugins/rdkit/worker.py"
#: What Meno holds each structure with metals these tests make to, by its connection table (`table_of`): Meno's own
#: answer (its lib/chem/metalHolds `metalHoldsOf`), written by Meno from the blocks these tests record into the file
#: MENO_RECORD_BLOCKS names - again whenever Meno's holds change.
METAL_HOLDS = ROOT / "tests/metal-holds.json"


def table_of(molblock):
    """A MOL block's connection table - its atoms, bonds and properties, in their order - with its header, its atoms'
    coordinates and its bonds' wedges left out: all Meno's holds are worked out from (lib/chem/metalHolds
    `holdsGraphOf`), and the same on every platform, where the coordinates RDKit lays a structure out at - and so the
    wedges it chooses - differ from one build to another."""
    lines = molblock.splitlines()[3:]
    if not lines:
        return ""
    if "V3000" not in lines[0]:
        n, m = int(lines[0][0:3]), int(lines[0][3:6])
        atoms = [line[30:] for line in lines[1 : 1 + n]]
        bonds = [line[:9] + line[12:] for line in lines[1 + n : 1 + n + m]]
        return "\n".join([lines[0], *atoms, *bonds, *lines[1 + n + m :]])
    out, block = [], ""
    for line in lines:
        if line.startswith("M  V30 BEGIN ") or line.startswith("M  V30 END "):
            block = line.split()[3] if line.startswith("M  V30 BEGIN ") else ""
        elif block == "ATOM" and line.startswith("M  V30 "):
            t = line.split()
            line = " ".join(t[:4] + t[7:])
        elif block == "BOND" and line.startswith("M  V30 "):
            line = " ".join(t for t in line.split() if not t.startswith("CFG="))
        out.append(line)
    return "\n".join(out)


def held(molblock):
    """A request's structure, its MOL block, with what Meno holds it to where it has metals (METAL_HOLDS) - found by its
    connection table (`table_of`). A structure with a metal bonded to anything that the file has no holds for fails the
    test that sends it, saying so: sent unheld, it would be embedded as the plugin alone would, and pass or fail for no
    reason of its own."""
    import json
    import os

    record = os.environ.get("MENO_RECORD_BLOCKS")
    if record:
        with open(record, "a", encoding="utf-8") as f:
            f.write(json.dumps(molblock) + "\n")
    if not hasattr(held, "known"):
        held.known = {table_of(c["molblock"]): c["holds"] for c in json.loads(METAL_HOLDS.read_text())} if METAL_HOLDS.exists() else {}
    holds = held.known.get(table_of(molblock))
    if holds is None and not record and metal_bonded(molblock):
        raise AssertionError(f"{METAL_HOLDS.name} has no holds for this structure with a metal: write it again from Meno")
    return {"molblock": molblock, **({"holds": holds} if holds else {})}


def metal_bonded(molblock):
    """Whether a MOL block has a d- or f-block metal bonded to anything: one Meno sends holds for."""
    mol = Chem.MolFromMolBlock(molblock, sanitize=False, removeHs=False)
    is_metal = lambda z: 21 <= z <= 30 or 39 <= z <= 48 or 57 <= z <= 80 or 89 <= z <= 112
    return mol is not None and any(is_metal(a.GetAtomicNum()) and a.GetDegree() > 0 for a in mol.GetAtoms())


@unittest.skipUnless(Chem, "RDKit is not installed here")
class HeldAsMenoSays(unittest.TestCase):
    """The holds these tests send are found by a structure's connection table alone (`table_of`), so that the same
    structure laid out at other coordinates - by another build of RDKit, on another platform - finds them; and a
    structure with a metal the file has none for fails, never sent unheld."""

    def test_finds_the_holds_of_a_structure_laid_out_elsewhere(self):
        import json
        cases = json.loads(METAL_HOLDS.read_text())
        self.assertEqual(len({table_of(c["molblock"]) for c in cases}), len(cases))
        for c in cases:
            # (its atoms' coordinates, and nothing else, moved in their last digits - as another build lays it out)
            lines = c["molblock"].splitlines()
            if "V3000" in lines[3]:
                inside = False
                for k, line in enumerate(lines):
                    if line.startswith("M  V30 BEGIN ATOM") or line.startswith("M  V30 END ATOM"):
                        inside = line.startswith("M  V30 BEGIN")
                    elif inside:
                        t = line.split(" ")
                        lines[k] = line.replace(f" {t[5]} {t[6]} ", f" {float(t[5]) + 0.0001:.4f} {float(t[6]) - 0.0001:.4f} ", 1)
            else:
                n, m = int(lines[3][0:3]), int(lines[3][3:6])
                for k in range(4, 4 + n):
                    x, y = float(lines[k][0:10]), float(lines[k][10:20])
                    lines[k] = f"{x + 0.0001:10.4f}{y - 0.0001:10.4f}" + lines[k][20:]
                # (and a wedge chosen on another bond, as one laid out elsewhere may be)
                for k in range(4 + n, 4 + n + m):
                    lines[k] = lines[k][:9] + ("  1" if lines[k][9:12] == "  0" else "  0") + lines[k][12:]
            moved = "\n".join(lines) + "\n"
            self.assertNotEqual(moved, c["molblock"])
            self.assertEqual(held(moved).get("holds"), c["holds"])

    def test_fails_a_structure_with_a_metal_it_has_no_holds_for(self):
        mol = Chem.MolFromSmiles("[Cu]C#N", sanitize=False)
        with self.assertRaisesRegex(AssertionError, "has no holds for this structure with a metal"):
            held(Chem.MolToMolBlock(mol))
        # (one with no metal, or a metal bonded to nothing: none to hold, none needed)
        self.assertNotIn("holds", held(Chem.MolToMolBlock(Chem.MolFromSmiles("CCO"))))
        self.assertNotIn("holds", held(Chem.MolToMolBlock(Chem.MolFromSmiles("[Cu+2]", sanitize=False))))


@unittest.skipUnless(Chem, "RDKit is not installed here")
class AddHydrogens(unittest.TestCase):
    """A molecule's hydrogens added, as many on each atom as the chemist chose."""

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("plugin_rdkit", WORKER)
        cls.worker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.worker)

    @staticmethod
    def block(atoms, bonds):
        rw = Chem.RWMol()
        conf = Chem.Conformer(len(atoms))
        for k, (el, charge, at) in enumerate(atoms):
            a = Chem.Atom(el)
            a.SetFormalCharge(charge)
            rw.AddAtom(a)
            conf.SetAtomPosition(k, at)
        for a1, a2, order in bonds:
            rw.AddBond(a1, a2, {1: Chem.BondType.SINGLE, 2: Chem.BondType.DOUBLE}[order])
        m = rw.GetMol()
        m.AddConformer(conf)
        return Chem.MolToMolBlock(m, kekulize=False)

    @staticmethod
    def hydrogens(block, n):
        m = Chem.MolFromMolBlock(block, sanitize=False, removeHs=False)
        return [sum(1 for x in m.GetAtomWithIdx(i).GetNeighbors() if x.GetSymbol() == "H") for i in range(n)]

    def test_an_amine_on_a_metal_gets_an_amines_hydrogens_where_they_are_given(self):
        # (zinc's bond to the nitrogen is the zinc's: NH2, as chosen - by valence alone, an amido's one)
        block = self.block([("Zn", 0, (0, 0, 0)), ("N", 0, (2.1, 0, 0)), ("C", 0, (3.5, 0.3, 0))], [(0, 1, 1), (1, 2, 1)])
        self.assertEqual(self.hydrogens(self.worker.op_add_hydrogens({"molblock": block, "hydrogens": [0, 2, 3]})["molblock"], 3), [0, 2, 3])
        self.assertEqual(self.hydrogens(self.worker.op_add_hydrogens({"molblock": block})["molblock"], 3), [0, 1, 3])

    def test_glycines_zwitterion_and_a_count_for_each_atom(self):
        block = self.block(
            [("N", 1, (0, 0, 0)), ("C", 0, (1.47, 0, 0)), ("C", 0, (2, 1.4, 0)), ("O", 0, (1.3, 2.4, 0)), ("O", -1, (3.3, 1.5, 0))],
            [(0, 1, 1), (1, 2, 1), (2, 3, 2), (2, 4, 1)],
        )
        self.assertEqual(self.hydrogens(self.worker.op_add_hydrogens({"molblock": block, "hydrogens": [3, 2, 0, 0, 0]})["molblock"], 5), [3, 2, 0, 0, 0])
        with self.assertRaises(ValueError):
            self.worker.op_add_hydrogens({"molblock": block, "hydrogens": [3, 2]})


@unittest.skipUnless(Chem, "RDKit is not installed here")
class FromSmiles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("plugin_rdkit", WORKER)
        cls.worker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.worker)

    def drawn(self, smiles):
        """What the MOL block a SMILES is drawn as reads back as."""
        block = self.worker.op_from_smiles({"smiles": smiles})["molblock"]
        return Chem.MolToSmiles(Chem.MolFromMolBlock(block))

    def test_keeps_a_trans_double_bond_in_a_ring_of_eight(self):
        # (CoordGen drew it cis: the block said (Z)-cyclooctene)
        given = "C1CC/C=C/CCC1"
        self.assertEqual(self.drawn(given), Chem.CanonSmiles(given))

    def test_keeps_what_coordgen_draws_well(self):
        for given in ["C1CCCC/C=C/CCC1", "C[C@H](N)C(=O)O", "C[S@@](=O)c1ccc(C)cc1", "C/C=C\\C=C\\C(=O)O"]:
            self.assertEqual(self.drawn(given), Chem.CanonSmiles(given), given)




@unittest.skipUnless(Chem, "RDKit is not installed here")
class ConfigurationBesideTheBlock(unittest.TestCase):
    """Every answer that carries a drawing carries its configuration beside it (`configuration_written`), by the
    block's own atom and bond numbers, so that Meno lays its drawing out from what was read, not from this layout's
    wedges (a ring of 36 or more is laid out here as a polygon, and a centre on it reads as stating nothing)."""

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("plugin_rdkit", WORKER)
        cls.worker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.worker)

    def given_back(self, block, configuration, reader=None):
        """The block read back with every mark of its own taken off, given the configuration that came beside it."""
        mol = (reader or Chem.MolFromMolBlock)(block)
        Chem.RemoveStereochemistry(mol)
        return Chem.MolToSmiles(self.worker.configured(mol, configuration))

    def test_a_smiles_drawn_comes_with_each_centre_and_double_bond_it_gives(self):
        ring = "C" * 33
        cases = {
            # (L-alanine written both ways, the H implicit; L-proline, a ring closure at its centre)
            "C[C@H](N)C(=O)O": (1, 0),
            "N[C@@H](C)C(=O)O": (1, 0),
            "OC(=O)[C@@H]1CCCN1": (1, 0),
            "F[C@](Cl)(Br)[H]": (1, 0),
            # (a methyl lactone of a ring of 36; an E and a Z double bond in a ring of 36)
            f"C[C@@H]1{ring}C(=O)O1": (1, 0),
            f"C1{'C' * 16}/C=C/{'C' * 16}C1": (0, 1),
            f"C1{'C' * 16}/C=C\\{'C' * 16}C1": (0, 1),
            "C/C=C\\C=C\\C(=O)O": (0, 2),
            "CC(C)O": (0, 0),
        }
        for smiles, (centres, doubles) in cases.items():
            got = self.worker.op_from_smiles({"smiles": smiles})
            c = got["configuration"]
            self.assertEqual((len(c["centres"]), len(c["doubles"])), (centres, doubles), smiles)
            self.assertEqual(self.given_back(got["molblock"], c), Chem.CanonSmiles(smiles), smiles)

    def test_is_given_back_as_the_molecule_it_was_read_from(self):
        # (`configured` and `configuration_written` each the other's inverse)
        for smiles in ["C[C@@H](O)[C@H](C)O", "C[C@H]1CC[C@@H](C)CC1", "C/C=C/[C@@H](C)Cl"]:
            mol = Chem.MolFromSmiles(smiles)
            bare = Chem.Mol(mol)
            Chem.RemoveStereochemistry(bare)
            again = self.worker.configured(bare, self.worker.configuration_written(mol))
            self.assertEqual(Chem.MolToSmiles(again), Chem.MolToSmiles(mol), smiles)

    def test_a_drawing_from_3d_comes_with_it(self):
        from rdkit.Chem import AllChem

        for smiles in ["C[C@H](N)C(=O)O", "C/C=C/CC"]:
            mol = Chem.AddHs(Chem.MolFromSmiles(smiles))
            self.assertEqual(AllChem.EmbedMolecule(mol, randomSeed=3), 0)
            got = self.worker.op_drawing_of({"molblock": Chem.MolToMolBlock(mol)})
            self.assertEqual(self.given_back(got["molblock"], got["configuration"]), Chem.CanonSmiles(smiles), smiles)

    def test_each_stereoisomer_drawn_comes_with_its_own(self):
        block = self.worker.op_from_smiles({"smiles": "CC(O)C(O)C"})["molblock"]
        got = self.worker.op_stereoisomers({"molblocks": [block], "most": 10, "drawings": True, "inThreeD": False, "open": {"atoms": [1, 3], "bonds": []}})
        self.assertEqual(len(got["isomers"]), 3)
        for one in got["isomers"]:
            self.assertEqual(self.given_back(one["molblock"], one["configuration"]), Chem.CanonSmiles(one["smiles"]))

    def test_an_adduct_written_as_drawn_keeps_its_numbers(self):
        # (an amine-BF3 adduct with a centre beside its N, drawn with its arrow: written back as drawn, `as_drawn`)
        mol = Chem.MolFromSmiles("CC[C@H](C)N(C)(C)->B(F)(F)F", sanitize=False)
        mol.UpdatePropertyCache(strict=False)
        Chem.FastFindRings(mol)
        Chem.AssignStereochemistry(mol, cleanIt=False, force=True)
        from rdkit.Chem import rdDepictor

        rdDepictor.Compute2DCoords(mol)
        got = self.worker.op_stereoisomers({"molblocks": [Chem.MolToV3KMolBlock(mol, kekulize=False)], "most": 10, "drawings": True, "inThreeD": False, "open": {"atoms": [], "bonds": []}})
        (one,) = got["isomers"]
        back = self.worker.read(one["molblock"])
        self.assertTrue(self.worker.held_dipolar(back))
        self.assertEqual(len(one["configuration"]["centres"]), 1)
        self.assertEqual(self.given_back(one["molblock"], one["configuration"], self.worker.read), one["smiles"])


@unittest.skipUnless(Chem, "RDKit is not installed here")
class SmilesNotRead(unittest.TestCase):
    """A SMILES that cannot be read: said so, and what RDKit made of it given as facts (`smiles_read`). Why, in words,
    is Meno's (src/lib/chem/smilesWhy, with its own tests)."""

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("plugin_rdkit", WORKER)
        cls.worker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.worker)

    def test_says_it_could_not_be_read_and_no_more(self):
        for smiles in ("C1CCCC", "C(C)(C)(C)(C)C", "SnCl4", "hello", "c1cccc1"):
            with self.assertRaises(ValueError) as caught:
                self.worker.op_from_smiles({"smiles": smiles})
            self.assertEqual(str(caught.exception), "This SMILES could not be read.")

    def test_leaves_what_reads_alone(self):
        for smiles in ("Sc1ccccc1", "CCCl", "c1ccccc1Br", "[Cl-].[Na+]", "C[Hg]C"):
            self.assertIn("molblock", self.worker.op_from_smiles({"smiles": smiles}))

    def test_gives_rdkits_problems_as_facts(self):
        read = lambda smiles: self.worker.op_smiles_read({"smiles": smiles})
        self.assertEqual(read("C(C)(C)(C)(C)C"), {"reads": False, "parsed": True, "problems": [
            {"kind": "AtomValenceException", "atom": 0, "symbol": "C", "charge": 0, "bonds": 5}]})
        self.assertEqual(read("C[O-](C)C")["problems"], [{"kind": "AtomValenceException", "atom": 1, "symbol": "O", "charge": -1, "bonds": 3}])
        self.assertEqual(read("c1cccc1")["problems"], [{"kind": "KekulizeException", "atoms": [0, 1, 2, 3, 4]}])
        self.assertEqual(read("Co")["problems"], [{"kind": "AtomKekulizeException", "atom": 1, "symbol": "O", "charge": 0, "bonds": 1}])
        # (one that reads, one that does not parse at all)
        self.assertEqual(read("Cl[Sn](Cl)(Cl)Cl"), {"reads": True, "parsed": True, "problems": []})
        self.assertEqual(read("C1CC("), {"reads": False, "parsed": False, "problems": []})
        # (and the words are not the plugin's: none of Meno's reasons is said here)
        self.assertFalse(hasattr(self.worker, "why_unreadable"))


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(Chem, "RDKit is not installed here")
class AWorkflowsSearch(unittest.TestCase):
    """A conformer search gives RDKit's own conformers: every one embedded and optimised, as RDKit made it, in the
    order it embedded them - none taken for another, laid over another, renumbered or ranked; each stereoisomer
    made itself, an enantiomer as much as any (a mirror image, where one is wanted, is Meno's to make)."""

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("plugin_rdkit", WORKER)
        cls.worker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.worker)

    def test_gives_rdkits_own_conformers_frame_for_frame(self):
        # (the known answer, RDKit's own: ETKDG v3 at the worker's seed, MMFF94 optimisation - all at once, then each on
        #  to the worker's tolerances - in the order embedded)
        from rdkit.Chem import rdForceFieldHelpers
        mol = Chem.MolFromSmiles("C[C@H](O)CC")
        made = self.worker.conformers(mol, count=12)
        raw = Chem.AddHs(mol)
        params = rdDistGeom.ETKDGv3()
        params.randomSeed = self.worker.SEED
        params.pruneRmsThresh = -1.0
        params.numThreads = 0
        ids = list(rdDistGeom.EmbedMultipleConfs(raw, numConfs=12, params=params))
        rdForceFieldHelpers.MMFFOptimizeMoleculeConfs(raw, numThreads=0, maxIters=self.worker.STEPS, mmffVariant="MMFF94")
        props = rdForceFieldHelpers.MMFFGetMoleculeProperties(raw)
        energy = {}
        for cid in ids:
            ff = rdForceFieldHelpers.MMFFGetMoleculeForceField(raw, props, confId=cid)
            ff.Minimize(maxIts=self.worker.STEPS, forceTol=1e-6, energyTol=1e-12)
            energy[cid] = ff.CalcEnergy()
        self.assertEqual(made["frames"], [[round(v, 4) for p in raw.GetConformer(c).GetPositions() for v in p] for c in ids])
        for got, cid in zip(made["energies"], ids):
            self.assertAlmostEqual(got, energy[cid] / self.worker.KCAL_PER_HARTREE, places=9)
        rows = {r["label"]: r["text"] for r in made["how"]}
        self.assertEqual(rows["Kept"], "12 of 12 embedded (12 sought)")
        self.assertEqual(rows["Optimised"], "MMFF94, at most 2000 steps and 2000 more to a gradient of 1e-06")

    def test_optimises_each_conformer_as_far_as_its_tolerances_so_that_optimising_again_moves_none(self):
        # (MMFF94 on to a gradient of 1e-6: optimised again to the same, no atom of any conformer moves 1e-4 A - where RDKit's
        #  own stopping point, 1e-4, leaves some to move on)
        from rdkit.Chem import rdForceFieldHelpers
        self.assertEqual((self.worker.FORCE_TOL, self.worker.ENERGY_TOL), (1e-6, 1e-12))
        mol = Chem.AddHs(Chem.MolFromSmiles("COc1ccc(COC(C)C(C)CC)cc1"))
        params = rdDistGeom.ETKDGv3()
        params.randomSeed = self.worker.SEED
        params.pruneRmsThresh = -1.0
        ids = list(rdDistGeom.EmbedMultipleConfs(mol, numConfs=8, params=params))
        loose = Chem.Mol(mol)
        rdForceFieldHelpers.MMFFOptimizeMoleculeConfs(loose, numThreads=0, maxIters=self.worker.STEPS)
        done = self.worker.mmff_tight(mol, ids, "MMFF94", self.worker.STEPS, 2)
        self.assertEqual([more for more, _ in done], [0] * len(ids))

        def moved_on(m, cid):
            props = rdForceFieldHelpers.MMFFGetMoleculeProperties(m)
            before = m.GetConformer(cid).GetPositions()
            # (a copy, kept while its force field works on its places: the force field holds none of its own)
            copy = Chem.Mol(m)
            ff = rdForceFieldHelpers.MMFFGetMoleculeForceField(copy, props, confId=cid)
            ff.Minimize(maxIts=self.worker.STEPS, forceTol=1e-6, energyTol=1e-12)
            after = ff.Positions()
            return max(abs(after[k] - before.flat[k]) for k in range(len(after)))

        self.assertLess(max(moved_on(mol, cid) for cid in ids), 1e-4)
        self.assertGreater(max(moved_on(loose, cid) for cid in ids), 1e-4)

    def test_makes_each_enantiomer_itself_whatever_else_it_is_sent(self):
        # (butan-2-ol's two enantiomers: what the page once sent to have one made as the other's mirror image, in the
        #  request or in its options, changes nothing - and never reaches the options)
        for smiles in ("C[C@@H](O)CC", "C[C@H](O)CC"):
            mb = self.worker.op_from_smiles({"smiles": smiles})["molblock"]
            plain = self.worker.op_conformers({"molblock": mb, "count": 4})
            self.assertEqual(self.worker.op_conformers({"molblock": mb, "count": 4, "onPage": True}), plain)
            self.assertEqual(self.worker.op_conformers({"molblock": mb, "count": 4, "options": {"onPage": True, "page": True}}), plain)
        self.assertNotIn("page", self.worker.options_of({"options": {"onPage": True, "page": True}}))
        self.assertFalse(hasattr(self.worker, "mirror_of"))

    def test_says_when_it_embedded_from_random_coordinates(self):
        rows = lambda e: {r["label"]: r["text"] for r in e["how"]}
        self.assertEqual(rows(self.worker.conformers(Chem.MolFromSmiles("CCCC"), count=4))["Embedded"], "ETKDG v3")
        # (an eta complex is embedded from random coordinates, its star at no fixed place)
        fe = self.worker.op_conformers({**held(EtaBound.ferrocene()), "count": 4})["isomers"][0]
        self.assertEqual(rows(fe)["Embedded"], "ETKDG v3, from random coordinates")


@unittest.skipUnless(Chem, "RDKit is not installed here")
class Metals(unittest.TestCase):
    """A metal's bonds come out at their lengths, and its shape as UFF has it - or, where UFF has no type for it, as
    a lighter metal of its group shapes it, with no energies; never pushed off, as UFF with no terms for it did."""

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("plugin_rdkit", WORKER)
        cls.worker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.worker)

    def made(self, smiles, count=10):
        return self.worker.op_conformers({**held(self.worker.op_from_smiles({"smiles": smiles})["molblock"]), "count": count})["isomers"][0]

    def lengths_and_angles(self, entry, frame, symbol):
        import math
        import numpy as np
        P = np.array(entry["frames"][frame]).reshape(-1, 3)
        m = next(i for i, a in enumerate(entry["atoms"]) if a["el"] == symbol)
        near = {b["a2"] if b["a1"] == m else b["a1"]: b for b in entry["bonds"] if m in (b["a1"], b["a2"])}
        lengths = {j: float(np.linalg.norm(P[j] - P[m])) for j in near}
        ids = sorted(near)
        angles = sorted(
            math.degrees(math.acos(max(-1.0, min(1.0, float(np.dot(P[i] - P[m], P[j] - P[m]) / lengths[i] / lengths[j])))))
            for x, i in enumerate(ids) for j in ids[x + 1:]
        )
        return {entry["atoms"][j]["el"]: round(d, 2) for j, d in lengths.items()}, angles, lengths

    def test_closes_a_palladacycle_through_the_metal(self):
        # (the maintainer's: a ring of fifteen closed through Pd - UFF without a type for Pd put it 8 to 25 A away)
        entry = self.made("C1CCCCCCCCCCCC(C)C[Pd]1")
        for f in range(len(entry["frames"])):
            _, angles, lengths = self.lengths_and_angles(entry, f, "Pd")
            for d in lengths.values():
                self.assertAlmostEqual(d, 2.08, delta=0.1)
        self.assertEqual(entry["field"], "UFF")
        self.assertTrue(entry["energies"])

    def test_makes_a_square_planar_palladium(self):
        # (its lowest: the conformers come in the order embedded)
        entry = self.made("Cl[Pd](Cl)(P(C)(C)C)P(C)(C)C")
        lowest = min(range(len(entry["frames"])), key=lambda k: entry["energies"][k])
        lengths, angles, _ = self.lengths_and_angles(entry, lowest, "Pd")
        self.assertAlmostEqual(lengths["Cl"], 2.32, delta=0.06)
        self.assertAlmostEqual(lengths["P"], 2.41, delta=0.06)
        self.assertGreater(angles[-1], 165)
        self.assertGreater(angles[-2], 165)
        self.assertTrue(all(80 < a < 100 for a in angles[:4]), angles)

    def test_makes_an_octahedral_iron(self):
        entry = self.made("Cl[Fe-3](Cl)(Cl)(Cl)(Cl)Cl", count=3)
        _, angles, _ = self.lengths_and_angles(entry, 0, "Fe")
        self.assertTrue(all(85 < a < 95 for a in angles[:12]), angles)
        self.assertTrue(all(a > 170 for a in angles[12:]), angles)

    def test_shapes_a_ruthenium_carbene_with_iron_standing_in_and_gives_no_energies(self):
        # (a Grubbs-type catalyst: UFF has no type RDKit can give Ru - it stopped on a missing parameter)
        entry = self.made("Cl[Ru](Cl)(=Cc1ccccc1)(P(C)(C)C)P(C)(C)C", count=5)
        self.assertNotIn("energies", entry)
        lengths, angles, _ = self.lengths_and_angles(entry, 0, "Ru")
        self.assertAlmostEqual(lengths["Cl"], 2.24, delta=0.08)
        self.assertAlmostEqual(lengths["P"], 2.36, delta=0.1)
        self.assertGreater(angles[-1], 160)
        rows = {r["label"]: r["text"] for r in entry["how"]}
        self.assertIn("Fe standing in for Ru", rows["Optimised"])
        self.assertIn("no parameters for Ru", rows["Energies"])

    def test_says_where_nothing_could_be_optimised(self):
        # (osmium with eight bonds: no geometry of UFF's fits it, so none stands in)
        mol = Chem.MolFromSmiles("Cl[Os](Cl)(Cl)(Cl)(Cl)(Cl)(Cl)Cl")
        if mol is None:
            self.skipTest("RDKit read no eight-bonded osmium here")
        entry = self.worker.conformers(mol, count=2)
        self.assertNotIn("energies", entry)
        rows = {r["label"]: r["text"] for r in entry["how"]}
        self.assertTrue(rows["Optimised"].startswith("not: no force field here has parameters for Os"), rows)


@unittest.skipUnless(Chem, "RDKit is not installed here")
class RingChairs(unittest.TestCase):
    """A ring's two chairs are both conformers of it: pruning while embedding, on coordinates no force field had
    touched yet, kept whichever chair came first and threw the other away."""

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("plugin_rdkit", WORKER)
        cls.worker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.worker)

    def chairs(self, smiles):
        """Each conformer of `smiles` as (kcal/mol above the lowest, how far its substituent leans off the ring's
        normal): a chair's axial bond lies along the normal, its equatorial bond across it. Of a cyclohexane
        with one substituent on it, whatever that substituent is."""
        import numpy as np
        mb = self.worker.op_from_smiles({"smiles": smiles})["molblock"]
        # (as many as Meno sends a ring that can flip: lib/chem/conformersSought)
        entry = self.worker.op_conformers({**held(mb), "count": 200})["isomers"][0]
        els = [a["el"] for a in entry["atoms"]]
        nbr, single = {}, {}
        for b in entry["bonds"]:
            nbr.setdefault(b["a1"], []).append(b["a2"])
            nbr.setdefault(b["a2"], []).append(b["a1"])
            if b["order"] == 1:
                single.setdefault(b["a1"], []).append(b["a2"])
                single.setdefault(b["a2"], []).append(b["a1"])

        def walk(at, path):
            """Six carbons joined by single bonds, back where it began: the saturated ring, not a benzene."""
            if len(path) == 6:
                return path if path[0] in single.get(at, []) else None
            for n in single.get(at, []):
                if els[n] == "C" and n not in path:
                    got = walk(n, path + [n])
                    if got:
                        return got
            return None

        ring = next(filter(None, (walk(i, [i]) for i, el in enumerate(els) if el == "C")), None)
        self.assertEqual(len(ring or []), 6, smiles)
        # (the ring carbon that carries the substituent, and the substituent's first atom)
        c1, sub = next((i, n) for i in ring for n in nbr[i] if els[n] != "H" and n not in ring)
        lowest = min(entry["energies"])
        out = []
        for k, frame in enumerate(entry["frames"]):
            P = np.array(frame).reshape(-1, 3)
            R = P[ring]
            normal = np.linalg.svd(R - R.mean(axis=0))[2][2]
            v = P[sub] - P[c1]
            out.append(((entry["energies"][k] - lowest) * 627.5094740631, abs(float(v @ normal)) / float(np.linalg.norm(v))))
        return out

    def test_gives_both_chairs_of_methoxycyclohexane_the_equatorial_one_lowest(self):
        # (the axial chair is a real minimum about half a kcal/mol above the equatorial one: a set without it is
        # wrong for anyone reasoning about a ring's substituents)
        chairs = [(kcal, cos) for kcal, cos in self.chairs("COC1CCCCC1") if kcal < 3.0]
        axial = [kcal for kcal, cos in chairs if cos > 0.6]
        equatorial = [kcal for kcal, cos in chairs if cos < 0.5]
        self.assertTrue(equatorial, chairs)
        self.assertTrue(axial, chairs)
        # (the equatorial chair is the lowest, and the axial one is near it, not a ring flip away in energy)
        self.assertEqual(min(equatorial), 0.0)
        self.assertLess(min(axial), 2.0)

    def test_gives_both_chairs_of_phenylcyclohexane_whose_axial_one_is_rarely_embedded(self):
        # (an embedding falls into phenylcyclohexane's axial chair about once in twenty-five tries - measured over
        # 8000 embeddings, 4.3% - so thirty tries missed it altogether: it is the molecule that says how many are
        # needed of a ring that can flip, not a fixed number)
        chairs = self.chairs("c1ccccc1C1CCCCC1")
        axial = [kcal for kcal, cos in chairs if cos > 0.6]
        equatorial = [kcal for kcal, cos in chairs if cos < 0.5]
        self.assertTrue(equatorial, chairs)
        self.assertTrue(axial, chairs)
        self.assertEqual(min(equatorial), 0.0)
        # (the axial chair of a phenyl is some 3 kcal/mol up, and a real minimum: in a set of its conformers)
        self.assertLess(min(axial), 4.0)


@unittest.skipUnless(Chem, "RDKit is not installed here")
class StructureFacts(unittest.TestCase):
    """What RDKit makes of a structure drawn, as facts for Meno's *Check structures* to decide on: each atom's element,
    atomic number, charge, valence and the most it could be, unpaired electrons and part; what it could not make
    sense of; nothing judged."""

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("plugin_rdkit", WORKER)
        cls.worker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.worker)

    def facts(self, *smiles):
        blocks = []
        for s in smiles:
            m = Chem.MolFromSmiles(s) or Chem.MolFromSmiles(s, sanitize=False)
            m.UpdatePropertyCache(strict=False)
            blocks.append(Chem.MolToV3KMolBlock(m, kekulize=False))
        return self.worker.op_structure_facts({"structures": [{"molblocks": blocks}]})["structures"][0]

    def test_gives_each_atom_as_rdkit_makes_it(self):
        salt = self.facts("CC(=O)[O-]", "[Na+]")
        self.assertEqual([(a["el"], a["z"], a["charge"], a["part"]) for a in salt["atoms"]], [("C", 6, 0, 0), ("C", 6, 0, 0), ("O", 8, 0, 0), ("O", 8, -1, 0), ("Na", 11, 1, 1)])
        self.assertEqual([a["radicals"] for a in self.facts("[CH3]")["atoms"]], [1])
        five = self.facts("C(C)(C)(C)(C)C")["atoms"][0]
        self.assertEqual((five["valence"], five["most"]), (5, 4))

    def test_says_what_it_could_not_make_sense_of_and_what_it_could_not_read(self):
        self.assertEqual(self.facts("c1cccc1")["problem"], "SANITIZE_KEKULIZE")
        self.assertNotIn("problem", self.facts("c1ccccc1"))
        self.assertEqual(self.worker.op_structure_facts({"structures": [{"molblocks": ["not a block"]}]})["structures"], [{"read": False}])

    def test_is_asked_and_judges_nothing_itself(self):
        # (Check structures is Meno's: the plugin fills no such step, and answers the facts)
        import json
        manifest = json.loads((WORKER.parent / "manifest.json").read_text(encoding="utf-8"))
        self.assertFalse(any("check-structures" in s["kinds"] for s in manifest["steps"]))
        self.assertNotIn("check-structures", self.worker.STRUCTURE_STEPS)


@unittest.skipUnless(Chem, "RDKit is not installed here")
class FreeOfItsRules(unittest.TestCase):
    """A search asked for a share of its tries `free` leaves out no form that ETKDG v3's own rules for torsions keep from
    being made: an amide's cis, an ester's E, an acid's anti, a diene's gauche. Known by geometry - the torsion each conformer made has about
    the bond, 0 or 180 where the two forms are flat - and by the force field's own minima, worked out here: the
    molecule set at that form by hand and optimised. Not asked, a search is as it was."""

    #: Each a molecule, the four atoms of the bond (a SMARTS), the torsion its rules hold it at and the one they leave
    #: out, in degrees, each within 20 (either way round).
    HELD = (
        ("CC(=O)NC", "[CH3]C(=O)N[CH3]", (0, 1, 3, 4), 180, 0),  # (N-methylacetamide: C-C(=O)-N-C)
        ("CC(=O)OC", "[CH3]C(=O)O[CH3]", (0, 1, 3, 4), 180, 0),  # (methyl acetate: Z, then E)
        ("CC(=O)O", "[CH3]C(=O)O[#1]", (0, 1, 3, 4), 180, 0),  # (acetic acid: syn, then anti)
        ("C=CC=C", "C=CC=C", (0, 1, 2, 3), 180, 45),  # (butadiene: s-trans, then gauche)
    )

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("plugin_rdkit", WORKER)
        cls.worker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.worker)

    def made(self, smiles, **asked):
        """What the role answers for a molecule, asked so."""
        [iso] = self.worker.op_conformers({"molblock": self.worker.op_from_smiles({"smiles": smiles})["molblock"], **asked})["isomers"]
        return iso

    @staticmethod
    def torsions(iso, smarts, four):
        """The torsion of each conformer made about the bond `smarts` finds, `four` of its atoms, from 0 to 180."""
        rw = Chem.RWMol()
        for a in iso["atoms"]:
            rw.AddAtom(Chem.Atom(a["el"]))
        for b in iso["bonds"]:
            rw.AddBond(b["a1"], b["a2"], {1: Chem.BondType.SINGLE, 2: Chem.BondType.DOUBLE}[b["order"]])
        mol = rw.GetMol()
        Chem.SanitizeMol(mol)
        found = mol.GetSubstructMatch(Chem.MolFromSmarts(smarts))
        assert found, smarts
        return [abs(FreeOfItsRules.torsion(f, *(found[i] for i in four))) for f in iso["frames"]]

    @staticmethod
    def torsion(frame, a, b, c, d):
        p = [frame[3 * i : 3 * i + 3] for i in (a, b, c, d)]
        sub = lambda u, v: [x - y for x, y in zip(u, v)]
        cross = lambda u, v: [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]]
        dot = lambda u, v: sum(x * y for x, y in zip(u, v))
        ab, bc, cd = sub(p[1], p[0]), sub(p[2], p[1]), sub(p[3], p[2])
        m, n = cross(ab, bc), cross(bc, cd)
        return math.degrees(math.atan2(dot(cross(m, n), bc) / math.sqrt(dot(bc, bc)), dot(m, n)))

    def test_gives_the_form_its_rules_leave_out_beside_the_one_they_hold(self):
        for smiles, smarts, four, held_at, left_out in self.HELD:
            as_it_was = self.torsions(self.made(smiles, count=60), smarts, four)
            self.assertTrue(all(abs(t - held_at) < 20 for t in as_it_was), (smiles, as_it_was))
            free = self.made(smiles, count=60, free=1)
            at = self.torsions(free, smarts, four)
            self.assertTrue(all(min(abs(t - held_at), abs(t - left_out)) < 20 for t in at), (smiles, at))
            self.assertGreater(sum(abs(t - held_at) < 20 for t in at), 5, smiles)
            self.assertGreater(sum(abs(t - left_out) < 20 for t in at), 5, smiles)
            # (of half so many free, half are, after the others - which are those the rules make)
            half = self.torsions(self.made(smiles, count=60, free=0.5), smarts, four)
            self.assertEqual((half[:30], half[30:]), (as_it_was[:30], at[:30]))
            # (no geometry is imposed: each form at the energy of the force field's own minimum there - the molecule set at
            #  that torsion by hand, let go and optimised)
            for form in (held_at, left_out):
                lowest = min(e for e, t in zip(free["energies"], at) if abs(t - form) < 20) * self.worker.KCAL_PER_HARTREE
                self.assertAlmostEqual(lowest, self.minimum(smiles, smarts, four, form), places=4, msg=f"{smiles} at {form}")

    @staticmethod
    def set_at(smiles, smarts, four, at):
        """A molecule set at a torsion by hand: turned about that bond, no more."""
        from rdkit.Chem import rdMolTransforms
        mol = Chem.AddHs(Chem.MolFromSmiles(smiles))
        rdDistGeom.EmbedMolecule(mol, randomSeed=1)
        found = mol.GetSubstructMatch(Chem.MolFromSmarts(smarts))
        rdMolTransforms.SetDihedralDeg(mol.GetConformer(), *(found[i] for i in four), float(at))
        return mol

    @staticmethod
    def minimum(smiles, smarts, four, at):
        """MMFF94's minimum from a molecule set at a torsion by hand, nothing held; in kcal/mol."""
        from rdkit.Chem import rdForceFieldHelpers
        mol = FreeOfItsRules.set_at(smiles, smarts, four, at)
        ff = rdForceFieldHelpers.MMFFGetMoleculeForceField(mol, rdForceFieldHelpers.MMFFGetMoleculeProperties(mol))
        ff.Minimize(maxIts=5000, forceTol=1e-6, energyTol=1e-12)
        return ff.CalcEnergy()

    def test_gives_a_lactam_of_nine_its_cis_amide_the_lowest_it_has(self):
        # (its ring torsion C-C(=O)-N-C: held near 180 by the generator's rule for larger rings, near 0 where the ring lies
        #  best - and lower, by the force field's own energies, than any the rule lets it make)
        ring, smarts, four = "O=C1CCCCCCCN1", "[CH2]C(=O)N[CH2]", (0, 1, 3, 4)
        as_it_was, free = self.made(ring, count=200), self.made(ring, count=200, free=1)
        self.assertTrue(all(t > 90 for t in self.torsions(as_it_was, smarts, four)))
        at = self.torsions(free, smarts, four)
        self.assertTrue(any(t < 40 for t in at) and any(t > 140 for t in at))
        lowest = min(range(len(at)), key=lambda k: free["energies"][k])
        self.assertLess(at[lowest], 40)
        self.assertLess(free["energies"][lowest], min(as_it_was["energies"]) - 1e-4)

    def test_a_lactam_of_nine_keeps_the_forms_its_rules_make_beside_them(self):
        # (free alone, a ring's trans amide is made in few of its shapes: with half the tries held as before, both are there)
        ring, smarts, four = "O=C1CCCCCCCN1", "[CH2]C(=O)N[CH2]", (0, 1, 3, 4)
        ruled, both = self.made(ring, count=100), self.made(ring, count=200, free=0.5)
        self.assertEqual(both["frames"][:100], ruled["frames"])
        self.assertTrue(any(t < 40 for t in self.torsions(both, smarts, four)))

    def test_unsaid_or_none_is_as_it_was(self):
        self.assertEqual(self.worker.options_of({"count": 5})["free"], 0)
        plain = self.made("CC(=O)NC", count=8)
        self.assertEqual(self.made("CC(=O)NC", count=8, free=0), plain)
        # (none of the role's options: Meno sends it beside them)
        self.assertEqual(self.made("CC(=O)NC", count=8, options={"free": 1}), plain)
        self.assertEqual({r["label"]: r["text"] for r in plain["how"]}["Embedded"], "ETKDG v3")
        self.assertEqual(plain["method"], "ETKDG v3 + MMFF94")

    def test_takes_a_share_from_none_to_all_and_says_it(self):
        for share, loose, row, method in (
            (0.5, 2, "ETKDG v3; 50% of the tries KDG, amides cis or trans", "ETKDG v3 and KDG + MMFF94"),
            (0.29, 1, "ETKDG v3; 29% of the tries KDG, amides cis or trans", "ETKDG v3 and KDG + MMFF94"),
            (1, 5, "KDG, amides cis or trans", "KDG + MMFF94"),
        ):
            iso = self.made("CC(=O)NC", count=5, free=share)
            self.assertEqual(({r["label"]: r["text"] for r in iso["how"]}["Embedded"], iso["method"]), (row, method))
            # (as many as the share is of the tries, no more than it; the odd one the rules')
            self.assertEqual(iso["frames"][: 5 - loose], self.made("CC(=O)NC", count=5)["frames"][: 5 - loose])
            self.assertEqual(iso["frames"][5 - loose :], self.made("CC(=O)NC", count=5, free=1)["frames"][:loose])
        for no in (True, "half", -0.1, 1.5, float("nan")):
            with self.assertRaisesRegex(ValueError, "from 0 to 1"):
                self.made("CC(=O)NC", count=5, free=no)

    #: Rings of eight and nine as drawn: the regular ring, whose double bond (its first two atoms') reads cis, and the
    #: same with one end of it moved to the other side of the bond, which reads trans.
    RINGS = (
        (8, ((0.75, -1.81), (-0.75, -1.81), (-1.81, -0.75), (-1.81, 0.75), (-0.75, 1.81), (0.75, 1.81), (1.81, 0.75), (1.81, -0.75)), (-1.81, -2.87)),
        (9, ((0.75, -2.06), (-0.75, -2.06), (-1.9, -1.1), (-2.16, 0.38), (-1.41, 1.68), (0.0, 2.19), (1.41, 1.68), (2.16, 0.38), (1.9, -1.1)), (-1.9, -3.02)),
    )

    def test_a_ring_of_eight_or_nine_is_made_trans_or_cis_as_it_is_drawn(self):
        # (trans-cyclooctene and cis-cyclooctene are two compounds: each conformer made of one is it, never the other,
        #  whatever share is free - the ring's own torsion about its C=C near 0 in the one, over 90 in the other)
        for n, regular, moved in self.RINGS:
            for trans in (False, True):
                at = [*regular[:2], moved if trans else regular[2], *regular[3:]]
                block = drawn([("C", x, y) for x, y in at], [(i, (i + 1) % n, 2 if i == 0 else 1) for i in range(n)])
                for free in (0, 0.5, 1):
                    [iso] = self.worker.op_conformers({"molblock": block, "count": 20, "free": free})["isomers"]
                    self.assertEqual(iso["cip"]["bonds"], {"0": "E" if trans else "Z"}, (n, trans, free))
                    t = [abs(self.torsion(f, n - 1, 0, 1, 2)) for f in iso["frames"]]
                    self.assertTrue(t and all(v > 90 if trans else v < 20 for v in t), (n, trans, free, t))

    def test_is_rdkits_kdg_with_its_amides_let_go_and_says_so(self):
        # (the known answer, RDKit's own: what its rows name, made here from its own KDG)
        free = self.made("CC(=O)OCC#CC(=O)Nc1ccccc1", count=8, free=1)
        self.assertEqual({r["label"]: r["text"] for r in free["how"]}["Embedded"], "KDG, amides cis or trans")
        self.assertEqual(free["method"], "KDG + MMFF94")
        mol = Chem.AddHs(self.worker.read(self.worker.op_from_smiles({"smiles": "CC(=O)OCC#CC(=O)Nc1ccccc1"})["molblock"]))
        own, asked = rdDistGeom.KDG(), rdDistGeom.ETKDGv3()
        own.forceTransAmides = own.useMacrocycle14config = False
        self.worker.free_of_rules(asked)
        places = []
        for params in (own, asked):
            params.randomSeed, params.pruneRmsThresh = self.worker.SEED, -1.0
            ids = list(rdDistGeom.EmbedMultipleConfs(mol, numConfs=8, params=params))
            places.append([mol.GetConformer(c).GetPositions().tolist() for c in ids])
        self.assertEqual(len(places[0]), 8)
        self.assertEqual(places[0], places[1])

    def test_a_search_that_holds_a_distance_is_free_too(self):
        # (bounds of its own, which RDKit makes apart from the embedding's rules: an amide's carbonyl C held from its N's
        #  methyl, as far as they are in either form)
        mol = Chem.AddHs(Chem.MolFromSmiles("CC(=O)NC"))
        rows = self.worker.restraint_rows([{"kind": "distance", "atoms": [1, 4], "value": 2.45, "strength": 100}], mol.GetNumAtoms())
        for free, both in ((0, False), (0.5, True), (1, True)):
            made = self.worker.conformers(mol, count=40, rows=rows, free=free)
            at = [abs(self.torsion(f, 0, 1, 3, 4)) for f in made["frames"]]
            self.assertTrue(any(t > 160 for t in at))
            self.assertEqual(any(t < 20 for t in at), both)

    def test_a_molecule_with_a_metal_is_free_too(self):
        # (bounds of its own again, as Meno holds its metal: an ester on a mercury compound, by hand)
        mol = Chem.AddHs(Chem.MolFromSmiles("C[Hg]CC(=O)OC"))
        holds = lambda: self.worker.holds_of({"holds": {"slack": 0.05, "bonds": [{"i": 0, "j": 1, "length": 2.1}, {"i": 1, "j": 2, "length": 2.1}]}})
        for free, both in ((0, False), (0.5, True), (1, True)):
            made = self.worker.conformers(mol, count=40, holds=holds(), free=free)
            at = [abs(self.torsion(f, 2, 3, 5, 6)) for f in made["frames"]]
            self.assertTrue(any(t > 160 for t in at))
            self.assertEqual(any(t < 20 for t in at), both)

    def test_a_workflows_search_is_free_where_meno_asks_so_of_each_molecule(self):
        import json, subprocess, sys, tempfile
        mol = Chem.AddHs(Chem.MolFromSmiles("CC(=O)NC"))
        rdDistGeom.EmbedMolecule(mol, randomSeed=1)
        xyz = mol.GetConformer().GetPositions()
        order = {Chem.BondType.SINGLE: 1, Chem.BondType.DOUBLE: 2}
        entry = {
            "atoms": [{"el": a.GetSymbol(), "x": float(p[0]), "y": float(p[1]), "z": float(p[2])} for a, p in zip(mol.GetAtoms(), xyz)],
            "bonds": [{"a1": b.GetBeginAtomIdx(), "a2": b.GetEndAtomIdx(), "order": order[b.GetBondType()]} for b in mol.GetBonds()],
            "count": 40,
        }
        jobs = self.worker.op_prepare({"step": "conformers", "entries": [entry, {**entry, "free": 0.5}], "options": {}})["jobs"]
        # (one not asked so is written as it was)
        self.assertEqual([json.loads(j["files"][0]["text"]).get("free") for j in jobs], [None, 0.5])
        for job, method, both in zip(jobs, ("ETKDG v3, MMFF94", "ETKDG v3 and KDG, MMFF94"), (False, True)):
            with tempfile.TemporaryDirectory() as here:
                pathlib.Path(here, "molecule.json").write_text(job["files"][0]["text"], encoding="utf-8")
                ran = subprocess.run([sys.executable, *job["args"]], cwd=here, capture_output=True, text=True)
                self.assertEqual(ran.returncode, 0, ran.stderr)
                wrote = pathlib.Path(here, "conformers.json").read_text(encoding="utf-8")
            [out] = self.worker.op_collect({"step": "conformers", "ended": "done", "entries": [entry], "files": {"conformers.json": wrote}})["outputs"]
            self.assertEqual(out["method"], method)
            self.assertEqual(any(abs(self.torsion(f, 0, 1, 3, 4)) < 20 for f in out["frames"]), both)


@unittest.skipUnless(Chem, "RDKit is not installed here")
class StartedFromGeometries(unittest.TestCase):
    """A search given geometries to start from (`starts`) embeds none: each is optimised as one embedded is, nothing of
    its shape held, and comes back in its place. Known by geometry and by the force field's own minima, worked out here."""

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("plugin_rdkit", WORKER)
        cls.worker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.worker)

    def molblock(self, smiles):
        return self.worker.op_from_smiles({"smiles": smiles})["molblock"]

    def made(self, smiles, starts, **asked):
        """What the role answers for a molecule started so - its metals held as Meno holds them."""
        [iso] = self.worker.op_conformers({**held(self.molblock(smiles)), "starts": starts, **asked})["isomers"]
        return iso

    @staticmethod
    def places(mol):
        return mol.GetConformer().GetPositions().flatten().tolist()

    @staticmethod
    def apart(a, b):
        """How far two geometries of the same atoms in the same order are apart, laid on each other: the RMSD, in A."""
        import numpy as np
        A, B = (np.array(f).reshape(-1, 3) for f in (a, b))
        A, B = A - A.mean(axis=0), B - B.mean(axis=0)
        u, _, v = np.linalg.svd(A.T @ B)
        turn = u @ np.diag([1, 1, np.sign(np.linalg.det(u @ v))]) @ v
        return float(np.sqrt(((A @ turn - B) ** 2).sum(axis=1).mean()))

    def test_brings_each_form_given_to_its_own_minimum_in_the_order_given(self):
        for smiles, smarts, four, one, other in FreeOfItsRules.HELD:
            forms = [other, one, other]
            iso = self.made(smiles, [self.places(FreeOfItsRules.set_at(smiles, smarts, four, t)) for t in forms])
            self.assertEqual(len(iso["frames"]), 3)
            for t, form, e in zip(FreeOfItsRules.torsions(iso, smarts, four), forms, iso["energies"]):
                self.assertLess(abs(t - form), 20, smiles)
                self.assertAlmostEqual(e * self.worker.KCAL_PER_HARTREE, FreeOfItsRules.minimum(smiles, smarts, four, form), places=4, msg=f"{smiles} at {form}")

    def test_lets_one_that_is_no_minimum_fall_to_the_one_it_leads_to(self):
        # (butane a little to each side of eclipsed, 120: gauche from the one, anti from the other - its torsion not held)
        butane = ("CCCC", "CCCC", (0, 1, 2, 3))
        iso = self.made("CCCC", [self.places(FreeOfItsRules.set_at(*butane, t)) for t in (105, 135)])
        gauche, anti = FreeOfItsRules.torsions(iso, "CCCC", (0, 1, 2, 3))
        self.assertAlmostEqual(gauche, 65, delta=5)
        self.assertAlmostEqual(anti, 180, delta=2)
        self.assertLess(iso["energies"][1], iso["energies"][0])

    def test_leaves_what_a_search_found_where_it_was(self):
        # (the same minimisation as the search's own: a conformer it found, given back, is the same conformer - within Meno's
        #  0.01 A - at the same energy; one with a metal too, its square of ligands held as the search held it)
        for smiles in ("COc1ccc(COC(C)C)cc1", "Cl[Pd](Cl)(P(C)(C)C)P(C)(C)C"):
            [found] = self.worker.op_conformers({**held(self.molblock(smiles)), "count": 10, "options": {"threads": 1}})["isomers"]
            again = self.made(smiles, found["frames"], options={"threads": 1})
            self.assertEqual([a["el"] for a in again["atoms"]], [a["el"] for a in found["atoms"]])
            self.assertEqual(again["bonds"], found["bonds"])
            self.assertEqual(len(again["frames"]), 10)
            # (those that reached a minimum: from a crowded start UFF's minimiser stops far above one, and goes on from there)
            down = [k for k, e in enumerate(found["energies"]) if e - min(found["energies"]) < 20 / self.worker.KCAL_PER_HARTREE]
            # (how many do is the machine's: of the complex's ten, more than four on a Mac and three on Linux; the lowest is always one)
            self.assertGreater(len(down), 1, smiles)
            for k in down:
                self.assertLess(self.apart(again["frames"][k], found["frames"][k]), 0.01, smiles)
                self.assertAlmostEqual(again["energies"][k], found["energies"][k], places=5)

    def test_says_they_were_given_and_embeds_none(self):
        from unittest import mock
        start = self.places(FreeOfItsRules.set_at(*FreeOfItsRules.HELD[0][:3], 0))
        with mock.patch.object(self.worker.rdDistGeom, "EmbedMultipleConfs", side_effect=AssertionError("embedded")):
            one = self.made("CC(=O)NC", [start])
            two = self.made("CC(=O)NC", [start, start], free=0.5, count=400)
        self.assertEqual((len(one["frames"]), len(two["frames"])), (1, 2))
        rows = [{r["label"]: r["text"] for r in iso["how"]} for iso in (one, two)]
        self.assertEqual([r["Started from"] for r in rows], ["the geometry given", "2 geometries given"])
        self.assertEqual([r["Kept"] for r in rows], ["1 of 1 given", "2 of 2 given"])
        for r in rows:
            self.assertNotIn("Embedded", r)
            self.assertNotIn("Random seed", r)
        self.assertEqual(one["method"], "geometries given + MMFF94")

    def test_refuses_what_is_no_geometry_of_it_saying_which(self):
        start = self.places(FreeOfItsRules.set_at(*FreeOfItsRules.HELD[0][:3], 0))
        for starts, why in (
            ([], "No geometry to start from"),
            ("frames", "No geometry to start from"),
            ([start, start[:-3]], "Geometry 2 .* 12 atoms"),
            ([start[:15]], "Geometry 1 .* hydrogens and all"),
            ([start, [None, *start[1:]]], "Geometry 2 .* no number"),
            ([[float("nan"), *start[1:]]], "Geometry 1 .* no number"),
            ([[True, *start[1:]]], "Geometry 1 .* no number"),
            ([start] * (self.worker.MOST_CONFORMERS + 1), "At most 5000"),
        ):
            with self.assertRaisesRegex(ValueError, why):
                self.made("CC(=O)NC", starts)
        # (those of one stereoisomer: of 2-butanol's two, each asked by itself)
        block = self.molblock("CCC(C)O")
        with self.assertRaisesRegex(ValueError, "each stereoisomer by itself"):
            self.worker.op_conformers({"molblock": block, "starts": [start], "isomers": [{"atoms": [{"at": 2}]}, {"atoms": [{"at": 2}]}]})

    def test_refuses_the_geometry_of_another_stereoisomer_saying_which(self):
        # (the two forms of a centre, a double bond in no ring and in a ring of eight, and an axis, each made by a search
        #  of its own: each form's geometries are taken for it, and none of the other's - drawn open, it takes both)
        of = lambda block, **asked: self.worker.op_conformers({"molblock": block, **asked})["isomers"][0]
        for one, other, left_open in (
            ("C[C@H](O)CC", "C[C@@H](O)CC", "CC(O)CC"),
            ("C[S@](=O)CC", "C[S@@](=O)CC", "CS(=O)CC"),
            ("C/C=C/C", "C/C=C\\C", "CC=CC"),
            ("C1CCC/C=C/CC1", "C1CCC/C=C\\CC1", None),
        ):
            blocks = [self.molblock(s) for s in (one, other)]
            frames = [of(b, count=3)["frames"] for b in blocks]
            self.assertEqual([len(of(b, starts=f)["frames"]) for b, f in zip(blocks, frames)], [3, 3], one)
            for b, own, not_its in ((blocks[0], *frames), (blocks[1], *frames[::-1])):
                with self.assertRaisesRegex(ValueError, "Geometry 2 .* another stereoisomer", msg=one):
                    of(b, starts=[own[0], not_its[0]])
            if left_open:
                self.assertEqual(len(of(self.molblock(left_open), starts=[f[0] for f in frames])["frames"]), 2, one)
        block, axis = biaryl(0), {"atoms": [0, 6], "refs": [1, 7]}
        senses = [[{**axis, "sense": s}] for s in (1, -1)]
        frames = [of(block, axes=x, count=3)["frames"] for x in senses]
        for x, own, not_its in ((senses[0], *frames), (senses[1], *frames[::-1])):
            self.assertEqual(len(of(block, axes=x, starts=own)["frames"]), 3)
            with self.assertRaisesRegex(ValueError, "Geometry 1 .* another stereoisomer"):
                of(block, axes=x, starts=not_its)

    def test_holds_what_the_search_holds(self):
        # (a distance restrained while each is optimised, as in a search embedded: butane's ends, held apart from anti)
        mol = FreeOfItsRules.set_at("CCCC", "CCCC", (0, 1, 2, 3), 180)
        rows = self.worker.restraint_rows([{"kind": "distance", "atoms": [0, 3], "value": 3.2, "strength": 1000}], mol.GetNumAtoms())
        made = self.worker.conformers(mol, rows=rows, starts=[self.places(mol)])
        ends = [made["frames"][0][3 * i : 3 * i + 3] for i in (0, 3)]
        self.assertAlmostEqual(math.dist(*ends), 3.2, delta=0.05)

    def test_a_workflows_search_starts_from_them_too(self):
        import json, subprocess, sys, tempfile
        four, smarts = (0, 1, 3, 4), "[CH3]C(=O)N[CH3]"
        cis, trans = (FreeOfItsRules.set_at("CC(=O)NC", smarts, four, t) for t in (0, 180))
        order = {Chem.BondType.SINGLE: 1, Chem.BondType.DOUBLE: 2}
        entry = {
            "atoms": [{"el": a.GetSymbol(), "x": float(p[0]), "y": float(p[1]), "z": float(p[2])} for a, p in zip(trans.GetAtoms(), trans.GetConformer().GetPositions())],
            "bonds": [{"a1": b.GetBeginAtomIdx(), "a2": b.GetEndAtomIdx(), "order": order[b.GetBondType()]} for b in trans.GetBonds()],
            "starts": [self.places(cis), self.places(trans)],
        }
        [job] = self.worker.op_prepare({"step": "conformers", "entries": [entry], "options": {}})["jobs"]
        with tempfile.TemporaryDirectory() as here:
            pathlib.Path(here, "molecule.json").write_text(job["files"][0]["text"], encoding="utf-8")
            ran = subprocess.run([sys.executable, *job["args"]], cwd=here, capture_output=True, text=True)
            self.assertEqual(ran.returncode, 0, ran.stderr)
            wrote = pathlib.Path(here, "conformers.json").read_text(encoding="utf-8")
        [out] = self.worker.op_collect({"step": "conformers", "ended": "done", "entries": [entry], "files": {"conformers.json": wrote}})["outputs"]
        self.assertEqual(out["method"], "geometries given, MMFF94")
        at = [abs(FreeOfItsRules.torsion(f, 0, 1, 3, 4)) for f in out["frames"]]
        self.assertEqual(len(at), 2)
        self.assertLess(at[0], 20)
        self.assertGreater(at[1], 160)


@unittest.skipUnless(Chem, "RDKit is not installed here")
class NoOtherStereoisomer(unittest.TestCase):
    """What a search gives back is the stereoisomer asked for, every one: known by geometry - the torsion about its double
    bond, by hand from the coordinates alone. MMFF94 takes some Z azo compounds over to E, where they start far off flat,
    and has no minimum at all for a Z triazene; what it takes over is left out and counted, and where none is left the
    search says so."""

    #: Z azo compounds: each as SMILES, with the four atoms of its N=N as SMARTS.
    AZO = (
        ("c1ccccc1/N=N\\c1ccccc1", "cN=Nc"),  # (azobenzene)
        ("C/N=N\\C", "[#6]N=N[#6]"),  # (dimethyldiazene)
        ("C/N=N\\c1ccccc1", "[#6]N=N[#6]"),  # (phenylazomethane)
        ("COC(=O)/N=N\\C(=O)OC", "[#6]N=N[#6]"),  # (dimethyl azodicarboxylate)
        ("Oc1ccc(cc1)/N=N\\c1ccccc1", "cN=Nc"),  # (4-hydroxyazobenzene)
        ("c1ccnc(c1)/N=N\\c1ccccn1", "cN=Nc"),  # (2,2'-azopyridine)
    )
    TRIAZENE = ("CN(C)/N=N\\c1ccccc1", "CN(C)/N=N/c1ccccc1")  # (1-phenyl-3,3-dimethyltriazene, Z and E)
    DIAZOCINE = "C1Cc2ccccc2/N=N\\c2ccccc21"  # (dibenzodiazocine, Z)
    WHY = "came out of MMFF94 as another stereoisomer than the one asked for"

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("plugin_rdkit", WORKER)
        cls.worker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.worker)

    def block(self, smiles):
        return self.worker.op_from_smiles({"smiles": smiles})["molblock"]

    def made(self, smiles, **asked):
        [iso] = self.worker.op_conformers({"molblock": self.block(smiles), **asked})["isomers"]
        return iso, next(r["text"] for r in iso["how"] if r["label"] == "Kept")

    def whole(self, smiles):
        """The molecule with its hydrogens, its atoms in the order the search gives them."""
        return Chem.AddHs(self.worker.read(self.block(smiles)))

    def torsions(self, smiles, frames, smarts):
        four = self.whole(smiles).GetSubstructMatch(Chem.MolFromSmarts(smarts))
        assert len(four) == 4, smiles
        return [abs(FreeOfItsRules.torsion(f, *four)) for f in frames]

    def test_z_azo_compounds_come_back_z_and_the_free_half_whole(self):
        for smiles, smarts in self.AZO:
            iso, kept = self.made(smiles, count=24, free=0.5)
            at = self.torsions(smiles, iso["frames"], smarts)
            self.assertLess(max(at), 45, smiles)
            # (none lost: its double bond laid flat first, each try stays the molecule it is)
            self.assertEqual((len(at), kept), (24, "24 of 24 embedded (24 sought)"), smiles)
            self.assertNotIn("setAside", iso)

    def test_says_so_where_none_is_left_never_an_empty_list_or_the_other(self):
        z, e = self.TRIAZENE
        for free in (0, 0.5):
            with self.assertRaisesRegex(ValueError, f"^all 12 structures made of it {self.WHY}$"):
                self.made(z, count=12, free=free)
        with self.assertRaisesRegex(ValueError, f"^the structure made of it {self.WHY}$"):
            self.made(z, count=1)
        # (as an answer it is a refusal, in those words)
        import json
        said = self.worker.answer(json.dumps({"id": 1, "op": "conformers", "molblock": self.block(z), "count": 12, "free": 0.5}))
        self.assertEqual((said["ok"], said["error"]), (False, f"all 12 structures made of it {self.WHY}"))
        # (its E isomer, every try)
        iso, kept = self.made(e, count=12, free=0.5)
        self.assertGreater(min(self.torsions(e, iso["frames"], "NN=Nc")), 160)
        self.assertEqual(kept, "12 of 12 embedded (12 sought)")
        # (the diazocine: none left of so few tries held to the rules)
        with self.assertRaisesRegex(ValueError, f"^all 6 structures made of it {self.WHY}$"):
            self.made(self.DIAZOCINE, count=6)

    def test_leaves_out_and_counts_those_taken_over_whichever_try_they_came_of(self):
        from rdkit.Chem import rdForceFieldHelpers
        for free in (0, 0.5):
            iso, kept = self.made(self.DIAZOCINE, count=24, free=free)
            aside = iso["setAside"]
            self.assertGreater(aside, 0)
            self.assertEqual(kept, f"{24 - aside} of 24 embedded (24 sought); {aside} came out as another stereoisomer: set aside")
            self.assertEqual((len(iso["frames"]), len(iso["energies"])), (24 - aside,) * 2)
            self.assertLess(max(self.torsions(self.DIAZOCINE, iso["frames"], "cN=Nc")), 90)
            # (each energy its own conformer's)
            mol = self.whole(self.DIAZOCINE)
            props = rdForceFieldHelpers.MMFFGetMoleculeProperties(mol)
            for f, energy in zip(iso["frames"], iso["energies"]):
                mol.RemoveAllConformers()
                cid = mol.AddConformer(Chem.Conformer(mol.GetNumAtoms()), assignId=True)
                self.worker.put_at(mol, cid, f)
                self.assertAlmostEqual(rdForceFieldHelpers.MMFFGetMoleculeForceField(mol, props, confId=cid).CalcEnergy(), energy * self.worker.KCAL_PER_HARTREE, places=2)

    def test_lays_flat_the_double_bonds_stated_and_leaves_what_it_need_not_touch(self):
        def laid(smiles, smarts=None):
            mol = self.whole(smiles)
            ids = self.worker.embed_params(mol, 7, 1, True, [], None)
            ids = list(rdDistGeom.EmbedMultipleConfs(mol, 8, ids))
            was = [mol.GetConformer(i).GetPositions().flatten().tolist() for i in ids]
            self.worker.lay_flat(mol, ids, 1)
            now = [mol.GetConformer(i).GetPositions().flatten().tolist() for i in ids]
            return was == now, [self.torsions(smiles, f, smarts) if smarts else None for f in (was, now)]

        _, (was, now) = laid("c1ccccc1/N=N\\c1ccccc1", "cN=Nc")
        self.assertGreater(max(was), 45)
        self.assertLess(max(now), 5)
        _, (was, now) = laid("c1ccccc1/N=N/c1ccccc1", "cN=Nc")
        self.assertLess(min(was), 160)
        self.assertGreater(min(now), 175)
        # (a ring's cis one too; its trans one stays as the ring bends it, and nothing is touched where none is stated or
        #  MMFF94 has no parameters)
        _, (was, now) = laid("C1CCCCC/N=N\\CCCC1", "CN=NC")
        self.assertGreater(max(was), 45)
        self.assertLess(max(now), 10)
        for smiles in ("C1CCC/C=C/CC1", "CCCC", "CC=CC", "C/C=C/[Se]C"):
            self.assertTrue(laid(smiles)[0], smiles)

    def test_a_torsion_held_across_a_double_bond_is_as_it_was_asked(self):
        # (dimethyldiazene, Z, its torsion held at 120: no Z geometry, and what was asked for)
        mol = self.whole("C/N=N\\C")
        four = mol.GetSubstructMatch(Chem.MolFromSmarts("CN=NC"))
        rows = self.worker.restraint_rows([{"kind": "dihedral", "atoms": list(four), "value": 120, "strength": 1000}], mol.GetNumAtoms())
        made = self.worker.conformers(mol, count=4, rows=rows)
        self.assertEqual(len(made["frames"]), 4)
        for t in self.torsions("C/N=N\\C", made["frames"], "CN=NC"):
            self.assertAlmostEqual(t, 120, delta=10)

    def test_a_geometry_given_that_comes_out_as_another_is_refused_saying_which(self):
        from rdkit.Chem import rdMolTransforms
        mol = self.whole(self.TRIAZENE[0])
        rdDistGeom.EmbedMolecule(mol, randomSeed=1)
        four = mol.GetSubstructMatch(Chem.MolFromSmarts("NN=Nc"))
        rdMolTransforms.SetDihedralDeg(mol.GetConformer(), *four, 0.0)
        start = mol.GetConformer().GetPositions().flatten().tolist()
        with self.assertRaisesRegex(ValueError, f"^Geometry 1 to start from {self.WHY}$"):
            self.made(self.TRIAZENE[0], starts=[start, start])

    def test_a_workflows_search_says_it_in_the_same_words(self):
        import json, subprocess, sys, tempfile
        order = {Chem.BondType.SINGLE: 1, Chem.BondType.DOUBLE: 2}

        def ran(smiles, count):
            mol = self.whole(smiles)
            rdDistGeom.EmbedMolecule(mol, randomSeed=1)
            Chem.Kekulize(mol, clearAromaticFlags=True)
            entry = {
                "atoms": [{"el": a.GetSymbol(), "x": float(p[0]), "y": float(p[1]), "z": float(p[2])} for a, p in zip(mol.GetAtoms(), mol.GetConformer().GetPositions())],
                "bonds": [{"a1": b.GetBeginAtomIdx(), "a2": b.GetEndAtomIdx(), "order": order[b.GetBondType()]} for b in mol.GetBonds()],
                "count": count,
            }
            [job] = self.worker.op_prepare({"step": "conformers", "entries": [entry], "options": {}})["jobs"]
            with tempfile.TemporaryDirectory() as here:
                pathlib.Path(here, "molecule.json").write_text(job["files"][0]["text"], encoding="utf-8")
                done = subprocess.run([sys.executable, *job["args"]], cwd=here, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8")
                wrote = pathlib.Path(here, "conformers.json")
                return entry, done, wrote.read_text(encoding="utf-8") if wrote.exists() else None

        # (none left: the log's last line, which the step gives as why)
        entry, done, wrote = ran(self.TRIAZENE[0], 12)
        self.assertEqual((done.returncode != 0, wrote), (True, None))
        why = self.worker.op_collect({"step": "conformers", "ended": "failed", "entries": [entry], "log": done.stdout})
        self.assertEqual(why, {"why": f"all 12 structures made of it {self.WHY}"})
        # (some left out: how many, with the molecule)
        entry, done, wrote = ran(self.DIAZOCINE, 24)
        self.assertEqual(done.returncode, 0, done.stdout)
        [out] = self.worker.op_collect({"step": "conformers", "ended": "done", "entries": [entry], "files": {"conformers.json": wrote}})["outputs"]
        [said] = out["results"]
        self.assertEqual((said["on"], said["label"], said["value"]), ("molecule", "Set aside, another stereoisomer", 24 - len(out["frames"])))
        self.assertGreater(said["value"], 0)
        self.assertIn(f"{len(out['frames'])} made; {said['value']} came out as another stereoisomer: set aside", done.stdout)


@unittest.skipUnless(Chem, "RDKit is not installed here")
class EveryCentreStated(unittest.TestCase):
    """Every centre a structure states is the same in every conformer given back, one that RDKit's own perception leaves
    out among them: the spiro carbon of spiro[4.4]nonane-1,6-dione, whose two rings are alike, and the two N of Troger's
    base, held by their cage beside an aryl. Each known by geometry, from the coordinates alone, against the drawing."""

    #: Those RDKit's perception leaves out, each with its other hand.
    LEFT_OUT = (
        ("O=C1CCC[C@]12CCCC2=O", "O=C1CCC[C@@]12CCCC2=O"),  # (spiro[4.4]nonane-1,6-dione)
        ("OC(=O)[C@@H]1C[C@]2(C1)C[C@H](C2)C(=O)O", "OC(=O)[C@@H]1C[C@@]2(C1)C[C@H](C2)C(=O)O"),  # (spiro[3.3]heptane-2,6-dicarboxylic acid)
        ("C1Cc2ccccc2[C@]13CCc4ccccc43", "C1Cc2ccccc2[C@@]13CCc4ccccc43"),  # (1,1'-spirobiindane)
        ("C1CO[C@]2(C1)CCCO2", "C1CO[C@@]2(C1)CCCO2"),  # (1,6-dioxaspiro[4.4]nonane)
        ("O=C1CCC[N@+]12CCCC2=O", "O=C1CCC[N@@+]12CCCC2=O"),  # (a spiro ammonium)
        ("Cc1ccc2c(c1)C[N@]1C[N@@]2Cc2cc(C)ccc21", "Cc1ccc2c(c1)C[N@@]1C[N@]2Cc2cc(C)ccc21"),  # (Troger's base)
        ("c1ccccc1[N@]1O[C@@H]1c1ccccc1", "c1ccccc1[N@@]1O[C@H]1c1ccccc1"),  # (2,3-diphenyloxaziridine)
        ("c1ccccc1[N@]1O[C@H]1c1ccccc1", "c1ccccc1[N@@]1O[C@@H]1c1ccccc1"),  # (its other diastereomer)
    )
    #: Those it perceives by itself, each with its other hand; the last three have none, one of them meso.
    PERCEIVED = (
        ("O=C1CCC[C@]12CCCN2", "O=C1CCC[C@@]12CCCN2"),  # (a 2-azaspiro ketone)
        ("CC[N@+](C)(CCC)c1ccccc1", "CC[N@@+](C)(CCC)c1ccccc1"),  # (an ammonium of four groups)
        ("C[S@](=O)c1ccccc1", "C[S@@](=O)c1ccccc1"),  # (methyl phenyl sulfoxide)
        ("CC[P@](C)c1ccccc1", "CC[P@@](C)c1ccccc1"),  # (ethylmethylphenylphosphine)
        ("C[S@](=O)(=N)c1ccccc1", "C[S@@](=O)(=N)c1ccccc1"),  # (S-methyl-S-phenylsulfoximine)
        ("C[C@H]1C[N@@]2C[C@@H]1CC2", "C[C@@H]1C[N@]2C[C@H]1CC2"),  # (3-methyl-1-azabicyclo[2.2.1]heptane)
        ("C[C@H]1CC[C@@H](O)CC1",),  # (4-methylcyclohexanol, one of cis and trans)
        ("C[C@H]1CC[C@H](O)CC1",),  # (the other)
        ("O[C@H]([C@@H](O)C(=O)O)C(=O)O",),  # (tartaric acid, the meso one)
    )

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("plugin_rdkit", WORKER)
        cls.worker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.worker)

    @staticmethod
    def as_written(smiles):
        """A SMILES' molecule with each tag it gives, none taken off by RDKit's perception."""
        p = Chem.SmilesParserParams()
        p.sanitize = p.removeHs = False
        mol = Chem.MolFromSmiles(smiles, p)
        mol.UpdatePropertyCache(strict=False)
        Chem.FastFindRings(mol)
        return mol

    def drawn(self, smiles, v3000=True):
        """A drawing of a SMILES with a wedge at each centre it gives, as Meno sends one."""
        from rdkit.Chem import rdDepictor

        mol = self.as_written(smiles)
        tags = [a.GetChiralTag() for a in mol.GetAtoms()]
        rdDepictor.Compute2DCoords(mol)
        for a, tag in zip(mol.GetAtoms(), tags):
            a.SetChiralTag(tag)
        Chem.WedgeMolBonds(mol, mol.GetConformer())
        return Chem.MolToV3KMolBlock(mol, kekulize=False) if v3000 else Chem.MolToMolBlock(mol, kekulize=False)

    @staticmethod
    def volume(frame, c, i, j, k):
        """The volume i, j and k span as seen from atom c in a frame: below nothing where the three go anticlockwise, seen from c's fourth neighbour."""
        a, b, d = ([frame[3 * n + x] - frame[3 * c + x] for x in range(3)] for n in (i, j, k))
        return (a[1] * b[2] - a[2] * b[1]) * d[0] + (a[2] * b[0] - a[0] * b[2]) * d[1] + (a[0] * b[1] - a[1] * b[0]) * d[2]

    def kept_in(self, smiles, frames):
        """How many frames have each centre the SMILES gives as it gives it."""
        wanted = [(a.GetIdx(), [n.GetIdx() for n in a.GetNeighbors()][:3], 1 if a.GetChiralTag() == Chem.ChiralType.CHI_TETRAHEDRAL_CCW else -1)
                  for a in self.as_written(smiles).GetAtoms() if a.GetChiralTag() != Chem.ChiralType.CHI_UNSPECIFIED]
        assert wanted, smiles
        return sum(all(sense * self.volume(f, c, *three) > 0 for c, three, sense in wanted) for f in frames)

    def made(self, smiles, v3000=True, **asked):
        [iso] = self.worker.op_conformers({"molblock": self.drawn(smiles, v3000), "count": 12, **asked})["isomers"]
        return iso

    def test_the_spiro_centre_of_the_dione_is_the_hand_drawn(self):
        # (by hand from the SMILES: its neighbours in the order written are atoms 4, 1, 9 and 6, and @ says 1, 9, 6 go anticlockwise seen from 4)
        for smiles, sign in (("O=C1CCC[C@]12CCCC2=O", -1), ("O=C1CCC[C@@]12CCCC2=O", 1)):
            for f in self.made(smiles)["frames"]:
                self.assertGreater(sign * self.volume(f, 5, 1, 9, 6), 1, smiles)

    def test_every_conformer_has_every_centre_drawn_and_none_is_lost(self):
        for free in (0, 0.5):
            for smiles in (s for pair in self.LEFT_OUT + self.PERCEIVED for s in pair):
                with self.subTest(smiles=smiles, free=free):
                    iso = self.made(smiles, free=free)
                    self.assertEqual((len(iso["frames"]), self.kept_in(smiles, iso["frames"])), (12, 12))
                    self.assertNotIn("setAside", iso)
        # (and from a V2000 block)
        for smiles in (self.LEFT_OUT[0][0], self.LEFT_OUT[5][1]):
            self.assertEqual(self.kept_in(smiles, self.made(smiles, v3000=False)["frames"]), 12)

    def test_both_hands_asked_for_at_once_are_two_and_a_geometry_of_the_other_is_refused(self):
        for smiles, centre in (("O=C1CCCC12CCCC2=O", (5,)), ("Cc1ccc2c(c1)CN1CN2Cc2cc(C)ccc21", (8, 10))):
            block = self.drawn(smiles)
            mol = self.worker.read(block)
            hands = [{"centres": [{"atom": c, "neighbours": self.worker.neighbours_of(mol.GetAtomWithIdx(c)), "sense": x} for c, x in zip(centre, senses)], "doubles": []}
                     for senses in ((1, -1), (-1, 1))]
            both = self.worker.op_conformers({"molblock": block, "count": 8, "isomers": hands})["isomers"]
            for iso, hand in zip(both, hands):
                self.assertEqual(len(iso["frames"]), 8, smiles)
                for c in hand["centres"]:
                    for f in iso["frames"]:
                        self.assertGreater(c["sense"] * self.volume(f, c["atom"], *c["neighbours"][:3]), 0, smiles)
            with self.assertRaisesRegex(ValueError, "^Geometry 1 to start from is another stereoisomer than the one asked for$"):
                self.worker.op_conformers({"molblock": block, "isomers": hands[1:], "starts": both[0]["frames"][:1]})

    def test_an_n_embedded_as_a_pyramid_has_its_own_bond_lengths(self):
        # (before any force field: each N-C of Troger's base an N-C's, 1.4 to 1.5 A, no other element's)
        for free in (0, 1):
            mol = self.worker.with_held(Chem.AddHs(self.worker.read(self.drawn(self.LEFT_OUT[5][0]))))
            ids, _ = self.worker.embed(mol, 6, 7, 1, free, [], None)
            lengths = [(mol.GetConformer(cid).GetAtomPosition(n) - mol.GetConformer(cid).GetAtomPosition(a.GetIdx())).Length()
                       for cid in ids for n in (8, 10) for a in mol.GetAtomWithIdx(n).GetNeighbors()]
            self.assertEqual(len(lengths), 36)
            self.assertTrue(1.35 < min(lengths) and max(lengths) < 1.6, (min(lengths), max(lengths)))
            self.assertEqual({a.GetSymbol() for a in mol.GetAtoms()}, {"C", "H", "N"})

    def test_a_search_from_a_molecule_in_3d_keeps_the_hand_it_has(self):
        for smiles in (s for pair in self.LEFT_OUT for s in pair):
            iso = self.made(smiles, count=1)
            [f] = iso["frames"]
            entry = {"atoms": [{"el": a["el"], "charge": a["charge"], "x": f[3 * i], "y": f[3 * i + 1], "z": f[3 * i + 2]} for i, a in enumerate(iso["atoms"])], "bonds": iso["bonds"]}
            again = self.worker.conformers(self.worker.mol_of(entry), count=12)
            self.assertEqual((len(again["frames"]), self.kept_in(smiles, again["frames"])), (12, 12), smiles)

    def test_a_biaryls_axis_is_held_each_way(self):
        # (2,2'-dimethylbiphenyl: the torsion of its two methyl-bearing carbons about the bond between its rings)
        for sense in (1, -1):
            iso = self.made("Cc1ccccc1-c1ccccc1C", axes=[{"atoms": [6, 7], "refs": [1, 12], "sense": sense}])
            self.assertEqual((len(iso["frames"]), {math.copysign(1, FreeOfItsRules.torsion(f, 1, 6, 7, 12)) for f in iso["frames"]}), (12, {sense}))

    def test_an_n_that_turns_over_is_not_held_whatever_its_wedge(self):
        held = lambda smiles: self.worker.held_centres(self.worker.read(self.drawn(smiles)))
        self.assertEqual([i for i, _ in held("Cc1ccc2c(c1)C[N@]1C[N@@]2Cc2cc(C)ccc21")], [8, 10])
        for smiles in (
            "CC[N@](C)c1ccccc1",  # (N-ethyl-N-methylaniline)
            "C1Cc2cccc3c2[N@]1CO3",  # (rings with one bond in common: no cage)
            "c1ccccc1[N@]1C[C@@H]1C",  # (an N-aryl aziridine: no oxygen in its ring)
            "CC(=O)[N@]1O[C@@H]1C",  # (an N-acyl oxaziridine)
            "c1ccc2c(c1)[N@]1CCCCC[C@@H]2CC1",  # (a cage with a bridge of five)
            "c1ccc2c(c1)[N@]1CC[C@@H]2CC1",  # (two of its neighbours alike: no centre)
            "C1C[N@]2CC[N@@]1CC2",  # (all three alike)
        ):
            self.assertEqual(held(smiles), (), smiles)
        # (and both ways round of the aniline come back)
        frames = self.made("CC[N@](C)c1ccccc1", count=24)["frames"]
        self.assertTrue(0 < self.kept_in("CC[N@](C)c1ccccc1", frames) < 24)

    def test_a_wedge_that_states_no_centre_or_stands_at_a_metal_holds_nothing(self):
        for smiles in ("C[C@](C)(O)CC", "C1CC[C@@](CC1)(C)C", "C1CO[Zn@]2(N1)NCCO2", "C1C[Zn][C@]12CC[Zn]2"):
            self.assertEqual(self.worker.held_centres(self.worker.read(self.drawn(smiles))), (), smiles)


@unittest.skipUnless(Chem, "RDKit is not installed here")
class HowManyTried(unittest.TestCase):
    """How many conformers are tried is Meno's to say (lib/chem/conformersSought): the search tries the number it
    is sent, never one of its own."""

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("plugin_rdkit", WORKER)
        cls.worker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.worker)

    def test_tries_the_number_it_is_sent(self):
        self.assertEqual(self.worker.options_of({"count": 12})["count"], 12)
        # (a number in the role's options is none of its: Meno sends it beside them)
        self.assertIsNone(self.worker.options_of({"options": {"count": 12}})["count"])
        self.assertIsNone(self.worker.options_of({})["count"])

    def test_gives_another_set_of_tries_for_each_draw_and_the_same_for_the_same(self):
        seed = self.worker.options_of({"count": 5})["seed"]
        self.assertEqual(self.worker.options_of({"count": 5, "draw": 0})["seed"], seed)
        self.assertEqual(self.worker.options_of({"count": 5, "draw": 2})["seed"], (seed + 2 * self.worker.DRAW_STRIDE) % 2**31)
        self.assertGreater(self.worker.DRAW_STRIDE, self.worker.MOST_CONFORMERS)
        mb = self.worker.op_from_smiles({"smiles": "CCCCO"})["molblock"]
        frames = lambda draw: self.worker.op_conformers({"molblock": mb, "count": 5, "draw": draw})["isomers"][0]["frames"]
        self.assertEqual(frames(1), frames(1))
        self.assertNotEqual(frames(0), frames(1))
        for bad, said in ((-1, "from 0 to"), (1.5, "a whole number"), ("1", "a whole number"), (True, "a whole number")):
            with self.assertRaisesRegex(ValueError, f"The draw asked for is to be {said}"):
                self.worker.options_of({"count": 5, "draw": bad})

    def test_threads_are_every_core_unless_asked_and_a_whole_number_from_0(self):
        self.assertEqual(self.worker.options_of({"count": 5})["threads"], 0)
        self.assertEqual(self.worker.options_of({"count": 5, "options": {"threads": 1}})["threads"], 1)
        self.assertEqual(self.worker.options_of({"count": 5, "options": {"threads": self.worker.MOST_THREADS}})["threads"], self.worker.MOST_THREADS)
        for bad, said in ((-1, "from 0 to"), (self.worker.MOST_THREADS + 1, "from 0 to"), (1.5, "a whole number"), ("2", "a whole number"), (True, "a whole number")):
            with self.assertRaisesRegex(ValueError, f"Threads, at most is to be {said}"):
                self.worker.options_of({"count": 5, "options": {"threads": bad}})

    def test_gives_the_same_conformers_and_energies_whatever_the_threads(self):
        # (the same seed, one thread or every core or some: frame for frame, energy for energy - as this shows, on the
        #  molecules here and the RDKit locked; nothing is pruned while embedding, and each conformer is optimised alone)
        for smiles, field in (("CCCCC(=O)OC", "MMFF94"), ("CC(C)Cc1ccc(cc1)C(C)C(=O)O", "MMFF94"), ("C1CCCCCCC1", "UFF"), ("OC[C@H]1OC(O)[C@H](O)[C@@H](O)[C@@H]1O", "MMFF94s")):
            mb = self.worker.op_from_smiles({"smiles": smiles})["molblock"]
            made = lambda threads: self.worker.op_conformers({"molblock": mb, "count": 24, "options": {"field": field, "threads": threads}})
            one = made(1)
            self.assertTrue(one["isomers"][0]["energies"])
            for threads in (0, 2, 3):
                self.assertEqual(made(threads), one, f"{smiles}, {field}, {threads} threads")
        # (and unsaid is every core, as it was)
        mb = self.worker.op_from_smiles({"smiles": "CCCCO"})["molblock"]
        self.assertEqual(self.worker.op_conformers({"molblock": mb, "count": 8}), self.worker.op_conformers({"molblock": mb, "count": 8, "options": {"threads": 0}}))

    def test_gives_every_call_its_threads(self):
        # (the embedding and each optimisation: MMFF, UFF, and UFF with metals held - none left at every core)
        from unittest import mock
        from rdkit.Chem import rdForceFieldHelpers
        seen = []

        def spy(owner, name, read):
            real = getattr(owner, name)

            def call(*a, **k):
                seen.append((name, read(a, k)))
                return real(*a, **k)

            return mock.patch.object(owner, name, call)

        embedded = lambda a, k: k["params"].numThreads
        threads = lambda a, k: k["numThreads"]
        with spy(self.worker.rdDistGeom, "EmbedMultipleConfs", embedded), spy(rdForceFieldHelpers, "MMFFOptimizeMoleculeConfs", threads), \
                spy(rdForceFieldHelpers, "UFFOptimizeMoleculeConfs", threads), spy(rdForceFieldHelpers, "OptimizeMoleculeConfs", threads):
            self.worker.conformers(Chem.MolFromSmiles("CCCO"), count=3, threads=3)
            self.worker.conformers(Chem.MolFromSmiles("CCCO"), count=3, field="UFF", threads=3)
            self.worker.op_conformers({**held(EtaBound.ferrocene()), "count": 3, "options": {"threads": 3}})
        self.assertEqual({name for name, _ in seen}, {"EmbedMultipleConfs", "MMFFOptimizeMoleculeConfs", "UFFOptimizeMoleculeConfs", "OptimizeMoleculeConfs"})
        self.assertEqual({n for _, n in seen}, {3})
        # (and each conformer's optimisation on to the worker's tolerances, in as many processes - where there are enough
        #  conformers to be worth starting them; fewer, here)
        pools = []
        real = self.worker.tight_pool
        with mock.patch.object(self.worker, "tight_pool", lambda n: pools.append(n) or real(n)):
            self.worker.conformers(Chem.MolFromSmiles("CCCO"), count=self.worker.POOL_LEAST, threads=3)
            self.worker.conformers(Chem.MolFromSmiles("CCCO"), count=self.worker.POOL_LEAST)
            self.worker.conformers(Chem.MolFromSmiles("CCCO"), count=self.worker.POOL_LEAST - 1, threads=3)
        # (every core where none is asked - as many as the rule allows, and none where that is one)
        cores = min(os.cpu_count() or 1, self.worker.MOST_THREADS, 61 if os.name == "nt" else self.worker.MOST_THREADS)
        self.assertEqual(pools, [3] + ([cores] if cores > 1 else []))

    def test_gives_the_same_conformers_on_one_thread_as_on_several(self):
        # (the second pass in processes of their own answers as it does here: every frame and energy alike)
        mol = Chem.MolFromSmiles("COc1ccc(COC(C)C)cc1")
        one = self.worker.conformers(mol, count=self.worker.POOL_LEAST + 8, threads=1)
        four = self.worker.conformers(mol, count=self.worker.POOL_LEAST + 8, threads=4)
        self.assertEqual(one["frames"], four["frames"])
        self.assertEqual(one["energies"], four["energies"])

    def test_gives_its_threads_to_a_metal_held_in_uff_and_to_one_that_stands_in(self):
        # (the two other places the optimising of a molecule with metals is asked for: a palladacycle, whose metal UFF types,
        #  held in UFF with no angles to hold - and a ruthenium carbene, which UFF has no type for, a lighter metal standing in)
        from unittest import mock
        from rdkit.Chem import rdForceFieldHelpers
        real = rdForceFieldHelpers.OptimizeMoleculeConfs
        for smiles in ("C1CCCCCCCCCCCC(C)C[Pd]1", "Cl[Ru](Cl)(=Cc1ccccc1)(P(C)(C)C)P(C)(C)C"):
            seen = []

            def spy(*a, **k):
                seen.append(k["numThreads"])
                return real(*a, **k)

            with mock.patch.object(rdForceFieldHelpers, "OptimizeMoleculeConfs", spy):
                mb = self.worker.op_from_smiles({"smiles": smiles})["molblock"]
                self.worker.op_conformers({**held(mb), "count": 3, "options": {"threads": 3}})
            self.assertEqual(seen, [3], smiles)

    def test_makes_none_where_it_is_sent_no_number(self):
        with self.assertRaisesRegex(ValueError, "How many conformers to try was not given"):
            self.worker.op_conformers({**held(self.worker.op_from_smiles({"smiles": "CCO"})["molblock"])})

    def test_says_its_search_takes_a_number_of_tries_and_asks_none_itself(self):
        import json
        manifest = json.loads((WORKER.parent / "manifest.json").read_text(encoding="utf-8"))
        [role] = [r for r in manifest["roles"] if r.get("role") == "conformers"]
        self.assertIs(role["tries"], True)
        self.assertIs(role["draws"], True)
        # (and free of its generator's rules for torsions, where Meno asks: FreeOfItsRules)
        self.assertIs(role["free"], True)
        self.assertIs(role["starts"], True)
        self.assertFalse({"sought", "count"} & {o["id"] for o in role["options"]})

    def test_a_workflows_search_tries_the_number_sent_with_each_molecule(self):
        # (a Conformers step's job: the count Meno sends with the molecule written beside it, and tried)
        import json, subprocess, sys, tempfile
        mol = Chem.AddHs(Chem.MolFromSmiles("CCCO"))
        rdDistGeom.EmbedMolecule(mol, randomSeed=1)
        xyz = mol.GetConformer().GetPositions()
        entry = {
            "atoms": [{"el": a.GetSymbol(), "x": float(p[0]), "y": float(p[1]), "z": float(p[2])} for a, p in zip(mol.GetAtoms(), xyz)],
            "bonds": [{"a1": b.GetBeginAtomIdx(), "a2": b.GetEndAtomIdx(), "order": 1} for b in mol.GetBonds()],
            "count": 3,
        }
        [job] = self.worker.op_prepare({"step": "conformers", "entries": [entry], "options": {"iters": 50}})["jobs"]
        given = json.loads(job["files"][0]["text"])
        self.assertEqual((given["count"], given["options"]), (3, {"iters": 50}))
        with tempfile.TemporaryDirectory() as here:
            with open(f"{here}/molecule.json", "w", encoding="utf-8") as f:
                f.write(job["files"][0]["text"])
            ran = subprocess.run([sys.executable, *job["args"]], cwd=here, capture_output=True, text=True)
            self.assertEqual(ran.returncode, 0, ran.stderr)
            self.assertIn("up to 3 conformers", ran.stdout)
            with open(f"{here}/conformers.json", encoding="utf-8") as f:
                made = json.load(f)
        self.assertEqual({r["label"]: r["text"] for r in made["how"]}["Kept"], "3 of 3 embedded (3 sought)")

    def test_takes_as_many_as_meno_lets_a_chemist_ask_for(self):
        # (Meno's *How many* goes to 5000: lib/chem/conformersSought MOST_CONFORMERS)
        self.assertEqual(self.worker.MOST_CONFORMERS, 5000)
        for n in (501, 1000, 5000):
            self.assertEqual(self.worker.options_of({"count": n})["count"], n)


@unittest.skipUnless(Chem, "RDKit is not installed here")
class SecondPassInProcesses(unittest.TestCase):
    """The second MMFF pass in processes of their own (worker `mmff_tight`, `tight_pool`): as Meno runs the worker - a
    line in, a line out, nothing else written, gone when its input ends or it is killed, its processes with it - and
    done here where they cannot be had, the same answer either way."""

    SMILES = "COc1ccc(COC(C)C)cc1"

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("plugin_rdkit", WORKER)
        cls.worker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.worker)

    def run_worker(self):
        import subprocess, sys
        import json
        ran = subprocess.Popen([sys.executable, "-u", "-B", str(WORKER)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, cwd=WORKER.parent)
        # (its pipes closed once the test is done, however it ends: nothing left open behind it)
        self.addCleanup(lambda: [p.close() for p in (ran.stdin, ran.stdout) if p is not None and not p.closed])
        # (its first line says it is ready, as Meno waits for)
        self.assertEqual(json.loads(ran.stdout.readline())["event"], "ready")
        return ran

    def ask(self, ran, count):
        import json
        molblock = self.worker.op_from_smiles({"smiles": self.SMILES})["molblock"]
        ran.stdin.write(json.dumps({"id": 7, "op": "conformers", "molblock": molblock, "count": count, "options": {"threads": 3}}) + "\n")
        ran.stdin.flush()
        return json.loads(ran.stdout.readline())

    def children(self, pid):
        import subprocess
        found = subprocess.run(["pgrep", "-P", str(pid)], capture_output=True, text=True).stdout.split()
        return [int(p) for p in found]

    def gone(self, pids, within=30):
        deadline = time.time() + within
        while time.time() < deadline:
            left = []
            for p in pids:
                try:
                    os.kill(p, 0)
                    left.append(p)
                except OSError:
                    pass
            if not left:
                return True
            time.sleep(0.2)
        return False

    def test_answers_one_line_writes_nothing_else_and_ends_with_its_input_its_processes_with_it(self):
        ran = self.run_worker()
        try:
            answer = self.ask(ran, self.worker.POOL_LEAST + 8)
            self.assertEqual((answer["id"], answer["ok"]), (7, True), answer)
            self.assertEqual(len(answer["result"]["isomers"][0]["frames"]), self.worker.POOL_LEAST + 8)
            # (the same answer as the worker gives here, in no process of its own)
            here = self.worker.op_conformers({"molblock": self.worker.op_from_smiles({"smiles": self.SMILES})["molblock"], "count": self.worker.POOL_LEAST + 8, "options": {"threads": 1}})
            self.assertEqual(answer["result"]["isomers"][0]["frames"], here["isomers"][0]["frames"])
            started = self.children(ran.pid) if os.name != "nt" else []
            if os.name != "nt":
                self.assertTrue(started, "the second pass ran in no process of its own")
            ran.stdin.close()
            self.assertEqual(ran.wait(timeout=60), 0)
            self.assertEqual(ran.stdout.read(), "")
            self.assertTrue(self.gone(started))
        finally:
            if ran.poll() is None:
                ran.kill()

    @unittest.skipIf(os.name == "nt", "the processes it started are found by pgrep")
    def test_its_processes_end_when_it_is_killed(self):
        import signal
        ran = self.run_worker()
        try:
            self.assertTrue(self.ask(ran, self.worker.POOL_LEAST + 8)["ok"])
            started = self.children(ran.pid)
            self.assertTrue(started)
            os.kill(ran.pid, signal.SIGKILL)
            ran.wait(timeout=30)
            self.assertTrue(self.gone(started))
        finally:
            if ran.poll() is None:
                ran.kill()

    def test_does_it_here_where_its_processes_cannot_be_had_the_same_answer(self):
        from unittest import mock
        from concurrent.futures.process import BrokenProcessPool
        mol = Chem.MolFromSmiles(self.SMILES)
        here = self.worker.conformers(mol, count=self.worker.POOL_LEAST + 8, threads=1)
        for failure in (BrokenProcessPool("gone"), OSError("no processes")):
            def broken(n, failure=failure):
                self.worker._pool["pool"], self.worker._pool["size"] = object(), n
                raise failure
            with mock.patch.object(self.worker, "tight_pool", broken):
                made = self.worker.conformers(mol, count=self.worker.POOL_LEAST + 8, threads=3)
            self.assertEqual((made["frames"], made["energies"]), (here["frames"], here["energies"]))
            self.assertEqual((self.worker._pool["pool"], self.worker._pool["size"]), (None, 0))

    def test_optimises_a_square_planar_metal_so_too_the_same_answer(self):
        # (its angles held in each conformer, so that each is optimised alone: from UFF_POOL_LEAST on in processes)
        from unittest import mock
        block = self.worker.op_from_smiles({"smiles": "Cl[Pd](Cl)(P(C)(C)C)P(C)(C)C"})["molblock"]
        ask = lambda count, threads: self.worker.op_conformers({**held(block), "count": count, "options": {"threads": threads}})["isomers"][0]
        here = ask(self.worker.UFF_POOL_LEAST, 1)
        pool, asked = self.worker.tight_pool, []
        with mock.patch.object(self.worker, "tight_pool", lambda n: asked.append(n) or pool(n)):
            self.assertEqual(ask(self.worker.UFF_POOL_LEAST, 2), here)
            self.assertEqual(asked, [2])
            # (fewer done here: starting processes would take longer)
            ask(self.worker.UFF_POOL_LEAST - 1, 2)
            self.assertEqual(asked, [2])
        with mock.patch.object(self.worker, "tight_pool", side_effect=OSError("no processes")):
            self.assertEqual(ask(self.worker.UFF_POOL_LEAST, 2), here)

    def test_gives_the_energy_of_the_field_alone_what_is_held_not_counted_in(self):
        # (propane, its ends held nearer than they lie, its angle at the middle too: the energy is UFF's own of the geometry
        #  it ends at, worked out here, and the rest's pull no part of it)
        from rdkit.Chem import rdForceFieldHelpers
        mol = Chem.AddHs(Chem.MolFromSmiles("CCC"))
        rdDistGeom.EmbedMolecule(mol, randomSeed=1)
        start = mol.GetConformer().GetPositions().flatten().tolist()
        [(more, energy, places)] = self.worker.uff_child.optimised((mol.ToBinary(), 2000, False, [(0, 2, 2.2, 2.2, 500.0)], [(start, [(0, 1, 2, (80, 90))], [])]))
        self.assertEqual(more, 0)
        self.assertAlmostEqual(math.dist(places[0:3], places[6:9]), 2.2, delta=0.1)
        self.worker.put_in(mol, [places])
        self.assertAlmostEqual(energy, rdForceFieldHelpers.UFFGetMoleculeForceField(mol).CalcEnergy(), places=6)

    def test_starts_them_on_windows_with_the_windowless_python_the_environment_was_made_from(self):
        # (an environment's own is a launcher that starts that one, which then cannot use the pool's handles and dies: looked
        #  at here without a Windows to start them on)
        import tempfile
        from unittest import mock
        with tempfile.TemporaryDirectory() as folder:
            base, own = os.path.join(folder, "base"), os.path.join(folder, "environment")
            for d in (base, own):
                os.mkdir(d)
                open(os.path.join(d, "pythonw.exe"), "w").close()
            with mock.patch.object(sys, "_base_executable", os.path.join(base, "python.exe")), mock.patch.object(sys, "executable", os.path.join(own, "python.exe")):
                self.assertEqual(self.worker.windowless_python(), os.path.join(base, "pythonw.exe"))
                for name, asked in (("nt", [mock.call(os.path.join(base, "pythonw.exe"))]), ("posix", [])):
                    with mock.patch.object(self.worker, "ProcessPoolExecutor"), mock.patch.object(self.worker.multiprocessing, "get_context") as context, \
                            mock.patch.object(self.worker.os, "name", name), mock.patch.dict(self.worker._pool, {"size": 0, "pool": None}):
                        self.worker.tight_pool(2)
                    self.assertEqual(context.return_value.set_executable.call_args_list, asked)
                os.remove(os.path.join(base, "pythonw.exe"))
                # (none beside it: Python's own way)
                self.assertIsNone(self.worker.windowless_python())

    def test_keeps_its_processes_while_as_many_are_asked_and_starts_others_for_another_number(self):
        two = self.worker.tight_pool(2)
        try:
            self.assertIs(self.worker.tight_pool(2), two)
            three = self.worker.tight_pool(3)
            self.assertIsNot(three, two)
            self.assertIs(self.worker.tight_pool(3), three)
            # (those for two let go: nothing more is taken by them)
            with self.assertRaises(RuntimeError):
                two.submit(abs, -1)
        finally:
            self.worker._pool["pool"].shutdown(wait=True)
            self.worker._pool["pool"], self.worker._pool["size"] = None, 0


@unittest.skipUnless(Chem, "RDKit is not installed here")
class WholeNumbers(unittest.TestCase):
    """A count, a seed and a number of steps are whole numbers, each in its range: the manifest marks them `whole`,
    and one that is not - a fraction, text, one out of range - is refused, saying so, never cut to one or moved into
    range."""

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("plugin_rdkit", WORKER)
        cls.worker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.worker)

    def test_marks_every_number_it_takes_whole(self):
        import json
        manifest = json.loads((WORKER.parent / "manifest.json").read_text(encoding="utf-8"))
        # (its roles' options, and its steps', by the role or the steps' kinds)
        numbers = {(r["role"], o["id"]): o.get("whole") for r in manifest["roles"] for o in r.get("options") or [] if o["type"] == "number"}
        numbers |= {("/".join(s["kinds"]), o["id"]): o.get("whole") for s in manifest["steps"] for o in s.get("options") or [] if o["type"] == "number"}
        self.assertEqual(numbers, {("conformers", "iters"): True, ("conformers", "seed"): True, ("minimise", "steps"): True})

    def test_takes_a_whole_number_in_its_range_as_it_is(self):
        o = self.worker.options_of({"count": 12.0, "options": {"seed": 7, "iters": 10}})
        self.assertEqual((o["count"], o["seed"], o["iters"]), (12, 7, 10))
        self.assertEqual(self.worker.options_of({"count": 5000, "options": {"seed": 2**31 - 1, "iters": 100000}})["seed"], 2**31 - 1)
        # (none given: the plugin's own, as before)
        self.assertEqual((self.worker.options_of({})["seed"], self.worker.options_of({})["iters"]), (self.worker.SEED, self.worker.STEPS))

    def test_refuses_a_fraction_text_or_one_out_of_range_saying_so(self):
        for asked, said in (
            ({"count": 2.5}, "How many conformers to try is to be a whole number: 2.5 is not one"),
            ({"count": 0}, "How many conformers to try is to be from 1 to 5000: 0 is not"),
            ({"count": 5001}, "How many conformers to try is to be from 1 to 5000: 5001 is not"),
            ({"options": {"seed": 7.5}}, "Random seed is to be a whole number: 7.5 is not one"),
            ({"options": {"seed": -1}}, "Random seed is to be from 0 to 2147483647: -1 is not"),
            ({"options": {"seed": "7"}}, "Random seed is to be a whole number: '7' is not one"),
            ({"options": {"iters": 9}}, "Optimisation steps, at most is to be from 10 to 100000: 9 is not"),
            ({"options": {"iters": True}}, "Optimisation steps, at most is to be a whole number: True is not one"),
        ):
            with self.assertRaises(ValueError) as e:
                self.worker.options_of(asked)
            self.assertEqual(str(e.exception), said)

    def test_a_minimise_job_refuses_steps_that_are_no_whole_number(self):
        import json, subprocess, sys, tempfile
        mol = Chem.AddHs(Chem.MolFromSmiles("CCO"))
        rdDistGeom.EmbedMolecule(mol, randomSeed=1)
        entry = {
            "atoms": [{"el": a.GetSymbol(), "x": p[0], "y": p[1], "z": p[2]} for a, p in zip(mol.GetAtoms(), mol.GetConformer().GetPositions())],
            "bonds": [{"a1": b.GetBeginAtomIdx(), "a2": b.GetEndAtomIdx(), "order": 1} for b in mol.GetBonds()],
        }
        for steps, ok in ((50, True), (50.5, False), (0, False)):
            [job] = self.worker.op_prepare({"step": "minimise", "entries": [entry], "options": {"field": "MMFF94", "steps": steps}})["jobs"]
            with tempfile.TemporaryDirectory() as here:
                with open(f"{here}/{job['files'][0]['name']}", "w", encoding="utf-8") as f:
                    f.write(job["files"][0]["text"])
                ran = subprocess.run([sys.executable, *job["args"]], cwd=here, capture_output=True, text=True)
            self.assertEqual(ran.returncode == 0, ok, ran.stderr)
            if not ok:
                self.assertIn("Steps at most is to be", ran.stderr)


@unittest.skipUnless(Chem, "RDKit is not installed here")
class MetalFloor(unittest.TestCase):
    """Two atoms bonded to a metal, of different ligands, held at least NARROWEST_AT_METAL apart - only where the
    ideal polyhedra of four, five and six points are the shapes there may be - and a conformer that came out
    under it dropped, and counted. Where a lighter metal stands in, its energies order the conformers."""

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("plugin_rdkit", WORKER)
        cls.worker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.worker)

    def mol(self, smiles):
        m = Chem.MolFromSmiles(smiles, sanitize=False)
        m.UpdatePropertyCache(strict=False)
        return m

    def made(self, smiles, count=10):
        # (as many as Meno sends where nothing turns - lib/chem/conformersSought - or, given, as it sends that molecule;
        #  and what it holds it to, `held`)
        mb = Chem.MolToMolBlock(self.mol(smiles), kekulize=False)
        return self.worker.op_conformers({**held(mb), "count": count})["isomers"][0]

    def angles(self, entry, frame, symbol):
        import numpy as np
        P = np.array(entry["frames"][frame]).reshape(-1, 3)
        m = next(i for i, a in enumerate(entry["atoms"]) if a["el"] == symbol)
        near = sorted(b["a2"] if b["a1"] == m else b["a1"] for b in entry["bonds"] if m in (b["a1"], b["a2"]))
        out = []
        for x, i in enumerate(near):
            for j in near[x + 1:]:
                u, v = P[i] - P[m], P[j] - P[m]
                out.append(math.degrees(math.acos(max(-1.0, min(1.0, float(u @ v / np.linalg.norm(u) / np.linalg.norm(v)))))))
        return sorted(out), {entry["atoms"][i]["el"]: i for i in near}, P, m

    def test_gives_hexachloroosmate_as_the_octahedron_again_and_again(self):
        # (the known answer: one conformer, Oh. Fe standing in for Os, one embedding stopped in a well 87.7
        #  kcal/mol above the octahedron, two Cl 62 degrees apart - under the floor, which Meno sets aside and counts
        #  (lib/chem/metalHolds `keptMade`): every one given here; the other nine are the octahedron, relabelled)
        entry = self.made("Cl[Os-2](Cl)(Cl)(Cl)(Cl)Cl")
        self.assertEqual(len(entry["frames"]), 10)
        shapes = [self.angles(entry, k, "Os")[0] for k in range(10)]
        under = [k for k, angles in enumerate(shapes) if angles[0] < 75 - 5]
        self.assertEqual(len(under), 1)
        self.assertEqual(round(shapes[under[0]][0]), 62)
        for k, angles in enumerate(shapes):
            if k not in under:
                self.assertTrue(all(abs(a - 90) < 1 for a in angles[:12]), angles)
                self.assertTrue(all(a > 179 for a in angles[12:]), angles)
        rows = {r["label"]: r["text"] for r in entry["how"]}
        self.assertNotIn("Dropped", rows)
        self.assertEqual(rows["Kept"], "10 of 10 embedded (10 sought)")
        # (the model said once, in the line that says how they were made; its energies given as the model's, none
        #  as the molecule's)
        self.assertTrue(entry["method"].endswith("; modelled: Fe for Os"), entry["method"])
        self.assertNotIn("energies", entry)
        self.assertEqual(len(entry["modelEnergies"]), 10)

    def test_gives_the_trans_isomer_of_an_osmium_bisphosphine_the_lowest_energy_of_its_model(self):
        # (trans-OsCl4(PEt3)2, the one known: the lowest by the stand-in's energies, wherever it was embedded)
        entry = self.made("CCP(CC)(CC)[Os](Cl)(Cl)(Cl)(Cl)P(CC)(CC)CC", count=200)
        lowest = min(range(len(entry["frames"])), key=lambda k: entry["modelEnergies"][k])
        _, at, P, m = self.angles(entry, lowest, "Os")
        ps = [i for i, a in enumerate(entry["atoms"]) if a["el"] == "P"]
        import numpy as np
        u, v = P[ps[0]] - P[m], P[ps[1]] - P[m]
        self.assertGreater(math.degrees(math.acos(float(u @ v / np.linalg.norm(u) / np.linalg.norm(v)))), 170)

    def test_holds_seven_and_eight_bonded_atoms_at_the_crowded_floor(self):
        # (without a floor, ETKDG knowing no angle at a metal, [ZrF7]3-'s fluorides came out 33 degrees apart and
        #  OsCl4Br4's halides 25)
        for smiles, symbol, n in (("F[Zr-3](F)(F)(F)(F)(F)F", "Zr", 7), ("Cl[Os](Cl)(Cl)(Cl)(Br)(Br)(Br)Br", "Os", 8)):
            entry = self.made(smiles)
            for f in range(len(entry["frames"])):
                angles, _, _, _ = self.angles(entry, f, symbol)
                self.assertGreater(angles[0], 60 - 5, (smiles, angles[:3]))
            rows = {r["label"]: r["text"] for r in entry["how"]}
            self.assertIn("ligands at least 60\u00b0 apart", rows[symbol])
            # (pressed against the floor they come out up to two degrees under it: none is dropped for that)
            self.assertNotIn("Dropped", rows)

    def test_holds_nothing_at_a_bent_metallocene_whose_chlorides_stay_apart(self):
        # (Cp2ZrCl2: no floor at a metal with eta rings - their own holds keep the Cl off them - and its Cl-Zr-Cl
        #  still comes out as a bent metallocene's, about 97 degrees in crystal structures)
        import numpy as np
        block = EtaBound.zirconocene_dichloride()
        entry = self.worker.op_conformers({**held(block), "count": 10})["isomers"][0]
        for f in range(len(entry["frames"])):
            P = np.array(entry["frames"][f]).reshape(-1, 3)
            u, v = P[3] - P[0], P[4] - P[0]
            self.assertTrue(80 < math.degrees(math.acos(float(u @ v / np.linalg.norm(u) / np.linalg.norm(v)))) < 115)
        rows = {r["label"]: r["text"] for r in entry["how"]}
        self.assertNotIn("Dropped", rows)

    def test_gives_an_eta_complex_the_energies_of_the_model_it_was_optimised_in(self):
        # (Cp2ZrCl2, Ti standing in for Zr, its rings held; ferrocene, its rings held: each conformer that model's
        #  energy, in the order embedded - none the molecule's)
        energies = []
        optimised = self.worker.uff_with_metals

        def optimise(mol, ids, holds, iters, **kw):
            out = optimised(mol, ids, holds, iters, **kw)
            energies.append([e for _, e in out])
            return out

        self.worker.uff_with_metals = optimise
        try:
            zr = self.worker.op_conformers({**held(EtaBound.zirconocene_dichloride()), "count": 10})["isomers"][0]
            fe = self.worker.op_conformers({**held(EtaBound.ferrocene()), "count": 10})["isomers"][0]
        finally:
            self.worker.uff_with_metals = optimised
        self.assertTrue(zr["method"].endswith("; modelled: Ti for Zr, the \u03b7 rings held"), zr["method"])
        self.assertTrue(fe["method"].endswith("; modelled: the \u03b7 rings held"), fe["method"])
        for entry, model in zip((zr, fe), energies):
            self.assertNotIn("energies", entry)
            self.assertGreater(len(entry["frames"]), 1)
            self.assertEqual(entry["modelEnergies"], [e / self.worker.KCAL_PER_HARTREE for e in model])

    def test_holds_nothing_at_a_metal_with_an_eta2_ligand(self):
        # (Zeise's anion: the alkene's carbon and the cis Cl come near 71 degrees in real structures)
        entry = self.made("Cl[Pt-](Cl)(Cl)1CC1")
        rows = {r["label"]: r["text"] for r in entry["how"]}
        self.assertIn("no angle held between ligands: a ligand bound through atoms side by side", rows["Pt"])

@unittest.skipUnless(Chem, "RDKit is not installed here")
class EtaBound(unittest.TestCase):
    """A ring bound to a metal through all its atoms, written as the CTfile's multi-centre bond (a bond to a star
    at its centre, ENDPTS its atoms, ATTACH=ALL): held over its metal, its star at its centre, its cyclopentadienide
    counted as one - and no energies, the holds being no force field's."""

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("plugin_rdkit", WORKER)
        cls.worker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.worker)

    @staticmethod
    def ferrocene(radical=False):
        """Ferrocene as Meno writes it from a drawing: Fe 1, two Kekule rings of five carbons drawn neutral
        (2-6, 7-11), a star at each ring's centre (12, 13) - each ring's carbon with no double bond in it a CH2,
        or, from a Cp label, a CH with an unpaired electron."""
        import math
        rows, bonds = ["M  V30 1 Fe 0 0 0 0"], []
        for k, (base, y) in enumerate(((2, 1.5), (7, -1.5))):
            for i in range(5):
                rad = " RAD=2" if radical and i == 4 else ""
                rows.append(f"M  V30 {base + i} C {math.cos(2 * math.pi * i / 5):.4f} {y + 0.3 * math.sin(2 * math.pi * i / 5):.4f} 0 0{rad}")
            for i in range(5):
                bonds.append((2 if i in (0, 2) else 1, base + i, base + (i + 1) % 5))
        rows += ["M  V30 12 * 0 1.5 0 0", "M  V30 13 * 0 -1.5 0 0"]
        lines = [f"M  V30 {n + 1} {t} {a} {b}" for n, (t, a, b) in enumerate(bonds)]
        lines += ["M  V30 11 9 1 12 ENDPTS=(5 2 3 4 5 6) ATTACH=ALL", "M  V30 12 9 1 13 ENDPTS=(5 7 8 9 10 11) ATTACH=ALL"]
        return "\n".join(["", "  Meno", "", "  0  0  0     0  0            999 V3000", "M  V30 BEGIN CTAB", "M  V30 COUNTS 13 12 0 0 0",
                          "M  V30 BEGIN ATOM", *rows, "M  V30 END ATOM", "M  V30 BEGIN BOND", *lines, "M  V30 END BOND",
                          "M  V30 END CTAB", "M  END"])

    @staticmethod
    def zirconocene_dichloride():
        """Cp2ZrCl2 as Meno writes it from Zr with two Cp labels and two Cl: Zr 1, two stars (2, 3), two Cl (4, 5),
        each Cp's ring of five carbons (6-10, 11-15), drawn neutral with one carbon's electron unpaired."""
        import math
        rows = ["M  V30 1 Zr 0 0 0 0", "M  V30 2 * 0 2.47 0 0", "M  V30 3 * 0 -2.47 0 0", "M  V30 4 Cl 1.25 0.25 0 0", "M  V30 5 Cl 1.25 -0.25 0 0"]
        bonds = []
        for base, y in ((6, 2.5), (11, -2.5)):
            for i in range(5):
                rad = " RAD=2" if i == 0 else ""
                rows.append(f"M  V30 {base + i} C {math.cos(2 * math.pi * i / 5):.4f} {y + 0.5 * math.sin(2 * math.pi * i / 5):.4f} 0 0{rad}")
            for i in range(5):
                bonds.append((2 if i in (1, 3) else 1, base + i, base + (i + 1) % 5))
        lines = ["M  V30 1 9 1 2 ENDPTS=(5 6 7 8 9 10) ATTACH=ALL", "M  V30 2 9 1 3 ENDPTS=(5 11 12 13 14 15) ATTACH=ALL",
                 "M  V30 3 1 1 4", "M  V30 4 1 1 5"]
        lines += [f"M  V30 {n + 5} {t} {a} {b}" for n, (t, a, b) in enumerate(bonds)]
        return "\n".join(["", "  Meno", "", "  0  0  0     0  0            999 V3000", "M  V30 BEGIN CTAB", "M  V30 COUNTS 15 14 0 0 0",
                          "M  V30 BEGIN ATOM", *rows, "M  V30 END ATOM", "M  V30 BEGIN BOND", *lines, "M  V30 END BOND",
                          "M  V30 END CTAB", "M  END"])

    def made(self, block):
        # (as many as Meno sends a metallocene: nothing in it turns, and its rings are held)
        return self.worker.op_conformers({**held(block), "count": 10})["isomers"][0]

    def test_says_how_it_was_made_and_what_was_held(self):
        # (one line, with every structure: embedding, the force field, and what was held that is no term of it)
        entry = self.made(self.ferrocene())
        self.assertTrue(entry["method"].startswith("ETKDG v3 + UFF; restrained: "), entry["method"])
        self.assertIn("\u03b7 rings: metal\u2013ring atom distances", entry["method"])
        self.assertIn("rings \u2265 2.9 \u00c5 apart", entry["method"])
        # (a molecule of no metal: nothing held)
        plain = self.worker.op_conformers({**held(self.worker.op_from_smiles({"smiles": "CCO"})["molblock"]), "count": 10})["isomers"][0]
        self.assertEqual(plain["method"], "ETKDG v3 + MMFF94")

    def test_keeps_a_bent_metallocenes_rings_apart(self):
        # (Cp2ZrCl2's rings were let fold onto each other, 41 degrees apart at the metal: nothing kept them apart)
        import numpy as np
        entry = self.made(self.zirconocene_dichloride())
        self.assertEqual(entry["stars"], [1, 2])
        for frame in entry["frames"]:
            P = np.array(frame).reshape(-1, 3)
            near = min(float(np.linalg.norm(P[i] - P[j])) for i in range(5, 10) for j in range(10, 15))
            self.assertGreater(near, 2.8)
            a, b = P[1] - P[0], P[2] - P[0]
            self.assertGreater(float(np.degrees(np.arccos(a @ b / np.linalg.norm(a) / np.linalg.norm(b)))), 110.0)

    def test_holds_each_ring_over_its_metal_with_its_star_at_its_centre(self):
        import numpy as np
        for radical in (False, True):
            entry = self.made(self.ferrocene(radical))
            self.assertEqual(entry["stars"], [11, 12])
            for frame in entry["frames"]:
                P = np.array(frame).reshape(-1, 3)
                for star, ring in ((11, range(1, 6)), (12, range(6, 11))):
                    centre = P[list(ring)].mean(axis=0)
                    self.assertLess(float(np.linalg.norm(P[star] - centre)), 1e-3)
                    for c in ring:
                        self.assertAlmostEqual(float(np.linalg.norm(P[c] - P[0])), 2.06, delta=0.06)

    def test_counts_each_ring_as_a_cyclopentadienide_not_a_ch2_nor_a_radical(self):
        for radical in (False, True):
            entry = self.made(self.ferrocene(radical))
            els = [a["el"] for a in entry["atoms"]]
            self.assertEqual(els.count("H"), 10, radical)
            self.assertEqual(entry["atoms"][0]["charge"], 2)
            self.assertEqual(sum(a["charge"] for a in entry["atoms"][1:11]), -2)

    def test_gives_no_energies_and_says_why(self):
        entry = self.made(self.ferrocene())
        self.assertNotIn("energies", entry)
        rows = {r["label"]: r["text"] for r in entry["how"]}
        self.assertEqual(rows["Optimised"], "UFF, at most 2000 steps")
        self.assertIn("held, not modelled", rows["Energies"])


@unittest.skipUnless(Chem, "RDKit is not installed here")
class HalideBridged(unittest.TestCase):
    """Two metals bridged by two chlorides, as in [Pd(allyl)Cl]2: its Pd2Cl2 ring held together - UFF's angle at a
    chloride bound twice once pulled it 8 to 12 A apart - and made at all where RDKit's own bounds could not be."""

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("plugin_rdkit", WORKER)
        cls.worker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.worker)

    @staticmethod
    def block(atoms, bonds):
        rows = [f"M  V30 {n + 1} {el} {x:.4f} {y:.4f} 0 0{extra}" for n, (el, x, y, extra) in enumerate(atoms)]
        lines = [f"M  V30 {n + 1} {b}" for n, b in enumerate(bonds)]
        return "\n".join(["", "  Meno", "", "  0  0  0     0  0            999 V3000", "M  V30 BEGIN CTAB",
                          f"M  V30 COUNTS {len(atoms)} {len(bonds)} 0 0 0", "M  V30 BEGIN ATOM", *rows, "M  V30 END ATOM",
                          "M  V30 BEGIN BOND", *lines, "M  V30 END BOND", "M  V30 END CTAB", "M  END"])

    def drawn(self):
        """As drawn by hand: each allyl's three carbons bound to its Pd by a bond each."""
        atoms = [("Pd", -1.25, 0, ""), ("Pd", 1.25, 0, ""), ("Cl", 0, 1.125, ""), ("Cl", 0, -1.125, ""),
                 ("C", -2.625, 1.125, ""), ("C", -3.375, 0, ""), ("C", -2.625, -1.125, ""),
                 ("C", 2.625, 1.125, ""), ("C", 3.375, 0, ""), ("C", 2.625, -1.125, "")]
        bonds = ["1 1 3", "1 1 4", "1 2 3", "1 2 4", "2 5 6", "1 6 7", "1 1 5", "1 1 6", "1 1 7",
                 "2 8 9", "1 9 10", "1 2 8", "1 2 9", "1 2 10"]
        return self.block(atoms, bonds)

    def from_label(self):
        """As Meno writes it from the label [Pd(allyl)Cl]2: each allyl bound by one multi-centre bond, the
        chlorides' second bonds dative."""
        atoms = [("Pd", -1.9, 0.85, ""), ("C", -4.15, -0.45, ""), ("C", -5.65, -0.45, ""), ("C", -6.4, -1.75, " RAD=2"),
                 ("*", -5.4, -0.88, ""), ("Cl", 0, 1.75, ""), ("Pd", 1.9, 0.85, ""), ("C", 4.15, -0.45, ""),
                 ("C", 5.65, -0.45, ""), ("C", 6.4, -1.75, " RAD=2"), ("*", 5.4, -0.88, ""), ("Cl", 0, -0.05, "")]
        bonds = ["2 2 3", "1 3 4", "9 1 5 ENDPTS=(3 2 3 4) ATTACH=ALL", "1 1 6", "2 8 9", "1 9 10",
                 "9 7 11 ENDPTS=(3 8 9 10) ATTACH=ALL", "1 7 12", "9 6 7", "9 12 1"]
        return self.block(atoms, bonds)

    def check(self, entry, slack=0.1):
        import numpy as np
        els = [a["el"] for a in entry["atoms"]]
        pd = [i for i, e in enumerate(els) if e == "Pd"]
        cl = [i for i, e in enumerate(els) if e == "Cl"]
        heavy = [i for i, e in enumerate(els) if e not in ("H", "*")]
        for frame in entry["frames"]:
            P = np.array(frame).reshape(-1, 3)
            for m in pd:
                for x in cl:
                    self.assertAlmostEqual(float(np.linalg.norm(P[m] - P[x])), 2.27, delta=slack)
            self.assertLess(float(np.linalg.norm(P[pd[0]] - P[pd[1]])), 4.0)
            span = max(float(np.linalg.norm(P[i] - P[j])) for i in heavy for j in heavy)
            self.assertLess(span, 9.0)

    def test_keeps_the_dimer_drawn_by_hand_together(self):
        # (each allyl bound by three bonds to its Pd, five in all: UFF has no shape for that, and a conformer may come
        # out uneven - but held together, where every one had Pd-Cl 1.89 and 2.76 A)
        self.check(self.worker.op_conformers({**held(self.drawn()), "count": 4})["isomers"][0], slack=0.4)

    def test_makes_and_keeps_the_dimer_from_its_label_together(self):
        entry = self.worker.op_conformers({**held(self.from_label()), "count": 4})["isomers"][0]
        self.check(entry)
        import numpy as np
        P = np.array(entry["frames"][0]).reshape(-1, 3)
        for m, ring in ((0, (1, 2, 3)), (6, (7, 8, 9))):
            for c in ring:
                self.assertAlmostEqual(float(np.linalg.norm(P[m] - P[c])), 2.1, delta=0.15)


@unittest.skipUnless(Chem, "RDKit is not installed here")
class Configurations(unittest.TestCase):
    """Which stereoisomer each molecule in 3D is, read from its own geometry - held on cases whose answers are
    known, since RDKit marks FindPotentialStereo experimental: a change in a new RDKit is caught here, not
    inherited (docs/PLUGINS.md, *Configurations*)."""

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("plugin_rdkit", WORKER)
        cls.worker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.worker)

    def made(self, smiles, seed=11):
        """A MOL block of `smiles` in 3D, its configuration as the SMILES gives it."""
        from rdkit.Chem import AllChem

        mol = Chem.AddHs(Chem.MolFromSmiles(smiles))
        params = AllChem.ETKDGv3()
        params.randomSeed = seed
        self.assertEqual(AllChem.EmbedMolecule(mol, params), 0)
        return Chem.MolToMolBlock(mol)

    def configured(self, smiles):
        return self.worker.op_configurations({"molblocks": [self.made(smiles)]})["molecules"][0]

    def test_finds_the_elements_that_can_be_stereogenic_and_no_others(self):
        # (each case's answer by hand: how many centres and double bonds could be stereogenic)
        known = {
            "C[C@H]1CC[C@@H](C)CC1": ("trans-1,4-dimethylcyclohexane: each ring carbon carries cis/trans", 2, 0),
            "C[C@H]1CC[C@H](C)CC1": ("cis-1,4-dimethylcyclohexane", 2, 0),
            "C[C@H]1CCC[C@@H](C)C1": ("cis-1,3-dimethylcyclohexane", 2, 0),
            "CC1CCCCC1": ("methylcyclohexane: C1's two ring paths alike", 0, 0),
            "CC1(C)CCCCC1": ("1,1-dimethylcyclohexane", 0, 0),
            "CC=C": ("propene", 0, 0),
            "Clc1ccc(Cl)cc1": ("1,4-dichlorobenzene", 0, 0),
            "C[C@@H](O)[C@H](C)O": ("meso-2,3-butanediol: two centres, the molecule achiral", 2, 0),
            "C/C=C/C": ("(E)-2-butene", 0, 1),
        }
        for smiles, (what, centres, doubles) in known.items():
            got = self.configured(smiles)
            kinds = [e["kind"] for e in got["elements"]]
            self.assertEqual((kinds.count("centre"), kinds.count("double")), (centres, doubles), what)
            # (from 3D, every element the geometry fixes is given)
            self.assertTrue(all(e["specified"] for e in got["elements"]), what)

    def test_keys_two_molecules_alike_exactly_when_they_are_one_stereoisomer(self):
        def key(smiles, seed=11):
            return self.worker.op_configurations({"molblocks": [self.made(smiles, seed)]})["molecules"][0]["key"]

        # (one stereoisomer, two different geometries: one key)
        self.assertEqual(key("C[C@H]1CC[C@@H](C)CC1", 11), key("C[C@H]1CC[C@@H](C)CC1", 23))
        # (cis and trans; R and S; E and Z; meso and R,R: each pair two keys)
        for a, b in [
            ("C[C@H]1CC[C@H](C)CC1", "C[C@H]1CC[C@@H](C)CC1"),
            ("C[C@@H](O)CC", "C[C@H](O)CC"),
            ("C/C=C/C", "C/C=C\\C"),
            ("C[C@@H](O)[C@H](C)O", "C[C@@H](O)[C@@H](C)O"),
        ]:
            self.assertNotEqual(key(a), key(b), (a, b))

    def test_says_why_for_a_molecule_it_cannot_read_and_answers_the_rest(self):
        good = self.made("CC(O)CC")
        out = self.worker.op_configurations({"molblocks": ["not a MOL block", good]})["molecules"]
        self.assertIn("error", out[0])
        self.assertIn("key", out[1])


@unittest.skipUnless(Chem, "RDKit is not installed here")
class StereoRequests(unittest.TestCase):
    """What the plugin gives of a structure's stereo, and makes of it as asked (`stereo_elements`, `stereoisomers`,
    `conformers`): every element RDKit perceives and how it is drawn, none left out; the stereoisomers of what is
    unassigned, those that can be made in 3D - a bridgehead its rings fix gives one - the C=N bonds named passed by,
    at most as many as asked, refused whole or cut short as asked; and each configuration Meno gives, made RDKit's
    tags and back. What is left open, and what is done with it, are Meno's (lib/chem/stereoOpen)."""

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("plugin_rdkit", WORKER)
        cls.worker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.worker)

    def block(self, smiles, hydrogens=False, either=False):
        """`smiles` as a drawing: laid out in 2D, wedged where the SMILES gives a configuration - each double bond it
        gives none for drawn of either configuration, with `either`, as Meno writes one Generate made (CFG=2)."""
        from rdkit.Chem import AllChem

        mol = Chem.MolFromSmiles(smiles)
        if hydrogens:
            mol = Chem.AddHs(mol)
        AllChem.Compute2DCoords(mol)
        if either:
            for b in mol.GetBonds():
                if b.GetBondType() == Chem.BondType.DOUBLE and b.GetStereo() == Chem.BondStereo.STEREONONE and not b.IsInRing():
                    b.SetStereo(Chem.BondStereo.STEREOANY)
            return Chem.MolToV3KMolBlock(mol)
        return Chem.MolToMolBlock(mol)

    def open_of(self, block):
        """The centres and double bonds drawn without a configuration, or with one drawn as not known, by index."""
        found = self.worker.op_stereo_elements({"molblock": block})["elements"]
        left = [e for e in found if e["state"] != "specified"]
        return {"atoms": [e["at"] for e in left if e["kind"] == "centre"], "bonds": [e["at"] for e in left if e["kind"] == "double"]}

    def isomers(self, block, most=32, **asked):
        return self.worker.op_stereoisomers({"molblock": block, "open": self.open_of(block), "most": most, "inThreeD": True, **asked})

    def test_gives_every_element_and_how_it_is_drawn(self):
        # (butan-2-ol flat: its carbinol carbon not given; wedged: given; a wavy bond on it: drawn as not known)
        self.assertEqual(self.worker.op_stereo_elements({"molblock": self.block("CC(O)CC")}), {"read": True, "elements": [{"kind": "centre", "at": 1, "state": "unspecified"}]})
        self.assertEqual(self.worker.op_stereo_elements({"molblock": self.block("C[C@H](O)CC")})["elements"][0]["state"], "specified")
        from rdkit.Chem import AllChem

        mol = Chem.MolFromSmiles("CC(O)CC")
        AllChem.Compute2DCoords(mol)
        mol.GetBondBetweenAtoms(1, 2).SetBondDir(Chem.BondDir.UNKNOWN)
        self.assertEqual(self.worker.op_stereo_elements({"molblock": Chem.MolToMolBlock(mol)})["elements"][0]["state"], "unknown")
        # (a double bond of either configuration, as Meno writes one; a C=N whose E/Z is none of its own among them - which
        #  is Meno's to say)
        got = self.worker.op_stereo_elements({"molblock": self.block("CN=C(N)NCC(O)C", either=True)})["elements"]
        self.assertEqual(sorted((e["kind"], e["at"], e["state"]) for e in got), [("centre", 6, "unspecified"), ("double", 1, "unknown")])
        # (its parts, one after another)
        two = self.worker.op_stereo_elements({"molblocks": [self.block("CCO"), self.block("CC(O)CC")]})["elements"]
        self.assertEqual([e["at"] for e in two], [4])

    def test_says_what_it_cannot_read_or_make_sense_of(self):
        self.assertEqual(self.worker.op_stereo_elements({"molblocks": ["not a MOL block"]}), {"read": False})
        five = Chem.RWMol()
        n = five.AddAtom(Chem.Atom(7))
        for _ in range(5):
            five.AddBond(n, five.AddAtom(Chem.Atom(6)), Chem.BondType.SINGLE)
        mol = five.GetMol()
        mol.UpdatePropertyCache(strict=False)
        self.assertEqual(self.worker.op_stereo_elements({"molblock": Chem.MolToMolBlock(mol)}), {"read": True, "problem": "SANITIZE_PROPERTIES"})

    def test_reads_a_centre_as_rdkit_does_from_3d(self):
        # (the tag `configured` gives a centre from the sign of its neighbours' volume is the one RDKit reads from 3D:
        #  each centre of each structure, embedded three ways, its neighbours named in their bonds' order and turned)
        import numpy as np
        from rdkit.Chem import AllChem

        for smiles in ["C[C@H](O)CC", "C[C@@H](O)CC", "F[C@](Cl)(Br)I", "N[C@@H](C)C(=O)O", "C1CC[C@H](C)[C@@H](O)C1", "OC[C@H]1O[C@@H](O)[C@H](O)[C@@H](O)[C@@H]1O"]:
            for seed in range(3):
                made = Chem.AddHs(Chem.MolFromSmiles(smiles))
                AllChem.EmbedMolecule(made, randomSeed=seed)
                mol = Chem.RemoveHs(made)
                Chem.AssignStereochemistryFrom3D(mol, replaceExistingTags=True)
                pos = mol.GetConformer().GetPositions()
                flat = Chem.Mol(mol)
                for a in flat.GetAtoms():
                    a.SetChiralTag(Chem.ChiralType.CHI_UNSPECIFIED)
                for a in mol.GetAtoms():
                    if a.GetChiralTag() not in (Chem.ChiralType.CHI_TETRAHEDRAL_CW, Chem.ChiralType.CHI_TETRAHEDRAL_CCW):
                        continue
                    ns = self.worker.neighbours_of(a)
                    named = ns[1:] + ns[:1] if seed == 1 else ns[::-1] if seed == 2 else ns
                    u, v, w = (pos[n] - pos[a.GetIdx()] for n in named[:3])
                    sense = 1 if u.dot(np.cross(v, w)) > 0 else -1
                    got = self.worker.configured(flat, {"centres": [{"atom": a.GetIdx(), "neighbours": named, "sense": sense}]})
                    self.assertEqual(got.GetAtomWithIdx(a.GetIdx()).GetChiralTag(), a.GetChiralTag(), (smiles, seed, a.GetIdx()))

    def test_gives_each_stereoisomer_its_configuration_which_makes_it_again(self):
        block = self.block("OC(C=CC)C=CC")
        got = self.isomers(block)
        self.assertEqual(got["free"], False)
        self.assertEqual(len(got["isomers"]), 4)
        base = self.worker.read(block)
        for one in got["isomers"]:
            self.assertEqual(Chem.MolToSmiles(self.worker.configured(base, one["configured"])), one["smiles"])
        self.assertEqual(len({i["smiles"] for i in got["isomers"]}), 4)

    def test_a_cage_or_bridged_ring_its_rings_fix_is_one_way_only(self):
        for name, smiles, centres in [
            ("adamantane", "C1C2CC3CC1CC(C2)C3", 4),
            ("cubane", "C12C3C4C1C5C2C3C45", 8),
            ("norbornane", "C1CC2CCC1C2", 2),
            ("bicyclo[1.1.0]butane", "C1C2C1C2", 2),
        ]:
            block = self.block(smiles)
            # (its bridgeheads are open, as drawn - and give one stereoisomer that can be made, so there is nothing to choose)
            self.assertEqual(len(self.open_of(block)["atoms"]), centres, name)
            got = self.isomers(block)
            self.assertEqual((len(got["isomers"]), got["free"]), (1, False), name)

    def test_what_could_go_more_than_one_way_is_counted_so(self):
        # (camphor unwedged: its two enantiomers; 5-methylnorbornene, the methyl alone wedged: exo or endo, through the bridgeheads)
        for name, smiles in [("camphor", "CC1(C)C2CCC1(C)C(=O)C2"), ("5-methylnorbornene", "C[C@H]1CC2C=CC1C2"), ("2-butanol", "CC(O)CC")]:
            self.assertEqual(len(self.isomers(self.block(smiles))["isomers"]), 2, name)
        # (the same, every centre wedged: nothing open)
        self.assertEqual(self.open_of(self.block("C[C@@H]1C[C@@H]2C=C[C@H]1C2")), {"atoms": [], "bonds": []})

    def test_an_allenes_double_bonds_are_given_as_double_bonds_and_not_enumerated(self):
        # (an allene's axis is not one RDKit's enumeration gives: one, its two double bonds open - which is why Meno says
        #  the cumulated ones)
        block = self.block("CC=C=CC")
        self.assertEqual(self.open_of(block), {"atoms": [], "bonds": [1, 2]})
        self.assertEqual(len(self.isomers(block)["isomers"]), 1)

    def test_a_cage_no_stereoisomer_of_which_embeds_is_answered_free(self):
        # (2-methylbicyclo[1.1.1]pentane: its bridgeheads and the methyl's carbon open, and no stereoisomer RDKit gives of
        #  them embeds with its stereo held - made all the same, as the embedding places it)
        for hydrogens in (False, True):
            got = self.isomers(self.block("C1C2CC1C2C", hydrogens))
            self.assertEqual((got["isomers"], got["free"]), ([], True), hydrogens)
        made = self.worker.op_conformers({**held(self.block("C1C2CC1C2C")), "count": 1})["isomers"]
        self.assertEqual(len(made), 1)
        self.assertTrue(made[0]["frames"])
        # (prismane: free too)
        self.assertTrue(self.isomers(self.block("C12C3C4C1C3C24"))["free"])

    def test_works_out_what_embeds_once_for_a_structure_asked_about_again(self):
        # (asked twice, as the page asks what to make and then makes it: tried in 3D once - the same answer, and copies)
        block = self.block("CC1=CCC2CC1C2(C)C")
        calls = []
        real = self.worker.EnumerateStereoisomers
        self.worker.EMBEDDABLE.clear()
        self.worker.EnumerateStereoisomers = lambda *a, **k: calls.append(1) or real(*a, **k)
        try:
            first, again = self.isomers(block), self.isomers(block)
        finally:
            self.worker.EnumerateStereoisomers = real
        self.assertEqual(len(calls), 1)
        self.assertEqual(first, again)
        mol = self.worker.read(block)
        self.worker.embeddable(mol, [], 32)[0].SetProp("asked", "by one")
        self.assertFalse(self.worker.embeddable(mol, [], 32)[0].HasProp("asked"))

    #: Structures drawn with their double bonds open, and each of their stereoisomers: whether each double bond (its two
    #: atoms, and an atom bonded to each) is cis, the sense of the centre where there is one, and its SMILES, written by hand.
    EACH_WAY = {
        "but-2-ene": ("CC=CC", [(1, 2, 0, 3)], None, {(True,): r"C/C=C\C", (False,): "C/C=C/C"}),
        "but-2-enoic acid": ("CC=CC(=O)O", [(1, 2, 0, 3)], None, {(True,): r"C/C=C\C(=O)O", (False,): "C/C=C/C(=O)O"}),
        "stilbene": ("c1ccc(cc1)C=Cc1ccccc1", [(6, 7, 3, 8)], None, {(True,): r"c1ccccc1/C=C\c1ccccc1", (False,): "c1ccccc1/C=C/c1ccccc1"}),
        "1-phenylpropene": ("CC=Cc1ccccc1", [(1, 2, 0, 3)], None, {(True,): r"C/C=C\c1ccccc1", (False,): "C/C=C/c1ccccc1"}),
        "hexa-2,4-dienoic acid": (
            "CC=CC=CC(=O)O",
            [(1, 2, 0, 3), (3, 4, 2, 5)],
            None,
            {
                (True, True): r"C/C=C\C=C/C(=O)O",
                (True, False): r"C/C=C\C=C\C(=O)O",
                (False, True): r"C/C=C/C=C\C(=O)O",
                (False, False): "C/C=C/C=C/C(=O)O",
            },
        ),
        "cyclooctene": ("C1CCCC=CCC1", [(4, 5, 3, 6)], None, {(True,): r"C1CCC/C=C\CC1", (False,): "C1CCC/C=C/CC1"}),
        "acetaldehyde oxime": ("CC=NO", [(1, 2, 0, 3)], None, {(True,): r"C/C=N\O", (False,): "C/C=N/O"}),
        # (its centre R where the volume its neighbours - the alkene's carbon, O, CH3 - span is positive)
        "pent-3-en-2-ol": (
            "CC=CC(O)C",
            [(1, 2, 0, 3)],
            (3, (2, 4, 5)),
            {
                (True, 1): r"C/C=C\[C@H](O)C",
                (True, -1): r"C/C=C\[C@@H](O)C",
                (False, 1): "C/C=C/[C@H](O)C",
                (False, -1): "C/C=C/[C@@H](O)C",
            },
        ),
    }

    def marked(self, smiles, marks):
        """`smiles` as a drawing (`block`), its bonds of `marks`, each by its two atoms, drawn as not known, as Meno writes
        them (V3000, CFG=2): a single one wavy, from the first of its atoms, a double one crossed."""
        out, inside = [], False
        for line in Chem.MolToV3KMolBlock(Chem.MolFromMolBlock(self.block(smiles))).split("\n"):
            if line.startswith("M  V30 END BOND"):
                inside = False
            if inside:
                k, order, p, q = line.split()[2:6]
                line = f"M  V30 {k} {order} {p} {q}"
                for a, b in marks:
                    if {a + 1, b + 1} == {int(p), int(q)}:
                        line = f"M  V30 {k} {order} {a + 1} {b + 1} CFG=2"
            if line.startswith("M  V30 BEGIN BOND"):
                inside = True
            out.append(line)
        return "\n".join(out)

    def each_way(self, name, marks=None):
        """A structure of `EACH_WAY`, drawn once - with `marks`, those of its bonds drawn as not known (`marked`) - and each
        stereoisomer as Meno asks for it, by itself: the request, and the SMILES it is to give, as RDKit writes it."""
        smiles, doubles, centre, ways = self.EACH_WAY[name]
        block = self.block(smiles) if marks is None else self.marked(smiles, marks)
        mol = Chem.MolFromMolBlock(block)
        at = [mol.GetBondBetweenAtoms(a, b).GetIdx() for a, b, _, _ in doubles]
        out = []
        for way, by_hand in ways.items():
            given = {
                "centres": [{"atom": centre[0], "neighbours": list(centre[1]), "sense": way[-1]}] if centre else [],
                "doubles": [{"bond": k, "ends": [i, j], "cis": cis} for k, (_, _, i, j), cis in zip(at, doubles, way)],
            }
            asked = {"molblock": block, "configured": given, "open": {"atoms": [centre[0]] if centre else [], "bonds": at}, "most": 1, "inThreeD": True}
            out.append((asked, Chem.CanonSmiles(by_hand)))
        return out

    def test_each_stereoisomer_asked_for_by_itself_is_the_one_given(self):
        # (E and Z of one drawing are one MOL block: kept under it alone, the one asked second was given the first)
        for name, (_, doubles, centre, ways) in self.EACH_WAY.items():
            each = self.each_way(name)
            self.assertEqual(len({smiles for _, smiles in each}), 2 ** (len(doubles) + bool(centre)), name)
            for turn, order in (("in order", each), ("the other way about", each[::-1])):
                self.worker.EMBEDDABLE.clear()
                # (twice over: the second time as each was kept)
                for asked, smiles in order + order:
                    with self.subTest(name, turn=turn, smiles=smiles):
                        got = self.worker.op_stereoisomers(asked)["isomers"]
                        self.assertEqual([i["smiles"] for i in got], [smiles])
                        self.assertEqual([d["cis"] for d in got[0]["configured"]["doubles"]], [d["cis"] for d in asked["configured"]["doubles"]])
                with self.subTest(name, turn=turn):
                    self.assertEqual(len(self.worker.EMBEDDABLE), len(each))

    #: Drawings with some of their bonds drawn as not known, by the structure of `EACH_WAY` they are of: a wavy bond at either
    #: end of a double bond, from either of its atoms; a crossed double bond; a wavy bond at a centre, and one a centre and a
    #: double bond share.
    NOT_KNOWN = [
        ("but-2-ene", [(1, 0)]),
        ("but-2-enoic acid", [(1, 0)]),
        ("but-2-enoic acid", [(0, 1)]),
        ("but-2-enoic acid", [(2, 3)]),
        ("but-2-enoic acid", [(1, 2)]),
        ("stilbene", [(6, 3)]),
        ("hexa-2,4-dienoic acid", [(2, 3)]),
        ("hexa-2,4-dienoic acid", [(1, 0), (4, 5)]),
        ("pent-3-en-2-ol", [(1, 2), (3, 4)]),
        ("pent-3-en-2-ol", [(3, 2)]),
        ("pent-3-en-2-ol", [(2, 3)]),
        ("pent-3-en-2-ol", [(1, 0), (3, 5)]),
    ]

    def test_each_one_asked_for_of_a_drawing_that_says_not_known_has_what_it_was_given(self):
        # (a wavy bond kept by RDKit over what was given: E and Z both came back as neither, and R and S as one of the two)
        for name, marks in self.NOT_KNOWN:
            each = self.each_way(name, marks)
            block = each[0][0]["molblock"]
            for asked, smiles in each:
                with self.subTest(name, marks=marks, smiles=smiles):
                    got = self.worker.op_stereoisomers({**asked, "drawings": True})["isomers"]
                    self.assertEqual([i["smiles"] for i in got], [smiles])
                    self.assertEqual(Chem.MolToSmiles(Chem.MolFromMolBlock(got[0]["molblock"])), smiles)
            with self.subTest(name, marks=marks, asked="all at once"):
                got = self.worker.op_stereoisomers({"molblock": block, "open": each[0][0]["open"], "most": 32, "inThreeD": True})
                self.assertEqual(sorted(i["smiles"] for i in got["isomers"]), sorted(smiles for _, smiles in each))
            with self.subTest(name, marks=marks, asked="one more than are taken"):
                most = len(each) - 1
                self.assertEqual(self.worker.op_stereoisomers({"molblock": block, "most": most, "whole": True})["tooMany"]["counted"], len(each))

    def test_what_is_given_beside_what_is_left_open_leaves_it_open(self):
        # (a wavy bond between a centre and a double bond, one of the two given: the other still goes both ways)
        block = self.marked("CC=CC(O)C", [(3, 2)])
        asked = lambda **given: sorted(i["smiles"] for i in self.worker.op_stereoisomers({"molblock": block, "configured": {"centres": [], "doubles": [], **given}, "most": 32, "inThreeD": True})["isomers"])
        ways = lambda *smiles: sorted(map(Chem.CanonSmiles, smiles))
        self.assertEqual(asked(centres=[{"atom": 3, "neighbours": [2, 4, 5], "sense": 1}]), ways(r"C/C=C\[C@H](O)C", "C/C=C/[C@H](O)C"))
        self.assertEqual(asked(doubles=[{"bond": 1, "ends": [0, 3], "cis": False}]), ways("C/C=C/[C@@H](O)C", "C/C=C/[C@H](O)C"))
        # (and so in one made in 3D of it as given: the double bond left open said to have no configuration)
        base = self.worker.read(block)
        got = self.worker.configured(base, {"centres": [{"atom": 3, "neighbours": [2, 4, 5], "sense": 1}]})
        self.assertEqual(Chem.MolToSmiles(got), Chem.CanonSmiles("CC=C[C@H](O)C"))

    def test_the_conformers_of_each_stereoisomer_asked_for_are_its_own(self):
        for name, marks in (("but-2-enoic acid", None), ("pent-3-en-2-ol", None), ("but-2-enoic acid", [(1, 0)]), ("pent-3-en-2-ol", [(3, 2)])):
            each = self.each_way(name, marks)
            block = each[0][0]["molblock"]
            for order in (each, each[::-1]):
                made = self.worker.op_conformers({**held(block), "isomers": [asked["configured"] for asked, _ in order], "count": 2})["isomers"]
                with self.subTest(name, marks=marks):
                    self.assertEqual([m["smiles"] for m in made], [smiles for _, smiles in order])
                    for one, (_, smiles) in zip(made, order):
                        for frame in one["frames"]:
                            self.assertEqual(self.read_from_3d(one, frame), smiles)

    def read_from_3d(self, made, frame):
        """The SMILES of a conformer, its stereo read from where its atoms are."""
        mol = Chem.RWMol()
        for a in made["atoms"]:
            mol.AddAtom(Chem.Atom(a["el"]))
        for b in made["bonds"]:
            mol.AddBond(b["a1"], b["a2"], {1: Chem.BondType.SINGLE, 2: Chem.BondType.DOUBLE, 3: Chem.BondType.TRIPLE}[b["order"]])
        mol = mol.GetMol()
        conf = Chem.Conformer(mol.GetNumAtoms())
        for i in range(mol.GetNumAtoms()):
            conf.SetAtomPosition(i, frame[3 * i : 3 * i + 3])
        mol.AddConformer(conf)
        Chem.SanitizeMol(mol)
        Chem.AssignStereochemistryFrom3D(mol)
        return Chem.MolToSmiles(Chem.RemoveHs(mol))

    def test_a_double_bond_its_ring_holds_cis_is_one_way_only(self):
        # (cycloheptene: Z alone, no double bond of either configuration in a ring of seven)
        block = self.block("C1CCC=CCC1")
        self.assertEqual(self.open_of(block), {"atoms": [], "bonds": []})
        self.assertEqual(len(self.isomers(block)["isomers"]), 1)

    def test_what_tells_two_stereoisomers_apart_is_all_held(self):
        # (each pair of one drawing: a double bond's two ways, an axis's, a centre's, a metal's arrangement)
        held_of = self.worker.stereo_held
        base = self.worker.read(self.block("CC=CC"))
        ways = [self.worker.configured(base, {"doubles": [{"bond": 1, "ends": [0, 3], "cis": cis}]}) for cis in (True, False)]
        self.assertNotEqual(*map(held_of, ways))
        # (cis of one atom is trans of the other on that end)
        base = self.worker.read(self.block("CC(F)=CC"))
        named = [self.worker.configured(base, {}) for _ in range(2)]
        for mol, end in zip(named, (0, 2)):
            mol.GetBondWithIdx(2).SetStereoAtoms(end, 4)
            mol.GetBondWithIdx(2).SetStereo(Chem.BondStereo.STEREOCIS)
        self.assertNotEqual(*map(held_of, named))
        axis = self.worker.read(self.block("Cc1cccc(Cl)c1-c1c(C)cccc1Cl"))
        turned = [Chem.Mol(axis) for _ in range(2)]
        for mol, way in zip(turned, (Chem.BondStereo.STEREOATROPCW, Chem.BondStereo.STEREOATROPCCW)):
            mol.GetBondBetweenAtoms(7, 8).SetStereo(way)
        self.assertNotEqual(*map(held_of, turned))
        self.assertNotEqual(*(held_of(Chem.MolFromSmiles(s)) for s in ("C[C@H](O)CC", "C[C@@H](O)CC")))
        self.assertNotEqual(*(held_of(Chem.MolFromSmiles(s)) for s in ("Cl[Pt@SP1](Cl)(N)N", "Cl[Pt@SP2](Cl)(N)N")))

    def test_a_c_n_named_is_passed_by_and_left_as_it_came(self):
        # (the guanidine a Generate made: 2 for its stereocentre, not 4 - its C=N, named, held while the rest are given)
        block = self.block("CN=C(N)NCC(O)c1ccc(OC(F)F)cc1", either=True)
        got = self.worker.op_stereoisomers({"molblock": block, "open": {"atoms": [6], "bonds": []}, "notEnumerated": [1], "most": 32, "inThreeD": True})
        self.assertEqual(sorted(i["smiles"] for i in got["isomers"]), ["CN=C(N)NC[C@@H](O)c1ccc(OC(F)F)cc1", "CN=C(N)NC[C@H](O)c1ccc(OC(F)F)cc1"])
        # (not named: given each way)
        self.assertEqual(len(self.worker.op_stereoisomers({"molblock": block, "open": {"atoms": [6], "bonds": [1]}, "most": 32, "inThreeD": True})["isomers"]), 4)
        # (and made in 3D with it as the embedding places it)
        made = self.worker.op_conformers({**held(block), "isomers": [i["configured"] for i in got["isomers"]], "count": 1})["isomers"]
        self.assertEqual(len(made), 2)

    def test_refuses_whole_past_the_most_without_making_them_all(self):
        got = self.isomers(self.block("CC(O)C(O)C(O)C(O)C(O)C(O)C"), whole=True)
        self.assertEqual(got, {"tooMany": {"counted": 33, "bound": 64}})
        # (not whole: the first so many)
        self.assertEqual(len(self.isomers(self.block("CC(O)C(O)C(O)C(O)C(O)C(O)C"), most=8)["isomers"]), 8)
        # (twenty stereocentres left open: a million stereoisomers, never each made to be counted - a Generate's
        #  glycolipid, twenty left open, timed the step out counting them all for some 165 s)
        started = time.monotonic()
        got = self.isomers(self.block("C" + "CC(O)" * 20 + "CN"), whole=True)
        self.assertLess(time.monotonic() - started, 20)
        self.assertEqual(got, {"tooMany": {"counted": 33, "bound": 1048576}})

    def test_answers_too_long_past_the_time_given_and_keeps_nothing_of_it(self):
        # (stereoisomers slow to try in 3D - made so here, a fifth of a second each - past the time given)
        worker = self.worker
        enumerate_as_is = worker.EnumerateStereoisomers

        def slow(mol, options=None):
            for isomer in enumerate_as_is(mol, options=options):
                time.sleep(0.2)
                yield isomer

        worker.EnumerateStereoisomers = slow
        try:
            got = self.isomers(self.block("CC(O)C(N)CC(F)CC"), withinMs=300)
        finally:
            worker.EnumerateStereoisomers = enumerate_as_is
        self.assertEqual(got, {"tooLong": True})
        # (not kept as worked out: given time, it is made whole)
        self.assertEqual(len(self.isomers(self.block("CC(O)C(N)CC(F)CC"), withinMs=60000)["isomers"]), 8)

    def test_gives_each_as_a_drawing_where_asked(self):
        got = self.isomers(self.block("CC(O)CC"), drawings=True)
        for one in got["isomers"]:
            self.assertEqual(Chem.MolToSmiles(Chem.MolFromMolBlock(one["molblock"])), one["smiles"])
        self.assertNotIn("molblock", self.isomers(self.block("CC(O)CC"))["isomers"][0])

    def test_makes_the_conformers_of_each_configuration_given(self):
        block = self.block("CC(O)C(N)C")
        got = self.isomers(block)
        made = self.worker.op_conformers({**held(block), "isomers": [i["configured"] for i in got["isomers"]], "count": 2})["isomers"]
        self.assertEqual([m["smiles"] for m in made], [i["smiles"] for i in got["isomers"]])
        self.assertEqual(len({tuple(sorted(m["cip"]["atoms"].items())) for m in made}), 4)
        # (none given: the structure as drawn)
        self.assertEqual(len(self.worker.op_conformers({**held(block), "count": 2})["isomers"]), 1)


def drawn(atoms, bonds):
    """A structure drawn flat as Meno writes one, a V2000 MOL block: `atoms` (element, x, y), `bonds` (atom, atom,
    order, and a wedge - 1 a wedge, 6 hashes - narrow at its first atom), atoms numbered from 0."""
    lines = ["", "  hand-drawn", "", f"{len(atoms):3d}{len(bonds):3d}  0  0  0  0  0  0  0  0999 V2000"]
    lines += [f"{x:10.4f}{y:10.4f}{0:10.4f} {el:<3} 0  0  0  0  0  0  0  0  0  0  0  0" for el, x, y in atoms]
    lines += [f"{a + 1:3d}{b + 1:3d}{order:3d}{(rest or [0])[0]:3d}" for a, b, order, *rest in bonds]
    return "\n".join(lines + ["M  END"])


def biaryl(wedge):
    """6,6'-Dichloro-2,2'-dimethylbiphenyl drawn flat, its biaryl bond C1-C1' (atoms 0 and 6) across the page, each
    ring's C2 (1 and 7, each with its methyl) above it and C6 (5 and 11, each with its Cl) below: wedged (1) or hashed
    (6) from C1 to C2. Wedged, C2 stands out of the page and the other ring in it, so that the torsion C2-C1-C1'-C2'
    is negative (hand-derived: with C2 at (-0.5, 0.75, 0.43), that from (1.5, 0.87, 0) is -30 degrees) - the axis Meno
    reads of it: atoms 0 and 6, refs 1 and 7, sense -1. The same drawing as Meno's own tests have (its
    chem/testdata/axesDrawn `biarylWedged`)."""
    atoms = [("C", 0, 0), ("C", -0.5, 0.866), ("C", -1.5, 0.866), ("C", -2, 0), ("C", -1.5, -0.866), ("C", -0.5, -0.866)]
    atoms += [("C", 1, 0), ("C", 1.5, 0.866), ("C", 2.5, 0.866), ("C", 3, 0), ("C", 2.5, -0.866), ("C", 1.5, -0.866)]
    atoms += [("C", 0, 1.732), ("Cl", 0, -1.732), ("C", 1, 1.732), ("Cl", 1, -1.732)]
    bonds = [(0, 1, 1, wedge), (1, 2, 2), (2, 3, 1), (3, 4, 2), (4, 5, 1), (5, 0, 2)]
    bonds += [(6, 7, 1), (7, 8, 2), (8, 9, 1), (9, 10, 2), (10, 11, 1), (11, 6, 2), (0, 6, 1)]
    bonds += [(1, 12, 1), (5, 13, 1), (7, 14, 1), (11, 15, 1)]
    return drawn(atoms, bonds)


#: Methyl N-(2-hydroxypropyl)-N-methylcarbamate drawn flat, wedged from its N (atom 4) to its CH2 (atom 3) - an N of
#: three bonds that is no stereocentre, read by RDKit as stating an axis of the N-C(=O) bond beside it (atoms 4 and
#: 6) - and its CH(OH) (atom 1) left open.
CARBAMATE_WEDGED_AT_N = drawn(
    [("C", 0, 0), ("C", 0.866, 0.5), ("O", 0.866, 1.5), ("C", 1.732, 0), ("N", 2.598, 0.5), ("C", 2.598, 1.5), ("C", 3.464, 0), ("O", 3.464, -1), ("O", 4.33, 0.5), ("C", 5.196, 0)],
    [(0, 1, 1), (1, 2, 1), (1, 3, 1), (4, 3, 1, 1), (4, 5, 1), (4, 6, 1), (6, 7, 2), (6, 8, 1), (8, 9, 1)],
)


@unittest.skipUnless(Chem, "RDKit is not installed here")
class AxesGiven(unittest.TestCase):
    """The axes held in 3D are those Meno gives beside the structure (`axes`, by the block's atom numbers, each turned
    as Meno reads it from the drawing's wedges) and no others (`axes_given`): every axis read from the block's wedges
    is let go, so that a wedge Meno reads as stating none - at an N of three bonds that is no stereocentre - holds
    none, and a Meno that sends none has none held. Meno's say which way each turns: RDKit's tag for it is set from
    them, whichever neighbours Meno names."""

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("plugin_rdkit", WORKER)
        cls.worker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.worker)

    def axes_of(self, mol):
        return [(b.GetBeginAtomIdx(), b.GetEndAtomIdx()) for b in mol.GetBonds() if b.GetStereo() in self.worker.ATROPISOMERS]

    def torsions(self, iso, a, b, c, d):
        """Each frame's torsion a-b-c-d, in degrees, the frames made of the structure's atoms in the block's order."""
        from rdkit.Chem import rdMolTransforms
        from rdkit.Geometry import Point3D

        out = []
        for f in iso["frames"]:
            mol = Chem.RWMol()
            for _ in iso["atoms"]:
                mol.AddAtom(Chem.Atom(6))
            conf = Chem.Conformer(len(iso["atoms"]))
            for i in range(len(iso["atoms"])):
                conf.SetAtomPosition(i, Point3D(*f[3 * i : 3 * i + 3]))
            mol.AddConformer(conf)
            out.append(rdMolTransforms.GetDihedralDeg(mol.GetConformer(), a, b, c, d))
        return out

    def test_an_axis_the_wedges_state_to_rdkit_alone_is_let_go_and_the_structure_made(self):
        self.assertEqual(self.axes_of(Chem.MolFromMolBlock(CARBAMATE_WEDGED_AT_N)), [(4, 6)])
        self.assertEqual(self.axes_of(self.worker.read(CARBAMATE_WEDGED_AT_N)), [])
        none = {"centres": [], "doubles": []}
        got = self.worker.op_conformers({"molblock": CARBAMATE_WEDGED_AT_N, "isomers": [none], "count": 10, "options": {"threads": 1}})
        self.assertEqual(len(got["isomers"][0]["frames"]), 10)
        # (its stereoisomers, made in 3D: both of its centre left open)
        made = self.worker.op_stereoisomers({"molblock": CARBAMATE_WEDGED_AT_N, "open": {"atoms": [1], "bonds": []}, "notEnumerated": [], "most": 8, "inThreeD": True})
        self.assertEqual((len(made["isomers"]), made["free"]), (2, False))

    def test_none_given_none_is_held(self):
        # (a Meno that sends none: its drawn biaryl made either way, Meno choosing among them by their sense)
        self.assertEqual(self.axes_of(Chem.MolFromMolBlock(biaryl(1))), [(0, 6)])
        self.assertEqual(self.axes_of(self.worker.read(biaryl(1))), [])
        self.assertEqual(self.axes_of(self.worker.read(biaryl(1), axes=[])), [])

    def test_an_axis_given_is_held_turned_as_meno_says_whichever_neighbours_it_names(self):
        # (one configuration, named from either end and by either neighbour at each: the other neighbour turns it over)
        same = [
            {"atoms": [0, 6], "refs": [1, 7], "sense": -1},
            {"atoms": [6, 0], "refs": [7, 1], "sense": -1},
            {"atoms": [0, 6], "refs": [5, 7], "sense": 1},
            {"atoms": [0, 6], "refs": [1, 11], "sense": 1},
            {"atoms": [6, 0], "refs": [11, 5], "sense": -1},
        ]
        none = {"centres": [], "doubles": []}
        # (each as listed, the torsion C2-C1-C1'-C2' negative; each turned over, positive)
        for over, sense in ((1, -1), (-1, 1)):
            for axis in same:
                given = {**axis, "sense": axis["sense"] * over}
                # (the wedge drawn the other way round from what Meno says: Meno's held)
                for block in (biaryl(1), biaryl(6)):
                    got = self.worker.op_conformers({"molblock": block, "isomers": [none], "axes": [given], "count": 4, "options": {"threads": 1}})
                    torsions = self.torsions(got["isomers"][0], 1, 0, 6, 7)
                    self.assertEqual(len(torsions), 4)
                    self.assertTrue(all(t * sense > 0 for t in torsions), (given, torsions))

    def test_an_allenes_axis_is_not_held_and_a_neighbour_not_on_its_end_is_refused(self):
        from rdkit.Chem import AllChem

        allene = Chem.MolFromSmiles("CC=C=CC")
        AllChem.Compute2DCoords(allene)
        block = Chem.MolToMolBlock(allene)
        self.assertEqual(self.axes_of(self.worker.read(block, axes=[{"atoms": [1, 3], "refs": [0, 4], "sense": 1}])), [])
        with self.assertRaisesRegex(ValueError, "atom 2 is not bonded to atom 0"):
            self.worker.read(biaryl(1), axes=[{"atoms": [0, 6], "refs": [2, 7], "sense": 1}])


@unittest.skipUnless(Chem, "RDKit is not installed here")
class StructureSteps(unittest.TestCase):
    """Steps on structures drawn (`op_run`), and the facts *Check structures* decides on: each structure kept as
    drawn, with what is worked out of it, or set aside saying why - never one changed."""

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("plugin_rdkit", WORKER)
        cls.worker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.worker)

    def entry(self, smiles, radical_on=None):
        """A structure as Meno gives one: a MOL block for each of its parts, laid out in 2D, wedged as the SMILES says
        - an atom given an unpaired electron where `radical_on` says."""
        from rdkit.Chem import AllChem

        mol = Chem.MolFromSmiles(smiles)
        if radical_on is not None:
            mol = Chem.RWMol(mol)
            atom = mol.GetAtomWithIdx(radical_on)
            atom.SetNumRadicalElectrons(1)
            atom.SetNumExplicitHs(max(atom.GetTotalNumHs() - 1, 0))
            atom.SetNoImplicit(True)
            mol = mol.GetMol()
            Chem.SanitizeMol(mol)
        blocks = []
        for part in Chem.GetMolFrags(mol, asMols=True):
            AllChem.Compute2DCoords(part)
            # (RDKit lays a lone atom out nowhere - NaN - where Meno draws it somewhere: at the origin, here)
            conf = part.GetConformer()
            for i in range(part.GetNumAtoms()):
                if math.isnan(conf.GetAtomPosition(i).x):
                    conf.SetAtomPosition(i, (0.0, 0.0, 0.0))
            blocks.append(Chem.MolToMolBlock(part))
        return {"molblocks": blocks}

    def run_step(self, step, entries, options=None):
        return self.worker.op_run({"step": step, "entries": entries, "options": options or {}, "holds": "structures"})["structures"]

    def facts(self, entries):
        return self.worker.op_structure_facts({"structures": entries})["structures"]

    def test_gives_check_structures_the_facts_it_decides_on(self):
        # (Check structures is Meno's - workflow/checkStructures - on these: parts, an atom's charge and atomic number, unpaired electrons)
        ok, salt, proton, radical = self.facts([self.entry("CCO"), self.entry("C[NH3+].[Cl-]"), self.entry("[H+]"), self.entry("CC", radical_on=1)])
        self.assertEqual({a["part"] for a in ok["atoms"]}, {0})
        self.assertEqual(sorted({a["part"] for a in salt["atoms"]}), [0, 1])
        self.assertEqual([(a["z"], a["charge"]) for a in proton["atoms"]], [(1, 1)])
        self.assertEqual([a["radicals"] for a in radical["atoms"]], [0, 1])
        self.assertFalse(any(a["radicals"] for a in ok["atoms"]))

    def test_gives_an_atom_with_more_bonds_than_it_can_have_its_valence_and_most(self):
        five = Chem.RWMol()
        n = five.AddAtom(Chem.Atom(7))
        for _ in range(5):
            c = five.AddAtom(Chem.Atom(6))
            five.AddBond(n, c, Chem.BondType.SINGLE)
        from rdkit.Chem import AllChem

        mol = five.GetMol()
        mol.UpdatePropertyCache(strict=False)
        AllChem.Compute2DCoords(mol)
        [got] = self.facts([{"molblocks": [Chem.MolToMolBlock(mol)]}])
        self.assertEqual((got["atoms"][0]["el"], got["atoms"][0]["valence"], got["atoms"][0]["most"]), ("N", 5, 3))

    def test_descriptors_of_each_as_drawn_with_unit_and_how(self):
        got = self.run_step("descriptors", [self.entry("CC(=O)Nc1ccc(O)cc1"), self.entry("[H+]")])
        props = got[0]["properties"]
        # (paracetamol's, as RDKit 2026.03.6 works them out - its weight and polar surface area the published ones)
        self.assertEqual({k: (v["value"], v["unit"]) for k, v in props.items()}, {
            "mw": (151.165, "g/mol"), "logp": (1.3506, "none"), "tpsa": (49.33, "Å2"), "hbd": (2, "none"), "hba": (2, "none"), "rotatable": (1, "none"),
        })
        self.assertTrue(all(v["method"] for v in props.values()))
        self.assertEqual(got[0]["as"], "drawn")
        # (a lone proton, read as drawn: its weight and the rest, none chosen for it)
        self.assertEqual(got[1]["properties"]["mw"]["value"], 1.008)

    #: Molecules every descriptor is worked out of the same way whether they are drawn or in 3D: ordinary organics, an
    #: aromatic acid, an ion of either sign, a quaternary ammonium, a lone cation and anion, a zwitterion and its neutral
    #: form, sulfuric acid, a sulfonamide.
    BOTH_WAYS = [
        "CCO", "CC(=O)Oc1ccccc1C(=O)O", "CC(C)Cc1ccc(cc1)C(C)C(=O)O", "CC(=O)Nc1ccc(O)cc1", "Cn1cnc2c1c(=O)n(C)c(=O)n2C",
        "CC(C)C1CCC(C)CC1O", "c1ccccc1", "CCN(CC)CC", "OC(=O)C", "CC(=O)[O-]", "[NH4+]", "C[N+](C)(C)C", "[Na+]", "[Cl-]",
        "C(C(=O)[O-])[NH3+]", "NCC(=O)O", "c1ccc2ccccc2c1", "O", "CO", "CCOCC", "CC#N", "c1ccncc1", "C1CCNCC1", "CC(=O)N",
        "ClCCl", "FC(F)(F)C(=O)O", "CSC", "O=S(=O)(O)O", "CC(C)(C)O", "c1ccc(cc1)S(=O)(=O)N",
        # (and the smallest there are: dihydrogen, a proton and a hydride, each drawn somewhere)
        "[H][H]", "[H+]", "[H-]",
    ]

    #: Labelled molecules, each with its molar mass by hand: its isotopes' atomic masses (2H 2.0141018, 13C 13.0033548,
    #: 15N 15.0001089, 18O 17.9991596) with the standard atomic weights of the rest.
    LABELLED = {
        "[2H]O[2H]": 2 * 2.0141018 + 15.999,
        "[2H]c1c([2H])c([2H])c([2H])c([2H])c1[2H]": 6 * 12.011 + 6 * 2.0141018,
        "N[13C](N)=O": 13.0033548 + 4 * 1.008 + 2 * 14.007 + 15.999,
        "[2H]C(Cl)(Cl)Cl": 12.011 + 2.0141018 + 3 * 35.453,
        "[2H]OC([2H])([2H])[2H]": 12.011 + 4 * 2.0141018 + 15.999,
        "[2H][N+]([2H])([2H])[2H]": 14.007 + 4 * 2.0141018,
        "[15NH2]CC(=O)O": 15.0001089 + 2 * 12.011 + 5 * 1.008 + 2 * 15.999,
        "[18OH]c1ccccc1": 17.9991596 + 6 * 12.011 + 6 * 1.008,
        "CC(=O)O[2H]": 2 * 12.011 + 3 * 1.008 + 2 * 15.999 + 2.0141018,
    }

    def in_3d(self, smiles, seed=0xF00D):
        """A molecule in 3D as Meno gives one (`mol_of`): its atoms with their places and charges, its bonds by index
        with their orders - Kekule, as Meno's own model holds them - every hydrogen written out as an atom of its own."""
        from rdkit.Chem import AllChem

        mol = Chem.AddHs(Chem.MolFromSmiles(smiles))
        Chem.Kekulize(mol, clearAromaticFlags=True)
        if AllChem.EmbedMolecule(mol, randomSeed=seed) != 0:
            AllChem.Compute2DCoords(mol)
        conf = mol.GetConformer()
        atoms = []
        for i, a in enumerate(mol.GetAtoms()):
            at = conf.GetAtomPosition(i)
            atoms.append({"el": a.GetSymbol(), "x": float(at.x), "y": float(at.y), "z": float(at.z), "charge": a.GetFormalCharge()})
        bonds = [{"a1": b.GetBeginAtomIdx(), "a2": b.GetEndAtomIdx(), "order": int(round(b.GetBondTypeAsDouble()))} for b in mol.GetBonds()]
        for at, a in zip(atoms, mol.GetAtoms()):
            if a.GetIsotope():
                at["isotope"] = a.GetIsotope()
        return {"atoms": atoms, "bonds": bonds}

    def run_3d(self, entries, step="descriptors", holds="molecules"):
        return self.worker.op_run({"step": step, "entries": entries, "options": {}, "holds": holds})["entries"]

    def test_descriptors_from_3d_are_what_the_same_molecule_drawn_gives(self):
        # (none of the six reads where the atoms stand, so a molecule in 3D and the same molecule drawn answer alike -
        #  value, unit and how - for each of these, ions, a zwitterion and all)
        drawn = self.run_step("descriptors", [self.entry(s) for s in self.BOTH_WAYS])
        described = self.run_3d([self.in_3d(s) for s in self.BOTH_WAYS])
        self.assertEqual(len(described), len(self.BOTH_WAYS))
        for s, d, got in zip(self.BOTH_WAYS, drawn, described):
            self.assertEqual(got["properties"], d["properties"], s)
        # (and a conformer of the same molecule, embedded from another seed: the same again, geometry by geometry)
        other = self.run_3d([self.in_3d(s, seed=7) for s in self.BOTH_WAYS])
        for s, got, again in zip(self.BOTH_WAYS, described, other):
            self.assertEqual(again["properties"], got["properties"], s)

    def test_descriptors_from_3d_of_a_labelled_molecule_are_the_labelled_molecules(self):
        # (each isotope as Meno sends it on its atom: the labelled molar mass, worked out by hand, and every value the
        #  labelled molecule drawn gives - never the unlabelled one's)
        drawn = self.run_step("descriptors", [self.entry(s) for s in self.LABELLED])
        described = self.run_3d([self.in_3d(s) for s in self.LABELLED])
        for (s, mass), d, got in zip(self.LABELLED.items(), drawn, described):
            self.assertAlmostEqual(got["properties"]["mw"]["value"], mass, places=3, msg=s)
            self.assertEqual(got["properties"], d["properties"], s)

    #: Ethanol and acetic acid, each value of theirs by hand but the logP and polar surface (the table's sums: RDKit 2026.03.6): donors,
    #: acceptors (a carboxyl's OH is none by RDKit's count), rotatable bonds; and each as labelled, with how many H are D or T.
    COUNTED = {
        "CCO": ({"logp": -0.0014, "tpsa": 20.23, "hbd": 1, "hba": 1, "rotatable": 0}, 2 * 12.011 + 5 * 1.008 + 15.999 + 1.008,
                (("CCO", 0, 0), ("CCO[2H]", 1, 0), ("CCO[3H]", 0, 1), ("[2H]C([2H])([2H])CO", 3, 0), ("CCO[H]", 0, 0))),
        "CC(=O)O": ({"logp": 0.0909, "tpsa": 37.3, "hbd": 1, "hba": 1, "rotatable": 0}, 2 * 12.011 + 4 * 1.008 + 2 * 15.999,
                    (("CC(=O)O", 0, 0), ("CC(=O)O[2H]", 1, 0), ("CC(=O)O[3H]", 0, 1), ("[2H]C([2H])([2H])C(=O)O", 3, 0), ("CC(=O)O[H]", 0, 0))),
    }

    def drawn_whole(self, smiles):
        """A structure as Meno gives one, each hydrogen its SMILES writes an atom of the drawing."""
        from rdkit.Chem import AllChem

        p = Chem.SmilesParserParams()
        p.removeHs = False
        mol = Chem.MolFromSmiles(smiles, p)
        AllChem.Compute2DCoords(mol)
        return {"molblocks": [Chem.MolToV3KMolBlock(mol)]}

    def test_a_deuterium_or_a_tritium_is_counted_as_a_hydrogen_and_weighed_as_itself(self):
        for counts, mass, written in self.COUNTED.values():
            for smiles, d, t in written:
                [drawn] = self.run_step("descriptors", [self.drawn_whole(smiles)])
                [made] = self.run_3d([self.in_3d(smiles)])
                for way, props in (("drawn", drawn["properties"]), ("3D", made["properties"])):
                    self.assertEqual({k: v["value"] for k, v in props.items() if k != "mw"}, counts, (smiles, way))
                    # (2H 2.0141018, 3H 3.0160493)
                    self.assertAlmostEqual(props["mw"]["value"], mass + d * (2.0141018 - 1.008) + t * (3.0160493 - 1.008), places=2, msg=(smiles, way))
        # (heavy water is water, D2 is H2, a lone deuteron a lone ion)
        got = [self.run_step("descriptors", [self.drawn_whole(s)])[0]["properties"] for s in ("[2H]O[2H]", "O", "[2H][2H]", "[H][H]", "[2H+]")]
        without_mw = [{k: v["value"] for k, v in g.items() if k != "mw"} for g in got]
        self.assertEqual((without_mw[0], without_mw[2]), (without_mw[1], without_mw[3]))
        self.assertEqual(without_mw[4]["not_given"], "logp: not defined for a lone ion")
        self.assertAlmostEqual(got[0]["mw"]["value"], 20.027, places=2)

    def test_no_logp_with_an_atom_its_table_has_no_value_of_saying_which(self):
        for smiles, el in (("Cl[Pt](Cl)(<-[NH3])<-[NH3]", "Pt"), ("CCCC[Zn]CCCC", "Zn"), ("C[Gd](C)C", "Gd"), ("C[Zn]C[Pd]C", "Pd or Zn")):
            [drawn] = self.run_step("descriptors", [self.drawn_whole(smiles)])
            props = drawn["properties"]
            self.assertNotIn("logp", props, smiles)
            self.assertEqual((props["not_given"]["value"], props["not_given"]["unit"]), (f"logp: not defined for a structure with {el}", "none"))
            self.assertEqual(sorted(props), sorted(["hba", "hbd", "mw", "not_given", "rotatable", "tpsa"]))
        # (from 3D the same)
        [made] = self.run_3d([self.in_3d("CCCC[Zn]CCCC")])
        self.assertEqual(made["properties"]["not_given"]["value"], "logp: not defined for a structure with Zn")
        # (one it has a value of: the p block's row, and an ion's)
        for smiles in ("CB(O)O", "C[Si](C)(C)C", "C[Se]C", "CI", "[Na+].CC(=O)[O-]"):
            [drawn] = self.run_step("descriptors", [self.drawn_whole(smiles)])
            self.assertIn("logp", drawn["properties"], smiles)
            self.assertNotIn("not_given", drawn["properties"], smiles)
        # (and its polar surface is the N and O's, by its method: cisplatin's two ammines')
        self.assertGreater(self.run_step("descriptors", [self.drawn_whole("Cl[Pt](Cl)(<-[NH3])<-[NH3]")])[0]["properties"]["tpsa"]["value"], 50)

    def test_a_molecule_in_3d_is_read_with_every_mark_its_atoms_carry(self):
        # (element, charge, isotope and unpaired electrons, atom by atom, as the entry gives them - and none on an atom it gives none)
        given = [
            {"el": "C", "isotope": 13, "radical": "doublet"}, {"el": "H", "isotope": 2}, {"el": "H", "isotope": 3},
            {"el": "N", "charge": 1}, {"el": "H"}, {"el": "H"}, {"el": "H"},
        ]
        entry = {
            "atoms": [{**a, "x": 1.1 * i, "y": 0.4 * (i % 3), "z": 0.2 * (i % 2)} for i, a in enumerate(given)],
            "bonds": [{"a1": 0, "a2": 1, "order": 1}, {"a1": 0, "a2": 2, "order": 1}, {"a1": 0, "a2": 3, "order": 1}, *[{"a1": 3, "a2": k, "order": 1} for k in (4, 5, 6)]],
        }
        got = [(a.GetSymbol(), a.GetIsotope(), a.GetFormalCharge(), a.GetNumRadicalElectrons()) for a in self.worker.mol_of(entry).GetAtoms()]
        self.assertEqual(got, [("C", 13, 0, 1), ("H", 2, 0, 0), ("H", 3, 0, 0), ("N", 0, 1, 0), ("H", 0, 0, 0), ("H", 0, 0, 0), ("H", 0, 0, 0)])

    def test_a_search_from_3d_keeps_a_configuration_that_an_isotope_makes(self):
        # (1-deuterioethanol, a stereocentre by its deuterium alone: each conformer of either hand is of that hand)
        for smiles in ("C[C@@H]([2H])O", "C[C@H]([2H])O"):
            entry = self.in_3d(smiles)
            made = self.worker.conformers(self.worker.mol_of(entry), count=20)
            self.assertEqual([a["el"] for a in made["atoms"]], [a["el"] for a in entry["atoms"]])
            hands = set()
            for f in made["frames"]:
                atoms = [{**a, "x": f[3 * i], "y": f[3 * i + 1], "z": f[3 * i + 2]} for i, a in enumerate(entry["atoms"])]
                hands.add(Chem.MolToSmiles(Chem.RemoveHs(self.worker.mol_of({**entry, "atoms": atoms}))))
            self.assertEqual(hands, {Chem.MolToSmiles(Chem.MolFromSmiles(smiles))})

    def test_a_force_field_takes_a_labelled_molecule_as_the_same_molecule(self):
        # (a potential energy knows no isotope: where a label makes no stereocentre, the same conformers and energies, and the
        #  same minimisation with a restraint held)
        labelled = self.in_3d("[2H]C([2H])([2H])CCO")
        plain = {**labelled, "atoms": [{k: v for k, v in a.items() if k != "isotope"} for a in labelled["atoms"]]}
        a, b = (self.worker.conformers(self.worker.mol_of(e), count=10) for e in (labelled, plain))
        self.assertEqual((a["frames"], a["energies"]), (b["frames"], b["energies"]))
        held = [{"kind": "distance", "atoms": [0, 6], "value": 3.0, "strength": 100.0}]
        self.assertEqual(self.worker.minimised(self.worker.mol_of(labelled), held), self.worker.minimised(self.worker.mol_of(plain), held))

    def test_descriptors_from_3d_count_the_molecule_not_its_written_out_hydrogens(self):
        # (hand counts, from the definitions: ethanol's one donor (the OH) and one acceptor (its O), no rotatable bond -
        #  the strict count takes neither a terminal bond to hydrogen nor the C-OH; aspirin's one donor, three acceptors
        #  (the two carbonyl oxygens and the ester's), two rotatable bonds (the ester's C-O and the acid's C-C). Written
        #  out as atoms of their own, the hydrogens would make the O-H a rotatable bond and the acid's OH an acceptor more)
        ethanol, aspirin = self.run_3d([self.in_3d("CCO"), self.in_3d("CC(=O)Oc1ccccc1C(=O)O")])
        self.assertEqual({k: v["value"] for k, v in ethanol["properties"].items() if k in ("hbd", "hba", "rotatable")}, {"hbd": 1, "hba": 1, "rotatable": 0})
        self.assertEqual({k: v["value"] for k, v in aspirin["properties"].items() if k in ("hbd", "hba", "rotatable")}, {"hbd": 1, "hba": 3, "rotatable": 2})
        # (and the weights, summed by hand from the standard atomic weights: C2H6O and C9H8O4)
        self.assertAlmostEqual(ethanol["properties"]["mw"]["value"], 2 * 12.011 + 6 * 1.008 + 15.999, places=3)
        self.assertAlmostEqual(aspirin["properties"]["mw"]["value"], 9 * 12.011 + 8 * 1.008 + 4 * 15.999, places=3)
        # (each value says its unit and how it was worked out, as the step on structures drawn does)
        self.assertEqual({k: v["unit"] for k, v in ethanol["properties"].items()}, {"mw": "g/mol", "logp": "none", "tpsa": "Å2", "hbd": "none", "hba": "none", "rotatable": "none"})
        self.assertTrue(all(v["method"] for v in ethanol["properties"].values()))

    def test_descriptors_from_3d_of_a_lone_ion_leave_out_its_logp_and_of_a_complex_count_its_coordination_bonds(self):
        sodium, ammine = self.run_3d([
            {"atoms": [{"el": "Na", "x": 0.0, "y": 0.0, "z": 0.0, "charge": 1}], "bonds": []},
            # (two ammines on copper, each by a coordination bond from the donor: RDKit holds them as dative bonds)
            {
                "atoms": [
                    {"el": "Cu", "x": 0.0, "y": 0.0, "z": 0.0, "charge": 2},
                    {"el": "N", "x": 2.0, "y": 0.0, "z": 0.0, "charge": 0}, *[{"el": "H", "x": 2.5, "y": 0.9 * k, "z": 0.3, "charge": 0} for k in range(3)],
                    {"el": "N", "x": -2.0, "y": 0.0, "z": 0.0, "charge": 0}, *[{"el": "H", "x": -2.5, "y": 0.9 * k, "z": 0.3, "charge": 0} for k in range(3)],
                ],
                "bonds": [
                    {"a1": 1, "a2": 0, "order": 1, "coordination": True}, *[{"a1": 1, "a2": 2 + k, "order": 1} for k in range(3)],
                    {"a1": 5, "a2": 0, "order": 1, "coordination": True}, *[{"a1": 5, "a2": 6 + k, "order": 1} for k in range(3)],
                ],
            },
        ])
        self.assertNotIn("logp", sodium["properties"])
        self.assertEqual(sodium["properties"]["not_given"]["value"], "logp: not defined for a lone ion")
        self.assertAlmostEqual(sodium["properties"]["mw"]["value"], 22.990, places=2)
        # (the complex as RDKit holds it: its weight the copper and its two ammines, Cu 63.546 + 2 x NH3)
        self.assertAlmostEqual(ammine["properties"]["mw"]["value"], 63.546 + 2 * (14.007 + 3 * 1.008), places=2)
        self.assertEqual((ammine["properties"]["hbd"]["value"], ammine["properties"]["hba"]["value"]), (2, 2))
        self.assertEqual(ammine["properties"]["not_given"]["value"], "logp: not defined for a structure with Cu")

    def test_an_entry_rdkit_cannot_make_sense_of_is_set_aside_in_its_own_words_the_rest_kept(self):
        five = {
            "atoms": [{"el": "N", "x": 0.0, "y": 0.0, "z": 0.0, "charge": 0}, *[{"el": "C", "x": 1.5 * k, "y": 1.5, "z": 0.0, "charge": 0} for k in range(5)]],
            "bonds": [{"a1": 0, "a2": 1 + k, "order": 1} for k in range(5)],
        }
        got = self.run_3d([self.in_3d("CCO"), five, {"atoms": [], "bonds": []}])
        self.assertIn("properties", got[0])
        for aside in got[1:]:
            self.assertNotIn("properties", aside)
            self.assertEqual(aside["kind"], "unreadable")
            self.assertTrue(aside["aside"])
        self.assertIn("no atoms", got[2]["aside"])
        # (nor does one whose values cannot be worked out, though its molecule reads: it alone, the rest kept)
        whole = self.worker.descriptors_of

        def no_values(mol):
            if mol.GetNumHeavyAtoms() == 1 and mol.GetAtomWithIdx(0).GetSymbol() == "O":
                raise ValueError("no value for it")
            return whole(mol)

        with unittest.mock.patch.object(self.worker, "descriptors_of", no_values):
            got = self.run_3d([self.in_3d("CCO"), self.in_3d("O"), self.in_3d("C")])
        self.assertEqual([g.get("aside") for g in got], [None, "no value for it", None])

    def test_no_step_runs_at_once_on_what_it_does_not_do(self):
        for step, holds in (("descriptors", "table"), ("descriptors", None), ("minimise", "molecules"), ("conformers", "structures")):
            with self.assertRaisesRegex(ValueError, "There is no step"):
                self.worker.op_run({"step": step, "entries": [], "options": {}, "holds": holds})

    def test_descriptors_of_a_lone_ion_leave_out_its_logp_saying_why(self):
        # (a lone atom or ion as Meno gives one - its valence written as none: Na+, Cl-, a sodium atom - has no logP of
        #  its own, Crippen's typing giving every one the same; its weight as any. Methane, a lone C with its H, has one)
        def lone(el, charge):
            chg = f" CHG={charge}" if charge else ""
            return {"molblocks": [
                "\n  Meno\n\n  0  0  0     0  0            999 V3000\nM  V30 BEGIN CTAB\nM  V30 COUNTS 1 0 0 0 0\nM  V30 BEGIN ATOM\n"
                f"M  V30 1 {el} 0.0000 0.0000 0 0{chg} VAL=-1\nM  V30 END ATOM\nM  V30 END CTAB\nM  END\n"
            ]}
        got = self.run_step("descriptors", [lone("Na", 1), lone("Cl", -1), lone("Na", 0), lone("Fe", 2), self.entry("C")])
        for g, mw in zip(got[:4], [22.99, 35.453, 22.99, 55.845]):
            props = g["properties"]
            self.assertNotIn("logp", props)
            self.assertEqual(props["not_given"]["value"], "logp: not defined for a lone ion")
            self.assertEqual(props["mw"]["value"], mw)
            self.assertEqual((props["tpsa"]["value"], props["hbd"]["value"]), (0.0, 0))
        self.assertIn("logp", got[4]["properties"])
        self.assertNotIn("not_given", got[4]["properties"])

@unittest.skipUnless(Chem, "RDKit is not installed here")
class SmilesStereoOpen(unittest.TestCase):
    """A SMILES read (`from_smiles`), and the elements its drawing gives no configuration (`stereo_elements`): what a
    paste of it is told is Meno's rule on these (lib/chem/stereoOpen), as a step refusing a structure for it has it."""

    #: Paclitaxel, every one of its eleven stereocentres given (as PubChem's isomeric SMILES of CID 36314 gives them).
    PACLITAXEL = (
        "CC1=C2[C@H](C(=O)[C@@]3([C@H](C[C@@H]4[C@]([C@H]3[C@@H]([C@@](C2(C)C)(C[C@@H]1OC(=O)[C@@H]([C@H](C5=CC=CC=C5)"
        "NC(=O)C6=CC=CC=C6)O)O)OC(=O)C7=CC=CC=C7)(CO4)OC(=O)C)O)C)OC(=O)C"
    )

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("plugin_rdkit", WORKER)
        cls.worker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.worker)

    def left(self, smiles):
        block = self.worker.op_from_smiles({"smiles": smiles})["molblock"]
        got = [e for e in self.worker.op_stereo_elements({"molblock": block})["elements"] if e["state"] != "specified"]
        return sum(e["kind"] == "centre" for e in got), sum(e["kind"] == "double" for e in got)

    def test_paclitaxel_given_whole_leaves_none_open_and_one_mark_short_leaves_one(self):
        self.assertEqual(self.left(self.PACLITAXEL), (0, 0))
        # (the side chain's phenyl-bearing centre given no configuration: ten of eleven, as a stereo-incomplete record has it)
        self.assertEqual(self.left(self.PACLITAXEL.replace("[C@H](C5=CC=CC=C5)", "C(C5=CC=CC=C5)")), (1, 0))

    def test_a_double_bond_given_no_configuration_is_one_left_open_and_nothing_stereogenic_none(self):
        self.assertEqual(self.left("CC=CC(=O)O"), (0, 1))
        self.assertEqual(self.left("C/C=C/C(=O)O"), (0, 0))
        self.assertEqual(self.left("CCO"), (0, 0))

@unittest.skipUnless(Chem, "RDKit is not installed here")
class CoordinationBonds(unittest.TestCase):
    """A coordination bond - a MOL block's type 9, a plugin entry's `coordination` - is RDKit's dative bond, taking no
    hydrogen from either end as Meno counts them; where RDKit cannot hold it, refused in words - never a hydrogen
    short, never a covalent single."""

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("plugin_rdkit", WORKER)
        cls.worker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.worker)

    @staticmethod
    def block(atoms, bonds):
        """A V3000 MOL block as Meno writes one: atoms (element, x, y, and a charge or none), bonds (type, from 1, to 1)."""
        lines = ["", "  Meno", "", "  0  0  0     0  0            999 V3000", "M  V30 BEGIN CTAB", f"M  V30 COUNTS {len(atoms)} {len(bonds)} 0 0 0", "M  V30 BEGIN ATOM"]
        lines += [f"M  V30 {i + 1} {el} {x} {y} 0 0{f' CHG={c}' if c else ''}" for i, (el, x, y, c) in enumerate(atoms)]
        lines += ["M  V30 END ATOM", "M  V30 BEGIN BOND"]
        lines += [f"M  V30 {i + 1} {t} {a} {b}" for i, (t, a, b) in enumerate(bonds)]
        lines += ["M  V30 END BOND", "M  V30 END CTAB", "M  END", ""]
        return "\n".join(lines)

    def formula(self, molblock):
        iso = self.worker.op_conformers({**held(molblock), "count": 2})["isomers"][0]
        return "".join(sorted(a["el"] for a in iso["atoms"]))

    def made(self, molblock):
        return self.worker.op_conformers({**held(molblock), "count": 2})["isomers"][0]

    def test_a_group_13_adduct_drawn_with_an_arrow_is_held_in_its_dipolar_form_its_charges_reported_as_drawn(self):
        # (H3N->BH3 as plain atoms: before 0.1.12 RDKit gave the B two hydrogens - H3N->BH2 - and 0.1.12 refused it)
        iso = self.made(self.block([("N", 0, 0, 0), ("B", 1.6, 0, 0)], [(9, 1, 2)]))
        self.assertEqual("".join(sorted(a["el"] for a in iso["atoms"])), "BHHHHHHN")
        self.assertEqual([a["charge"] for a in iso["atoms"]], [0] * 8)
        self.assertIn({"label": "Coordination bonds", "text": "N\u2192B computed as a single bond, N+ and B\u2212"}, iso["how"])
        n, b = iso["frames"][0][0:3], iso["frames"][0][3:6]
        self.assertTrue(1.5 < math.dist(n, b) < 1.8, math.dist(n, b))
        # (an alane, an ether's and a ketone's BF3, and Al2Cl6 drawn with its two bridges as arrows: each made, all its atoms)
        for name, atoms, bonds, formula in [
            ("Me3N->AlCl3", [("N", 0, 0, 0), ("Al", 2, 0, 0), ("Cl", 3, 1, 0), ("Cl", 3, -1, 0), ("Cl", 2, 2, 0), ("C", -1, 1, 0), ("C", -1, -1, 0), ("C", 0, 1.5, 0)],
             [(9, 1, 2), (1, 2, 3), (1, 2, 4), (1, 2, 5), (1, 1, 6), (1, 1, 7), (1, 1, 8)], "AlCCCClClClHHHHHHHHHN"),
            ("Me2O->BF3", [("O", 0, 0, 0), ("B", 1.6, 0, 0), ("F", 2.5, 1, 0), ("F", 2.5, -1, 0), ("F", 1.6, 1.5, 0), ("C", -1, 1, 0), ("C", -1, -1, 0)],
             [(9, 1, 2), (1, 2, 3), (1, 2, 4), (1, 2, 5), (1, 1, 6), (1, 1, 7)], "BCCFFFHHHHHHO"),
            ("Me2C=O->BF3", [("O", 0, 0, 0), ("B", 1.6, 0, 0), ("F", 2.5, 1, 0), ("F", 2.5, -1, 0), ("F", 1.6, 1.5, 0), ("C", -1.2, 0, 0), ("C", -2, 1, 0), ("C", -2, -1, 0)],
             [(9, 1, 2), (1, 2, 3), (1, 2, 4), (1, 2, 5), (2, 1, 6), (1, 6, 7), (1, 6, 8)], "BCCCFFFHHHHHHO"),
            ("Al2Cl6", [("Al", 0, 0, 0), ("Al", 3, 0, 0), ("Cl", 1.5, 1, 0), ("Cl", 1.5, -1, 0), ("Cl", -1, 1, 0), ("Cl", -1, -1, 0), ("Cl", 4, 1, 0), ("Cl", 4, -1, 0)],
             [(1, 1, 3), (9, 3, 2), (1, 2, 4), (9, 4, 1), (1, 1, 5), (1, 1, 6), (1, 2, 7), (1, 2, 8)], "AlAlClClClClClCl"),
        ]:
            iso = self.made(self.block(atoms, bonds))
            self.assertEqual("".join(sorted(a["el"] for a in iso["atoms"])), formula, name)
            self.assertTrue(all(a["charge"] == 0 for a in iso["atoms"]), name)
        # (two pairs, said together: Al2Cl6's two Cl->Al bridges are one pair of elements, so one; an ammine and an ether onto two B, two)
        self.assertIn({"label": "Coordination bonds", "text": "Cl\u2192Al computed as a single bond, Cl+ and Al\u2212"}, iso["how"])
        two = self.made(self.block([("N", 0, 0, 0), ("B", 1.6, 0, 0), ("O", 6, 0, 0), ("B", 7.6, 0, 0), ("C", -1, 1, 0), ("C", 5, 1, 0), ("C", 5, -1, 0)],
                                   [(9, 1, 2), (9, 3, 4), (1, 1, 5), (1, 3, 6), (1, 3, 7)]))
        self.assertIn({"label": "Coordination bonds", "text": "N\u2192B, O\u2192B computed as single bonds, each donor + and acceptor \u2212"}, two["how"])

    def test_every_op_that_reads_a_drawing_reads_an_adduct_the_same_way(self):
        # (H3N->BH3 drawn with an arrow: the facts Check structures decides on give no atom more bonds than it can have,
        #  nothing RDKit cannot make sense of - Descriptors works it out, and the canvas's analysis marks no valence, as
        #  Conformers makes it)
        adduct = self.block([("N", 0, 0, 0), ("B", 1.6, 0, 0)], [(9, 1, 2)])
        [facts] = self.worker.op_structure_facts({"structures": [{"molblocks": [adduct]}]})["structures"]
        self.assertTrue(facts["read"])
        self.assertNotIn("problem", facts)
        self.assertFalse(any(a["valence"] > a.get("most", a["valence"]) for a in facts["atoms"]))
        described = self.worker.step_descriptors([{"molblocks": [adduct]}], {})["structures"][0]
        self.assertEqual(described["as"], "drawn")
        # (its weight: B 10.81, N 14.007, six H 1.008 each - the same in either form)
        self.assertAlmostEqual(described["properties"]["mw"]["value"], 10.81 + 14.007 + 6 * 1.008, delta=0.01)
        seen = self.worker.op_analyse({"molblock": adduct})
        self.assertFalse(any("valenceError" in a for a in seen["atoms"]))
        self.assertEqual([a["hydrogens"] for a in seen["atoms"]], [3, 3])
        # (one it cannot hold gives Check structures an atom with more bonds than it can have, as Conformers refuses it)
        silicon = self.block([("N", 0, 0, 0), ("Si", 2, 0, 0), ("F", 3, 1, 0), ("F", 3, -1, 0), ("F", 2, 2, 0), ("F", 2, -2, 0)], [(9, 1, 2), (1, 2, 3), (1, 2, 4), (1, 2, 5), (1, 2, 6)])
        [facts] = self.worker.op_structure_facts({"structures": [{"molblocks": [silicon]}]})["structures"]
        self.assertTrue(any(a["valence"] > a["most"] for a in facts["atoms"] if "most" in a) or "problem" in facts)

    def isomers_drawn(self, block):
        return self.worker.op_stereoisomers({"molblock": block, "open": {"atoms": [0], "bonds": []}, "most": 32, "inThreeD": True, "drawings": True})["isomers"]

    def test_stereoisomers_of_an_adduct_are_drawn_with_its_arrow_and_its_charges_as_drawn(self):
        # (1-fluoroethylamine->BH3, its carbon a stereocentre left open: two stereoisomers, each written back as drawn - the
        #  N->B arrow, N and B uncharged - and each reading back as the one its SMILES, of the dipolar form, says)
        adduct = self.block([("C", 0, 0, 0), ("F", 0, 1.5, 0), ("C", -1.3, -0.75, 0), ("N", 1.3, -0.75, 0), ("B", 2.6, 0, 0)], [(1, 1, 2), (1, 1, 3), (1, 1, 4), (9, 4, 5)])
        made = self.isomers_drawn(adduct)
        self.assertEqual(len(made), 2)
        self.assertEqual(len({i["smiles"] for i in made}), 2)
        for block, smiles in ((i["molblock"], i["smiles"]) for i in made):
            drawn = Chem.MolFromMolBlock(block, sanitize=False, removeHs=False)
            arrows = [b for b in drawn.GetBonds() if b.GetBondType() == Chem.BondType.DATIVE]
            self.assertEqual([(b.GetBeginAtom().GetSymbol(), b.GetEndAtom().GetSymbol()) for b in arrows], [("N", "B")])
            self.assertTrue(all(a.GetFormalCharge() == 0 for a in drawn.GetAtoms()))
            self.assertRegex(smiles, r"\[NH2\+\]")
            self.assertRegex(smiles, r"\[BH3-\]")
            self.assertEqual(Chem.MolToSmiles(self.worker.read(block)), smiles)

    def test_an_adduct_renumbered_since_is_never_written_without_its_arrow(self):
        # (H3N->BH3 held in its dipolar form, then renumbered - its B and N swapped - so that the index its N keeps of
        #  its acceptor no longer names one bonded to it: refused in words - each stereoisomer said so, which Stereoisomers sets aside)
        mol = self.worker.read(self.block([("N", 0, 0, 0), ("B", 1.6, 0, 0)], [(9, 1, 2)]))
        renumbered = Chem.RenumberAtoms(mol, [1, 0] + list(range(2, mol.GetNumAtoms())))
        self.assertEqual(renumbered.GetAtomWithIdx(1).GetIntProp(self.worker.LENDS_TO), 1)
        with self.assertRaisesRegex(ValueError, r"^its coordination bond from N could not be written back as drawn$"):
            self.worker.as_drawn(renumbered)
        # (and an index past its atoms)
        renumbered.GetAtomWithIdx(1).SetIntProp(self.worker.LENDS_TO, 99)
        with self.assertRaisesRegex(ValueError, r"^its coordination bond from N could not be written back as drawn$"):
            self.worker.as_drawn(renumbered)
        # (and one naming an atom bonded to the donor that is not its acceptor - one of the N's own hydrogens: never that
        #  N-H written as the arrow)
        withH = Chem.AddHs(self.worker.read(self.block([("N", 0, 0, 0), ("B", 1.6, 0, 0)], [(9, 1, 2)])))
        n = next(x for x in withH.GetAtoms() if x.GetSymbol() == "N")
        h = next(x.GetIdx() for x in n.GetNeighbors() if x.GetSymbol() == "H")
        arrows = lambda m: [(x.GetBeginAtom().GetSymbol(), x.GetEndAtom().GetSymbol()) for x in m.GetBonds() if x.GetBondType() == Chem.BondType.DATIVE]
        self.assertEqual(arrows(self.worker.as_drawn(withH)), [("N", "B")])
        n.SetIntProp(self.worker.LENDS_TO, h)
        with self.assertRaisesRegex(ValueError, r"^its coordination bond from N could not be written back as drawn$"):
            self.worker.as_drawn(withH)
        from unittest import mock
        adduct = self.block([("C", 0, 0, 0), ("F", 0, 1.5, 0), ("C", -1.3, -0.75, 0), ("N", 1.3, -0.75, 0), ("B", 2.6, 0, 0)], [(1, 1, 2), (1, 1, 3), (1, 1, 4), (9, 4, 5)])
        with mock.patch.object(self.worker, "as_drawn", side_effect=ValueError("its coordination bond from N could not be written back as drawn")):
            self.assertEqual({i.get("error") for i in self.isomers_drawn(adduct)}, {"its coordination bond from N could not be written back as drawn"})

    def test_its_smiles_is_of_the_dipolar_form_the_same_molecule(self):
        adduct = self.block([("N", 0, 0, 0), ("B", 1.6, 0, 0)], [(9, 1, 2)])
        self.assertEqual(self.worker.op_to_smiles({"molblock": adduct})["smiles"], Chem.MolToSmiles(Chem.MolFromSmiles("[NH3+][BH3-]")))

    def test_a_main_group_adduct_it_cannot_hold_is_refused_in_words_never_a_hydrogen_short(self):
        for atoms, bonds, why in [
            # (Si, not of group 13; a charged acceptor; a charged donor; a donor that cannot carry the charge; two arrows onto one B)
            ([("N", 0, 0, 0), ("Si", 2, 0, 0), ("F", 3, 1, 0), ("F", 3, -1, 0), ("F", 2, 2, 0), ("F", 2, -2, 0)], [(9, 1, 2), (1, 2, 3), (1, 2, 4), (1, 2, 5), (1, 2, 6)], "Si is not one of B, Al, Ga, In and Tl"),
            ([("N", 0, 0, 0), ("B", 1.6, 0, -1)], [(9, 1, 2)], "B is drawn charged"),
            ([("N", 0, 0, 1), ("B", 1.6, 0, 0)], [(9, 1, 2)], "N is drawn charged"),
            ([("C", 0, 0, 0), ("B", 1.6, 0, 0)], [(9, 1, 2)], "C cannot carry the charge"),
            ([("N", 0, 0, 0), ("B", 1.6, 0, 0), ("N", 3.2, 0, 0)], [(9, 1, 2), (9, 3, 2)], "B takes 2 of them"),
        ]:
            with self.assertRaisesRegex(ValueError, "^RDKit cannot hold the coordination bond from [A-Z][a-z]? to [A-Z][a-z]? as drawn: " + why + r"\.$"):
                self.made(self.block(atoms, bonds))

    def test_one_drawn_the_wrong_way_round_is_refused_naming_the_end_it_starts_at(self):
        ring = [("C", 1, 2, 0), ("C", 1, 3, 0), ("C", 0, 3.5, 0), ("C", -1, 3, 0), ("C", -1, 2, 0)]
        for atoms, bonds, taker, lender in [
            # (an ammine, a pyridine, a water, a carbonyl, each from its metal; an amine borane from its B)
            ([("Pt", 0, 0, 0), ("Cl", 2, 0, 0), ("Cl", 0, 2, 0), ("N", -2, 0, 0), ("N", 0, -2, 0)], [(1, 1, 2), (1, 1, 3), (9, 1, 4), (9, 1, 5)], "Pt", "N"),
            ([("Pd", 0, 0, 0), ("N", 0, 1.5, 0), *ring], [(9, 1, 2), (1, 2, 3), (2, 3, 4), (1, 4, 5), (2, 5, 6), (1, 6, 7), (2, 7, 2)], "Pd", "N"),
            ([("Zn", 0, 0, 2), ("O", 1.5, 0, 0)], [(9, 1, 2)], "Zn", "O"),
            ([("Fe", 0, 0, 0), ("C", 1.5, 0, -1), ("O", 3, 0, 1)], [(9, 1, 2), (3, 2, 3)], "Fe", "C"),
            ([("B", 0, 0, 0), ("N", 1.6, 0, 0)], [(9, 1, 2)], "B", "N"),
            ([("Mg", 0, 0, 0), ("Br", -2, 0, 0), ("C", 0, 2, 0), ("O", 2, 0, 0), ("C", 3, 1, 0), ("C", 3, -1, 0)], [(1, 1, 2), (1, 1, 3), (9, 1, 4), (1, 4, 5), (1, 4, 6)], "Mg", "O"),
        ]:
            with self.assertRaises(ValueError) as said:
                self.worker.op_to_smiles({"molblock": self.block(atoms, bonds)})
            self.assertEqual(str(said.exception), f"RDKit cannot hold the coordination bond from {taker} to {lender} as drawn: it starts at {taker}, which takes the pair, and is to start at {lender}, which lends it.")
            # (the other way round it is held)
            self.assertIn("smiles", self.worker.op_to_smiles({"molblock": self.block(atoms, [(t, b, a) if t == 9 else (t, a, b) for t, a, b in bonds])}))
        # (a metal's pair lent to a borane is drawn the right way round, and refused for what it is; an ammonium has no pair to lend)
        for atoms, why in (([("Au", 0, 0, 0), ("B", 1.6, 0, 0)], "Au cannot carry the charge"), ([("Pt", 0, 0, 0), ("N", 1.6, 0, 1)], "N is not one of B, Al, Ga, In and Tl")):
            with self.assertRaisesRegex(ValueError, why):
                self.worker.op_to_smiles({"molblock": self.block(atoms, [(9, 1, 2)])})

    def test_diborane_is_refused_however_its_bridges_are_drawn(self):
        two, bridging = [("B", 0, 0, 0), ("B", 2, 0, 0)], [("H", 1, 1, 0), ("H", 1, -1, 0)]
        ends = [("H", -1, 1, 0), ("H", -1, -1, 0), ("H", 3, 1, 0), ("H", 3, -1, 0)]
        to_ends = [(1, 1, 5), (1, 1, 6), (1, 2, 7), (1, 2, 8)]
        plain, arrows = [(1, 1, 3), (1, 3, 2), (1, 2, 4), (1, 4, 1)], [(1, 1, 3), (9, 3, 2), (1, 2, 4), (9, 4, 1)]
        for bridges in (plain, arrows, [(1, 1, 2), *plain]):
            for atoms, bonds in ((two + bridging, bridges), (two + bridging + ends, bridges + to_ends)):
                for op in (self.worker.op_to_smiles, lambda m: self.worker.op_conformers({**m, "count": 2})):
                    with self.assertRaisesRegex(ValueError, "^RDKit cannot hold the coordination bond from H to B as drawn: |^cannot make sense of the structure"):
                        op({"molblock": self.block(atoms, bonds)})
        # (an entry in 3D the same)
        with self.assertRaisesRegex(ValueError, "^cannot make sense of the structure"):
            self.worker.mol_of({"atoms": [{"el": el, "x": x, "y": y, "z": 0} for el, x, y, _ in two + bridging + ends], "bonds": [{"a1": a - 1, "a2": b - 1, "order": 1} for _, a, b in plain + to_ends]})

    def test_a_metal_acceptor_keeps_its_ligands_hydrogens(self):
        # (cis-[PtCl2(NH3)2], each ammine's bond to Pt an arrow: six hydrogens, none taken)
        cisplatin = self.block([("Pt", 0, 0, 0), ("Cl", 2, 0, 0), ("Cl", 0, 2, 0), ("N", -2, 0, 0), ("N", 0, -2, 0)], [(1, 1, 2), (1, 1, 3), (9, 4, 1), (9, 5, 1)])
        self.assertEqual(self.formula(cisplatin), "ClClHHHHHHNNPt")

    def test_a_plugin_entrys_coordination_bond_is_dative_never_a_covalent_single(self):
        # (H3N->BH3 with all its hydrogens, its B-N bond marked: its dipolar form, the charges as drawn kept; a Pt ammine's N->Pt: dative)
        h = lambda x, k: {"el": "H", "x": x, "y": 0.9 * (k - 1), "z": 0.5}
        borane = {
            "atoms": [{"el": "N", "x": 0, "y": 0, "z": 0}, {"el": "B", "x": 1.66, "y": 0, "z": 0}] + [h(-0.4, k) for k in range(3)] + [h(2.1, k) for k in range(3)],
            "bonds": [{"a1": 0, "a2": 1, "order": 1, "coordination": True}] + [{"a1": 0, "a2": 2 + k, "order": 1} for k in range(3)] + [{"a1": 1, "a2": 5 + k, "order": 1} for k in range(3)],
        }
        held = self.worker.mol_of(borane)
        bond = held.GetBondBetweenAtoms(0, 1)
        self.assertEqual((bond.GetBondType(), held.GetAtomWithIdx(0).GetFormalCharge(), held.GetAtomWithIdx(1).GetFormalCharge()), (Chem.BondType.SINGLE, 1, -1))
        self.assertEqual([self.worker.drawn_charge(a) for a in held.GetAtoms()][:2], [0, 0])
        ammine = {
            "atoms": [{"el": "Pt", "x": 0, "y": 0, "z": 0}, {"el": "N", "x": 2.05, "y": 0, "z": 0}] + [h(2.4, k) for k in range(3)] + [{"el": "Cl", "x": -2.3, "y": 0, "z": 0}],
            "bonds": [{"a1": 1, "a2": 0, "order": 1, "coordination": True}] + [{"a1": 1, "a2": 2 + k, "order": 1} for k in range(3)] + [{"a1": 0, "a2": 5, "order": 1}],
        }
        mol = self.worker.mol_of(ammine)
        bond = mol.GetBondBetweenAtoms(0, 1)
        self.assertEqual((bond.GetBondType(), bond.GetBeginAtomIdx()), (Chem.BondType.DATIVE, 1))
        self.assertEqual(mol.GetAtomWithIdx(1).GetTotalNumHs(includeNeighbors=True), 3)


@unittest.skipUnless(Chem, "RDKit is not installed here")
class WhereMmffHasNoParameters(unittest.TestCase):
    """Where MMFF94 or MMFF94s is asked and has none for the molecule, UFF stands in, said in how it was made - or,
    where the chemist chose it (`fallback`: refuse), the molecule is refused, saying why, before anything is made.
    Trimethylborane: MMFF94 has no type for its boron, UFF has one (both as RDKit's own checks say)."""

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("plugin_rdkit", WORKER)
        cls.worker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.worker)

    def borane(self):
        from rdkit.Chem import AllChem, rdForceFieldHelpers
        mol = Chem.AddHs(Chem.MolFromSmiles("CB(C)C"))
        self.assertFalse(rdForceFieldHelpers.MMFFHasAllMoleculeParams(mol))
        self.assertTrue(rdForceFieldHelpers.UFFHasAllMoleculeParams(mol))
        AllChem.EmbedMolecule(mol, randomSeed=11)
        return mol

    def test_takes_uff_in_its_place_unless_told_to_refuse(self):
        made = self.worker.conformers(Chem.MolFromSmiles("CB(C)C"), count=3)
        self.assertEqual(made["field"], "UFF")
        self.assertIn({"label": "Optimised", "text": "UFF, at most 2000 steps"}, made["how"])
        self.assertEqual(self.worker.minimised(self.borane(), [])["field"], "UFF")

    def test_refuses_where_told_to_saying_why(self):
        with self.assertRaisesRegex(ValueError, "MMFF94 has no parameters for it, and UFF in its place was not chosen"):
            self.worker.conformers(Chem.MolFromSmiles("CB(C)C"), count=3, fallback="refuse")
        with self.assertRaisesRegex(ValueError, "MMFF94s has no parameters for it"):
            self.worker.minimised(self.borane(), [], field="MMFF94s", fallback="refuse")
        # (a molecule MMFF has parameters for, and UFF asked for itself: as before, whatever the choice)
        self.assertEqual(self.worker.conformers(Chem.MolFromSmiles("CCO"), count=2, fallback="refuse")["field"], "MMFF94")
        self.assertEqual(self.worker.conformers(Chem.MolFromSmiles("CB(C)C"), count=2, field="UFF", fallback="refuse")["field"], "UFF")

    def test_refuses_an_eta_complex_where_told_to_its_star_no_atom_mmff_types(self):
        with self.assertRaisesRegex(ValueError, "MMFF94 has no parameters for it"):
            self.worker.op_conformers({**held(EtaBound.ferrocene()), "count": 2, "options": {"fallback": "refuse"}})

    def test_is_a_choice_of_the_search_and_of_minimise_uff_unless_chosen_otherwise(self):
        import json
        manifest = json.loads((WORKER.parent / "manifest.json").read_text(encoding="utf-8"))
        given = [o for r in manifest["roles"] + manifest["steps"] for o in r.get("options") or [] if o["id"] == "fallback"]
        self.assertEqual(len(given), 2)
        for o in given:
            self.assertEqual((o["type"], [c["value"] for c in o["choices"]], o["default"]), ("choice", list(self.worker.FALLBACKS), "UFF"))
        [minimise] = [s for s in manifest["steps"] if s["kinds"] == ["minimise"]]
        self.assertIn("fallback", [o["id"] for o in minimise["options"]])

    def test_a_minimise_job_refuses_where_told_to(self):
        import json, subprocess, sys, tempfile
        mol = self.borane()
        entry = {
            "atoms": [{"el": a.GetSymbol(), "x": p[0], "y": p[1], "z": p[2]} for a, p in zip(mol.GetAtoms(), mol.GetConformer().GetPositions())],
            "bonds": [{"a1": b.GetBeginAtomIdx(), "a2": b.GetEndAtomIdx(), "order": 1} for b in mol.GetBonds()],
        }
        for fallback, ok in (("UFF", True), ("refuse", False)):
            [job] = self.worker.op_prepare({"step": "minimise", "entries": [entry], "options": {"field": "MMFF94", "steps": 50, "fallback": fallback}})["jobs"]
            with tempfile.TemporaryDirectory() as here:
                with open(f"{here}/{job['files'][0]['name']}", "w", encoding="utf-8") as f:
                    f.write(job["files"][0]["text"])
                ran = subprocess.run([sys.executable, *job["args"]], cwd=here, capture_output=True, text=True)
            self.assertEqual(ran.returncode == 0, ok, ran.stderr)
            self.assertIn("UFF:" if ok else "MMFF94 has no parameters for it", ran.stdout if ok else ran.stderr)

    def test_reads_the_choice_from_the_options_uff_unless_refuse(self):
        self.assertEqual(self.worker.options_of({"options": {"fallback": "refuse"}})["fallback"], "refuse")
        self.assertEqual(self.worker.options_of({"options": {"fallback": "something"}})["fallback"], "UFF")
        self.assertEqual(self.worker.options_of({})["fallback"], "UFF")


@unittest.skipUnless(Chem, "RDKit is not installed here")
class MinimiseWithRestraints(unittest.TestCase):
    """A molecule minimised with its restraints held, each by the energy the entry record states (src/lib/entry.ts):
    a distance by k d^2 / 2 (kcal mol-1 A-2), a dihedral by k phi^2 / 2 (phi in radians, kcal mol-1 rad-2), atoms
    fixed where they are - known answers on butane, its torsion and its ends' distance set by hand."""

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("plugin_rdkit", WORKER)
        cls.worker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.worker)

    def butane(self, dihedral):
        from rdkit.Chem import AllChem, rdMolTransforms
        mol = Chem.AddHs(Chem.MolFromSmiles("CCCC"))
        AllChem.EmbedMolecule(mol, randomSeed=11)
        rdMolTransforms.SetDihedralDeg(mol.GetConformer(), 0, 1, 2, 3, dihedral)
        return mol

    def dihedral(self, frame):
        import numpy as np
        P = np.array(frame).reshape(-1, 3)[:4]
        b1, b2, b3 = P[1] - P[0], P[2] - P[1], P[3] - P[2]
        n1, n2 = np.cross(b1, b2), np.cross(b2, b3)
        return math.degrees(math.atan2(np.linalg.norm(b2) * np.dot(b1, n2), np.dot(n1, n2)))

    def test_holds_each_restraint_by_the_energy_the_record_states(self):
        # (known answers, by hand: at a geometry set off from what is held, the force field with the restraint less
        #  the force field without it is k (d - value)^2 / 2 for a distance, k (phi - value)^2 / 2 for a dihedral, phi
        #  in radians the shorter way round - across +-180 too - in MMFF94 and in UFF alike)
        from rdkit.Chem import rdMolTransforms
        mol = self.butane(-170.0)
        conf = mol.GetConformer()
        places = [v for p in conf.GetPositions() for v in p]
        ends = rdMolTransforms.GetBondLength(conf, 0, 3)
        for field in ("MMFF94", "UFF"):
            used, make = self.worker.restrained_field(mol, [], field)
            self.assertEqual(used, field)
            free = make(-1, ()).CalcEnergy(places)
            held = lambda rows: make(-1, rows).CalcEnergy(places) - free
            self.assertAlmostEqual(held([{"kind": "distance", "atoms": [0, 3], "value": ends + 0.3, "strength": 500.0}]), 500.0 * 0.3**2 / 2, delta=1e-6)
            self.assertAlmostEqual(held([{"kind": "distance", "atoms": [0, 3], "value": ends - 0.2, "strength": 37.0}]), 37.0 * 0.2**2 / 2, delta=1e-6)
            # (-170 against 175: 15 degrees the shorter way, across +-180, not 345)
            for value, off in ((175.0, 15.0), (180.0, 10.0), (-150.0, 20.0)):
                self.assertAlmostEqual(held([{"kind": "dihedral", "atoms": [0, 1, 2, 3], "value": value, "strength": 50.0}]), 50.0 * math.radians(off) ** 2 / 2, delta=1e-6)
            # (both at once: their energies add)
            both = [{"kind": "distance", "atoms": [0, 3], "value": ends + 0.3, "strength": 500.0}, {"kind": "dihedral", "atoms": [0, 1, 2, 3], "value": 175.0, "strength": 50.0}]
            self.assertAlmostEqual(held(both), 500.0 * 0.3**2 / 2 + 50.0 * math.radians(15.0) ** 2 / 2, delta=1e-6)

    def test_says_how_far_it_missed_what_its_restraints_hold(self):
        # (a torsion held weakly misses: the largest miss is given back, measured on what it reached, and as results)
        made = self.worker.minimised(self.butane(60.0), [{"kind": "dihedral", "atoms": [0, 1, 2, 3], "value": 180.0, "strength": 2.0}])
        miss = 180 - abs(self.dihedral(made["frame"]))
        self.assertIsNone(made["missed"][0])
        self.assertAlmostEqual(made["missed"][1], miss, delta=1e-3)
        self.assertGreater(miss, 1.0)
        self.assertEqual(self.worker.missed_results(made["missed"]), [{"id": "restraint-torsion-missed", "on": "molecule", "group": "Restraints", "label": "Largest torsion miss", "value": round(miss, 2), "quantity": "angle"}])
        self.assertEqual(self.worker.missed_words([0.0123, 1.26]), "missed by at most 0.012 \u00c5 and 1.3\u00b0")
        self.assertEqual(self.worker.missed_words([None, None]), "")

    def test_holds_a_torsion_at_180_where_it_would_stay_gauche(self):
        free = self.worker.minimised(self.butane(60.0), [])
        self.assertLess(abs(self.dihedral(free["frame"])), 90)
        held = self.worker.minimised(self.butane(60.0), [{"kind": "dihedral", "atoms": [0, 1, 2, 3], "value": 180.0, "strength": 100.0}])
        self.assertGreater(abs(self.dihedral(held["frame"])), 175)
        self.assertTrue(held["converged"])
        self.assertEqual(held["field"], "MMFF94")

    def test_holds_a_distance_and_fixes_atoms_and_gives_the_force_fields_own_energy(self):
        from rdkit.Chem import rdForceFieldHelpers
        mol = self.butane(180.0)
        before = mol.GetConformer().GetPositions()
        made = self.worker.minimised(mol, [{"kind": "distance", "atoms": [0, 3], "value": 3.2, "strength": 500.0}, {"kind": "fixed", "atoms": [0]}])
        P = [made["frame"][3 * i : 3 * i + 3] for i in range(mol.GetNumAtoms())]
        self.assertAlmostEqual(math.dist(P[0], P[3]), 3.2, delta=0.05)
        # (where it stood, to the 1e-5 A the frame is written to)
        self.assertLess(math.dist(P[0], list(before[0])), 1e-4)
        # (its energy the force field's own at the places reached, the restraints' not in it)
        plain = rdForceFieldHelpers.MMFFGetMoleculeForceField(mol, rdForceFieldHelpers.MMFFGetMoleculeProperties(mol), ignoreInterfragInteractions=False)
        self.assertAlmostEqual(made["energy"], plain.CalcEnergy(made["frame"]) / self.worker.KCAL_PER_HARTREE, places=6)

    def test_starts_from_where_its_restraints_were_first_held_where_given(self):
        gauche, anti = self.butane(60.0), self.butane(180.0)
        start = [round(v, 6) for p in gauche.GetConformer().GetPositions() for v in p]
        made = self.worker.minimised(anti, [], start=start)
        self.assertLess(abs(self.dihedral(made["frame"])), 90)

    def test_refuses_in_words_a_restraint_it_cannot_hold(self):
        with self.assertRaisesRegex(ValueError, r"^Restraint 1 names an atom the molecule does not have$"):
            self.worker.restraint_rows([{"kind": "distance", "atoms": [0, 99], "value": 2.0, "strength": 1.0}], 14)
        with self.assertRaisesRegex(ValueError, r"^Restraint 2, a dihedral, has no value or strength to hold it by$"):
            self.worker.restraint_rows([{"kind": "fixed", "atoms": [0]}, {"kind": "dihedral", "atoms": [0, 1, 2, 3], "value": 180.0}], 14)
        # (one to be held exactly: held by no strength in its place, the distance's or the torsion's)
        for kind, atoms in (("distance", [0, 3]), ("dihedral", [0, 1, 2, 3])):
            with self.assertRaisesRegex(ValueError, rf"^Restraint 1, a {kind}, is to be held exactly, and this plugin holds one only by a strength$"):
                self.worker.restraint_rows([{"kind": kind, "atoms": atoms, "value": 2.0, "exact": True}], 14)

    def test_its_torsion_constant_to_five_significant_figures(self):
        # (known answer, by hand: RDKit's torsion constraint is k (the angle off, in degrees)^2; the record's is k phi^2 / 2,
        #  phi in radians - so one is the other times (pi/180)^2 / 2 = 3.0461742e-4 / 2 = 1.5230871e-4 per degree^2)
        self.assertEqual(f"{self.worker.TORSION_K:.4e}", "1.5231e-04")
        # (and so 10 degrees off, held at the measured step of 50 kcal mol-1 rad-2: 50 (10 pi/180)^2 / 2 = 0.76154 kcal/mol)
        self.assertEqual(f"{50.0 * self.worker.TORSION_K * 10.0 ** 2:.4e}", "7.6154e-01")
        # (and through RDKit itself, as `restrained_field` adds them, so that a change in RDKit's own form shows: the energy a
        #  restraint adds, against hand values - a torsion at strength 50 kcal mol-1 rad-2 10 degrees off, -170 held at 180,
        #  50 (10 pi/180)^2 / 2 = 0.76154; a distance at strength 500 kcal mol-1 A-2 0.1 A off, 500 x 0.1^2 / 2 = 2.5)
        from rdkit.Chem import rdMolTransforms
        mol = self.butane(-170.0)
        conf = mol.GetConformer()
        places = [v for p in conf.GetPositions() for v in p]
        ends = rdMolTransforms.GetBondLength(conf, 0, 3)
        _, make = self.worker.restrained_field(mol, [], "MMFF94")
        free = make(-1, ()).CalcEnergy(places)
        torsion = make(-1, [{"kind": "dihedral", "atoms": [0, 1, 2, 3], "value": 180.0, "strength": 50.0}]).CalcEnergy(places) - free
        distance = make(-1, [{"kind": "distance", "atoms": [0, 3], "value": ends + 0.1, "strength": 500.0}]).CalcEnergy(places) - free
        self.assertEqual(f"{torsion:.4e}", "7.6154e-01")
        self.assertEqual(f"{distance:.4e}", "2.5000e+00")

    def test_a_conformer_search_holds_its_restraints_where_there_is_no_metal(self):
        rows = [{"kind": "dihedral", "atoms": [0, 1, 2, 3], "value": 180.0, "strength": 100.0}]
        made = self.worker.conformers(Chem.MolFromSmiles("CCCC"), count=10, rows=rows)
        self.assertTrue(all(abs(self.dihedral(f)) > 175 for f in made["frames"]))
        # (the row says how far the conformers kept missed it at most: the largest of theirs, measured here)
        worst = max(180 - abs(self.dihedral(f)) for f in made["frames"])
        self.assertIn({"label": "Held", "text": f"1 torsion held, the energies without them; missed by at most {worst:.1f}\u00b0"}, made["how"])
        # (refused before anything is embedded: they turn on the restraints and the molecule alone)
        from unittest import mock
        with mock.patch.object(self.worker.rdDistGeom, "EmbedMultipleConfs", side_effect=AssertionError("embedded")):
            with self.assertRaisesRegex(ValueError, r"^A conformer search moves every atom, so it holds no atoms fixed"):
                self.worker.conformers(Chem.MolFromSmiles("CCCC"), count=2, rows=[{"kind": "fixed", "atoms": [0]}])
            with self.assertRaisesRegex(ValueError, r"^A conformer search holds restraints only where the molecule has no metal"):
                self.worker.conformers(Chem.MolFromSmiles("N[Pt](N)(Cl)Cl"), count=2, rows=rows)

    def test_a_search_holding_restraints_optimises_each_to_the_same_tolerances_and_says_so(self):
        # (butane's C-C-C-C held at 60 degrees by a strength: each conformer optimised, its restraint held, to a gradient of
        #  1e-6 - every one converged within its steps - and its row saying it)
        from unittest import mock
        asked = []
        real = self.worker.restrained_field

        class Watched:
            def __init__(self, ff):
                self.ff = ff

            def Minimize(self, **k):
                more = self.ff.Minimize(**k)
                asked.append((k, more))
                return more

            def __getattr__(self, name):
                return getattr(self.ff, name)

        def watched(*a, **k):
            field, make = real(*a, **k)
            return field, lambda cid, rows: Watched(make(cid, rows))

        rows = [{"kind": "dihedral", "atoms": [0, 1, 2, 3], "value": 60.0, "strength": 50.0}]
        with mock.patch.object(self.worker, "restrained_field", watched):
            made = self.worker.conformers(Chem.MolFromSmiles("CCCC"), count=6, rows=rows)
        self.assertEqual({r["label"]: r["text"] for r in made["how"]}["Optimised"], "MMFF94, at most 2000 steps, to a gradient of 1e-06")
        self.assertEqual(len(asked), 6)
        self.assertEqual({(k["forceTol"], k["energyTol"], k["maxIts"]) for k, _ in asked}, {(1e-6, 1e-12, 2000)})
        self.assertEqual([more for _, more in asked], [0] * 6)

    def test_a_search_embeds_a_distance_held_at_its_value(self):
        # (pyridine's N and BH3's B, two parts, held at 0.9 of Alvarez's radii together, 3.21 A: laid where ETKDG
        #  lays parts, a hold never brought them together - 17 A off at any strength)
        mol = Chem.AddHs(Chem.MolFromSmiles("c1ccncc1.B"))
        n = next(a.GetIdx() for a in mol.GetAtoms() if a.GetSymbol() == "N")
        b = next(a.GetIdx() for a in mol.GetAtoms() if a.GetSymbol() == "B")
        made = self.worker.conformers(mol, count=5, rows=[{"kind": "distance", "atoms": [n, b], "value": 3.213, "strength": 500.0}])
        for f in made["frames"]:
            self.assertAlmostEqual(math.dist(f[3 * n : 3 * n + 3], f[3 * b : 3 * b + 3]), 3.213, delta=0.01)
        # (a distance no structure can have with the rest - a bond held at 5 A - refused in words)
        with self.assertRaisesRegex(ValueError, r"^The distances held cannot all be met together in one structure$"):
            self.worker.conformers(Chem.MolFromSmiles("CCCC"), count=2, rows=[{"kind": "distance", "atoms": [0, 1], "value": 5.0, "strength": 500.0}])

    def test_an_acid_held_at_its_base_by_its_restraint_alone(self):
        # (H3N->BH3, its coordination bond held at 0.9 of Alvarez's radii together, 3.21 A: no bond of the force
        #  field's between them - the restraint holds them - so B and N are each as their hydrogens make them)
        h = lambda x, k, s: {"el": "H", "x": x, "y": 0.9 * (k - 1), "z": 0.5 * s}
        entry = {
            "atoms": [{"el": "N", "x": 0, "y": 0, "z": 0}, {"el": "B", "x": 1.66, "y": 0, "z": 0}] + [h(-0.4, k, 1) for k in range(3)] + [h(2.1, k, -1) for k in range(3)],
            "bonds": [{"a1": 0, "a2": 1, "order": 1, "coordination": True}] + [{"a1": 0, "a2": 2 + k, "order": 1} for k in range(3)] + [{"a1": 1, "a2": 5 + k, "order": 1} for k in range(3)],
        }
        rows = [{"kind": "distance", "atoms": [0, 1], "value": 0.9 * (1.66 + 1.91), "strength": 500.0}]
        self.assertEqual(self.worker.held_apart(entry, rows), {frozenset((0, 1))})
        mol = self.worker.mol_of(entry, self.worker.held_apart(entry, rows))
        self.assertIsNone(mol.GetBondBetweenAtoms(0, 1))
        made = self.worker.minimised(mol, rows)
        self.assertAlmostEqual(math.dist(made["frame"][0:3], made["frame"][3:6]), 3.213, delta=0.05)

    def test_prepares_a_job_with_the_entrys_restraints_and_start(self):
        import json as _json
        mol = self.butane(60.0)
        entry = {
            "atoms": [{"el": a.GetSymbol(), "x": p[0], "y": p[1], "z": p[2]} for a, p in zip(mol.GetAtoms(), mol.GetConformer().GetPositions())],
            "bonds": [{"a1": b.GetBeginAtomIdx(), "a2": b.GetEndAtomIdx(), "order": 1} for b in mol.GetBonds()],
            "restraints": [{"kind": "dihedral", "atoms": [0, 1, 2, 3], "value": 180.0, "strength": 50.0}],
            "start": [0.0] * (3 * mol.GetNumAtoms()),
        }
        job = self.worker.op_prepare({"step": "minimise", "entries": [entry], "options": {"field": "MMFF94", "steps": 2000, "start": "first"}})["jobs"][0]
        given = _json.loads(job["files"][0]["text"])
        self.assertEqual((job["args"][1].endswith("minimise_job.py"), job["reads"]), (True, ["minimised.json"]))
        self.assertEqual(given["restraints"][0]["strength"], 50.0)
        self.assertEqual(len(given["start"]), 3 * mol.GetNumAtoms())


@unittest.skipUnless(Chem, "RDKit is not installed here")
class CumulatedEndsHeld(unittest.TestCase):
    """The two ends of a chain of cumulated double bonds stand as they must in all the plugin makes (worker `cumulated`,
    `ends_held`): an allene's at right angles, a butatriene's in one plane - known geometry, which neither MMFF94 nor UFF
    has a term for: MMFF94 alone lays 2,3-pentadienedioic acid flat. How they stand is worked out here, by hand, from the
    places given back."""

    ACID = "OC(=O)C=C=CC(=O)O"
    #: Each with its chain's two ends, by the SMILES' atoms.
    OPEN = {"allene": ("C=C=C", 0, 2), "2,3-pentadiene": ("CC=C=CC", 1, 3), "the acid": (ACID, 3, 5), "its esters": ("COC(=O)C=C=CC(=O)OC", 4, 6),
            "tetramethylallene": ("CC(C)=C=C(C)C", 1, 4), "one with two tert-butyls": ("CC(C(C)(C)C)=C=C(C)C(C)(C)C", 1, 7),
            "1,2-butadiene, one end bare": ("C=C=CC", 0, 2), "a carbodiimide": ("CC(C)N=C=NC(C)C", 3, 5), "a ketenimine": ("CC(C)=C=NC", 1, 4),
            "four double bonds": ("CC=C=C=C=CC", 1, 5)}

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("plugin_rdkit", WORKER)
        cls.worker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.worker)

    def block(self, smiles):
        from rdkit.Chem import AllChem
        mol = Chem.MolFromSmiles(smiles)
        AllChem.Compute2DCoords(mol)
        return Chem.MolToMolBlock(mol)

    def made(self, smiles, count=10, field="MMFF94", threads=1, **more):
        return self.worker.op_conformers({"molblock": self.block(smiles), "count": count, "options": {"field": field, "threads": threads}, **more})["isomers"][0]

    def dihedral(self, frame, i, a, c, j):
        import numpy as np
        P = np.array(frame).reshape(-1, 3)
        axis = (P[c] - P[a]) / np.linalg.norm(P[c] - P[a])
        u, v = ((P[x] - P[y]) - ((P[x] - P[y]) @ axis) * axis for x, y in ((i, a), (j, c)))
        return math.degrees(math.atan2(np.cross(u, v) @ axis, u @ v))

    def on(self, made, end, chain_next):
        return sorted({b["a1"] + b["a2"] - end for b in made["bonds"] if end in (b["a1"], b["a2"])} - {chain_next})

    def turns(self, made, a, c):
        """Every torsion from an atom on the one end to one on the other, for each conformer."""
        order2 = {(b["a1"], b["a2"]) for b in made["bonds"] if b["order"] == 2}
        beside = lambda x: next(p + q - x for p, q in order2 if x in (p, q))
        return [[self.dihedral(f, i, a, c, j) for i in self.on(made, a, beside(a)) for j in self.on(made, c, beside(c))] for f in made["frames"]]

    def bend(self, frame, a, b, c):
        import numpy as np
        P = np.array(frame).reshape(-1, 3)
        u, v = P[a] - P[b], P[c] - P[b]
        return math.degrees(math.acos(u @ v / np.linalg.norm(u) / np.linalg.norm(v)))

    def test_the_ends_of_an_allene_stand_at_right_angles_in_every_field(self):
        for name, (smiles, a, c) in self.OPEN.items():
            for field in ("MMFF94", "MMFF94s", "UFF"):
                for free in (0, 1):
                    with self.subTest(name, field=field, free=free):
                        made = self.made(smiles, field=field, free=free)
                        self.assertEqual((len(made["frames"]), made["field"]), (10, field))
                        for turns in self.turns(made, a, c):
                            for t in turns:
                                self.assertAlmostEqual(abs(t), 90, delta=2.5)

    def test_without_the_hold_the_acid_is_laid_flat(self):
        # (what is held is what makes it so: the force field alone turns the ends into one plane)
        import unittest.mock as mock
        with mock.patch.object(self.worker, "cumulated", return_value=[]):
            made = self.made(self.ACID)
        self.assertLess(min(abs(math.sin(math.radians(t))) for turns in self.turns(made, 3, 5) for t in turns), 0.1)
        self.assertNotIn("Held", [r["label"] for r in made["how"]])

    def test_an_allene_has_the_hand_asked_for_in_every_conformer_and_both_where_none_is(self):
        for smiles, ends, refs in (("CC=C=CC", (1, 3), (0, 4)), (self.ACID, (3, 5), (1, 6)), ("CC(C(C)(C)C)=C=C(C)C(C)(C)C", (1, 7), (2, 8)),
                                   ("CC(C(C)(C)C)=C=C(C)C(C)(C)C", (1, 7), (0, 8)), ("CC=C=CC", (3, 1), (4, 0))):
            for field in ("MMFF94", "UFF"):
                for sense in (1, -1):
                    with self.subTest(smiles, refs=refs, field=field, sense=sense):
                        made = self.made(smiles, field=field, axes=[{"atoms": list(ends), "refs": list(refs), "sense": sense}])
                        self.assertEqual(len(made["frames"]), 10)
                        for f in made["frames"]:
                            self.assertAlmostEqual(self.dihedral(f, refs[0], *ends, refs[1]), 90 * sense, delta=2.5)
        signs = {self.dihedral(f, 0, 1, 3, 4) > 0 for f in self.made("CC=C=CC")["frames"]}
        self.assertEqual(signs, {True, False})

    def test_one_turned_to_the_hand_asked_keeps_its_other_centres(self):
        for sense in (1, -1):
            made = self.made("C[C@H](O)C=C=C[C@@H](C)Cl", count=12, axes=[{"atoms": [3, 5], "refs": [1, 6], "sense": sense}])
            self.assertEqual(len(made["frames"]), 12)
            for f in made["frames"]:
                self.assertAlmostEqual(self.dihedral(f, 1, 3, 5, 6), 90 * sense, delta=2.5)

    def test_an_axis_whose_neighbour_is_not_on_its_end_is_refused(self):
        with self.assertRaisesRegex(ValueError, "atom 4 is not bonded to atom 1"):
            self.made("CC=C=CC", axes=[{"atoms": [1, 3], "refs": [4, 0], "sense": 1}])

    def test_a_butatrienes_ends_stand_in_one_plane_e_or_z(self):
        for field in ("MMFF94", "UFF"):
            made = self.made("CC=C=C=CC", count=20, field=field)
            turned = [self.dihedral(f, 0, 1, 4, 5) for f in made["frames"]]
            for t in turned:
                self.assertLess(min(abs(t), 180 - abs(t)), 2.5, field)
            self.assertEqual({abs(t) > 90 for t in turned}, {True, False}, field)

    def in_3d(self, smiles, turn, i, a, c, j):
        """A molecule in 3D with its ends turned so, as a step is given one: put there by hand, one end turned about the chain."""
        import numpy as np
        mol = Chem.AddHs(Chem.MolFromSmiles(smiles))
        rdDistGeom.EmbedMolecule(mol, randomSeed=7)
        P = mol.GetConformer().GetPositions()
        axis = (P[c] - P[a]) / np.linalg.norm(P[c] - P[a])
        by = math.radians(turn - self.dihedral(P, i, a, c, j))
        side, more = {c}, [c]
        chain = Chem.GetShortestPath(mol, a, c)
        while more:
            for n in mol.GetAtomWithIdx(more.pop()).GetNeighbors():
                if n.GetIdx() not in side and n.GetIdx() != chain[-2]:
                    side.add(n.GetIdx())
                    more.append(n.GetIdx())
        for k in side:
            v = P[k] - P[c]
            P[k] = P[c] + v * math.cos(by) + np.cross(axis, v) * math.sin(by) + axis * (axis @ v) * (1 - math.cos(by))
            mol.GetConformer().SetAtomPosition(k, P[k].tolist())
        self.assertAlmostEqual((self.dihedral(P, i, a, c, j) - turn + 180) % 360 - 180, 0, delta=1e-3)
        return mol

    def test_a_search_from_a_molecule_in_3d_keeps_its_hand_and_its_e_or_z(self):
        for smiles, turn, four in (("CC=C=CC", 90, (0, 1, 3, 4)), ("CC=C=CC", -70, (0, 1, 3, 4)), ("CC=C=C=CC", 0, (0, 1, 4, 5)), ("CC=C=C=CC", 160, (0, 1, 4, 5))):
            frames = self.worker.conformers(self.in_3d(smiles, turn, *four), count=12, threads=1)["frames"]
            to = {90: 90, -70: -90, 0: 0, 160: 180}[turn]
            for f in frames:
                self.assertAlmostEqual((self.dihedral(f, *four) - to + 180) % 360 - 180, 0, delta=2.5, msg=(smiles, turn))
        # (one laid flat has neither hand: both are looked for - and so in a carbodiimide, whose ends turn over by themselves)
        for smiles, turn, four in (("CC=C=CC", 180, (0, 1, 3, 4)), ("CN=C=NC", 90, (0, 1, 3, 4))):
            frames = self.worker.conformers(self.in_3d(smiles, turn, *four), count=12, threads=1)["frames"]
            self.assertEqual({self.dihedral(f, *four) > 0 for f in frames}, {True, False}, smiles)

    def test_an_allene_in_a_ring_is_held_as_far_as_its_ring_lets_it(self):
        # (1,2-cyclononadiene, the smallest that can be kept: bent, C=C=C near 170 degrees, its ends short of square; the
        #  force field alone lays it flat - 1,2-cyclohexadiene is left to it, its ring too small to let its ends stand square)
        turn = lambda f: abs(self.dihedral(f, 8, 0, 2, 3))
        for f in self.made("C1=C=CCCCCCC1")["frames"]:
            self.assertGreater(turn(f), 60)
            self.assertTrue(155 < self.bend(f, 0, 1, 2) < 178, self.bend(f, 0, 1, 2))
        self.assertTrue(70 < min(map(turn, self.made("C1=C=CCCCCCC1")["frames"])) < 88)
        for sense in (1, -1):
            for f in self.made("C1=C=CCCCCCC1", axes=[{"atoms": [0, 2], "refs": [8, 3], "sense": sense}])["frames"]:
                self.assertGreater(self.dihedral(f, 8, 0, 2, 3) * sense, 60)
        sizes = {n: len(self.worker.cumulated(Chem.AddHs(Chem.MolFromSmiles("C1=C=C" + "C" * (n - 3) + "1")))) for n in range(5, 12)}
        self.assertEqual(sizes, {5: 0, 6: 0, 7: 1, 8: 1, 9: 1, 10: 1, 11: 1})
        self.assertNotIn("Held", [r["label"] for r in self.made("C1=C=CCCC1", count=2)["how"]])

    def test_only_a_chain_with_atoms_on_both_ends_is_held(self):
        for smiles in ("CC=C=O", "CN=C=O", "CN=[N+]=[N-]", "CN=S=NC", "O=C=O", "CS(=O)(=O)C", "C=CC=C", "CP(C)(C)=C=C=O", "CC#CC", "c1ccccc1"):
            self.assertEqual(self.worker.cumulated(Chem.AddHs(Chem.MolFromSmiles(smiles))), [], smiles)
        # (nor one a metal is bonded to at the middle, which bends it, or at an end, which is trigonal no more)
        for smiles in ("CC=C(->[Pd])=CC", "CC(C)(->[Pd])=C=CC"):
            self.assertEqual(self.worker.cumulated(Chem.MolFromSmiles(smiles)), [], smiles)
        two = self.worker.cumulated(Chem.AddHs(Chem.MolFromSmiles("CC=C=CCC=C=C=CC")))
        self.assertEqual([(c["atoms"], c["square"]) for c in two], [([1, 2, 3], True), ([5, 6, 7, 8], False)])

    def test_the_energy_is_the_force_fields_without_the_hold_and_what_was_held_is_said(self):
        from rdkit.Chem import rdForceFieldHelpers as F
        for field in ("MMFF94", "UFF"):
            made = self.made("CC(C(C)(C)C)=C=C(C)C(C)(C)C", count=3, field=field)
            mol = Chem.AddHs(Chem.MolFromSmiles("CC(C(C)(C)C)=C=C(C)C(C)(C)C"))
            for f, e in zip(made["frames"], made["energies"]):
                conf = Chem.Conformer(mol.GetNumAtoms())
                for i in range(mol.GetNumAtoms()):
                    conf.SetAtomPosition(i, f[3 * i : 3 * i + 3])
                mol.RemoveAllConformers()
                mol.AddConformer(conf)
                ff = F.UFFGetMoleculeForceField(mol) if field == "UFF" else F.MMFFGetMoleculeForceField(mol, F.MMFFGetMoleculeProperties(mol))
                # (the places are given to 0.0001 A)
                self.assertAlmostEqual(e * self.worker.KCAL_PER_HARTREE, ff.CalcEnergy(), delta=2e-3)
            self.assertIn({"label": "Held", "text": "the ends of C=C=C at right angles, the energies without it"}, made["how"])
            self.assertEqual(made["method"], f"ETKDG v3 + {field}; restrained: the ends of C=C=C at right angles")
        made = self.made("CC=C=C=CC", count=2)
        self.assertIn({"label": "Held", "text": "the ends of C=C=C=C in one plane, the energies without it"}, made["how"])

    def test_the_same_in_processes_of_their_own_as_here(self):
        import unittest.mock as mock
        for smiles, field in ((self.ACID, "MMFF94"), (self.ACID, "UFF"), ("CC=C=C=CC", "MMFF94")):
            here = self.made(smiles, count=12, field=field)
            with mock.patch.object(self.worker, "tight_pool", side_effect=self.worker.tight_pool) as pool:
                there = self.made(smiles, count=12, field=field, threads=2)
            self.assertTrue(pool.called)
            self.assertEqual((there["frames"], there["energies"]), (here["frames"], here["energies"]), (smiles, field))

    def test_an_allene_beside_a_metal_is_held_in_uff(self):
        # (a metal's own holds and the ends' together: an allenylzinc)
        holds = {"bridges": [], "bridge_slack": 0, "geometry": {}}
        mol = Chem.AddHs(Chem.MolFromSmiles("CC=C=C[Zn]C"))
        ids = list(rdDistGeom.EmbedMultipleConfs(mol, 4, randomSeed=5))
        self.worker.typed_for_uff(mol, holds)
        with unittest.mock.patch.object(self.worker, "ligands_apart", return_value=[]), unittest.mock.patch.object(self.worker, "planar_angles", return_value=[]):
            self.worker.uff_with_metals(mol, ids, holds, 2000, threads=1, ends=self.worker.ends_held(mol, ids, self.worker.cumulated(mol)))
        for cid in ids:
            self.assertAlmostEqual(abs(self.dihedral(mol.GetConformer(cid).GetPositions(), 0, 1, 3, 4)), 90, delta=2.5)

    def test_double_bonds_laid_flat_leave_the_ends_as_they_stand(self):
        mol = Chem.AddHs(Chem.MolFromSmiles("OC(=O)C=C=C/C=C/C(=O)O"))
        ids = list(rdDistGeom.EmbedMultipleConfs(mol, 10, randomSeed=3))
        self.worker.lay_flat(mol, ids, 1)
        for cid in ids:
            self.assertAlmostEqual(abs(self.dihedral(mol.GetConformer(cid).GetPositions(), 1, 3, 5, 6)), 90, delta=5)

    def test_a_geometry_given_keeps_its_own_hand_and_one_laid_flat_takes_the_one_asked(self):
        made = self.made("CC=C=CC", count=8)
        start = next(f for f in made["frames"] if self.dihedral(f, 0, 1, 3, 4) < 0)
        flat = self.in_3d("CC=C=CC", 180, 0, 1, 3, 4).GetConformer().GetPositions().flatten().tolist()
        for sense in (1, -1):
            got = self.made("CC=C=CC", starts=[start, flat], axes=[{"atoms": [1, 3], "refs": [0, 4], "sense": sense}])["frames"]
            self.assertAlmostEqual(self.dihedral(got[0], 0, 1, 3, 4), -90, delta=2.5)
            self.assertAlmostEqual(self.dihedral(got[1], 0, 1, 3, 4), 90 * sense, delta=2.5)

    def test_minimise_holds_them_too_and_leaves_them_to_a_dihedral_of_the_chemists(self):
        from rdkit.Chem import rdForceFieldHelpers as F
        four = (1, 3, 5, 6)
        for field in ("MMFF94", "UFF"):
            for turn, to in ((40, 90), (-100, -90), (179, 90)):
                mol = self.in_3d(self.ACID, turn, *four)
                got = self.worker.minimised(mol, [], field=field)
                self.assertTrue(got["converged"])
                self.assertAlmostEqual(self.dihedral(got["frame"], *four), to, delta=2.5, msg=(field, turn))
                self.assertEqual(got["missed"], [None, None])
            rows = self.worker.restraint_rows([{"kind": "dihedral", "atoms": list(four), "value": 30.0, "strength": 500.0}], mol.GetNumAtoms())
            self.assertAlmostEqual(self.dihedral(self.worker.minimised(self.in_3d(self.ACID, 60, *four), rows, field=field)["frame"], *four), 30, delta=2.5)
        # (a restraint elsewhere is held beside them: in a search too)
        rows = self.worker.restraint_rows([{"kind": "dihedral", "atoms": [0, 1, 3, 4], "value": 60.0, "strength": 500.0}], mol.GetNumAtoms())
        frames = [self.worker.minimised(self.in_3d(self.ACID, 90, *four), rows)["frame"], *self.worker.conformers(self.in_3d(self.ACID, 90, *four), count=4, rows=rows)["frames"]]
        for f in frames:
            # (the acid held out of the allene's plane draws its end's other atoms a little out of theirs)
            self.assertAlmostEqual(self.dihedral(f, *four), 90, delta=5)
            self.assertAlmostEqual(self.dihedral(f, 0, 1, 3, 4), 60, delta=2.5)

    def test_the_jobs_hold_them_and_say_so(self):
        import json, subprocess, tempfile
        mol = self.in_3d(self.ACID, 60, 1, 3, 5, 6)
        Chem.Kekulize(mol)
        places = mol.GetConformer().GetPositions().tolist()
        entry = {"atoms": [{"el": a.GetSymbol(), "x": x, "y": y, "z": z} for a, (x, y, z) in zip(mol.GetAtoms(), places)],
                 "bonds": [{"a1": b.GetBeginAtomIdx(), "a2": b.GetEndAtomIdx(), "order": int(b.GetBondTypeAsDouble())} for b in mol.GetBonds()], "count": 9}
        for step in ("conformers", "minimise"):
            (job,) = self.worker.op_prepare({"step": step, "entries": [entry], "options": {}})["jobs"]
            with tempfile.TemporaryDirectory() as folder:
                pathlib.Path(folder, "molecule.json").write_text(job["files"][0]["text"], encoding="utf-8")
                ran = subprocess.run([sys.executable, "-B", *job["args"]], cwd=folder, capture_output=True, text=True, timeout=120)
                self.assertEqual(ran.returncode, 0, ran.stderr)
                files = {name: pathlib.Path(folder, name).read_text(encoding="utf-8") for name in job["reads"]}
            self.assertIn("the ends of C=C=C at right angles", ran.stdout)
            (out,) = self.worker.op_collect({"step": step, "entries": [entry], "ended": "done", "files": files})["outputs"]
            for f in out["frames"]:
                self.assertAlmostEqual(self.dihedral(f, 1, 3, 5, 6), 90, delta=2.5)

    def test_a_molecule_without_such_a_chain_is_optimised_as_it_was(self):
        import unittest.mock as mock
        from rdkit.Chem import rdForceFieldHelpers
        real = rdForceFieldHelpers.MMFFOptimizeMoleculeConfs
        with mock.patch.object(rdForceFieldHelpers, "MMFFOptimizeMoleculeConfs", side_effect=real) as at_once, mock.patch.object(self.worker, "uff_each") as alone:
            made = self.made("CC=CC(=O)NC", count=3)
            self.made("CC=CC(=O)NC", count=3, field="UFF")
        self.assertEqual((at_once.call_count, alone.call_count), (1, 0))
        self.assertNotIn("Held", [r["label"] for r in made["how"]])
        self.assertEqual(made["method"], "ETKDG v3 + MMFF94")


@unittest.skipUnless(Chem, "RDKit is not installed here")
class AndOrGroups(unittest.TestCase):
    """What Meno takes of a structure whose centres are drawn in AND or OR groups (V3000 STERACn, STERELn; Meno's
    foundation part 7): the toolkit turns each group as a whole, never in part, and tries each half in 3D; Meno reads
    each half back by the group's centres named in `open`, and decides the rest (Workspace/chem/groupHalves). And a
    configuration Meno gives a centre the block wedges is the one made, group or none."""

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("plugin_rdkit", WORKER)
        cls.worker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.worker)

    def grouped(self, smiles, groups):
        """`smiles` drawn, wedged as it gives, its centres put in `groups` - each ("and" or "or", atoms) - as V3000."""
        from rdkit.Chem import AllChem

        mol = Chem.RWMol(Chem.MolFromSmiles(smiles))
        AllChem.Compute2DCoords(mol)
        kinds = {"and": Chem.StereoGroupType.STEREO_AND, "or": Chem.StereoGroupType.STEREO_OR}
        mol.SetStereoGroups([Chem.CreateStereoGroup(kinds[k], mol, atoms) for k, atoms in groups])
        Chem.WedgeMolBonds(mol, mol.GetConformer())
        return Chem.MolToV3KMolBlock(mol)

    def senses(self, block, atoms):
        """Each isomer the block gives, as the senses of `atoms` read back, in their order."""
        made = self.worker.op_stereoisomers({"molblock": block, "open": {"atoms": atoms, "bonds": []}, "most": 64, "inThreeD": True})
        out = []
        for i in made["isomers"]:
            got = {c["atom"]: c for c in i["configured"]["centres"]}
            out.append(tuple(got[a]["sense"] * self.worker.parity(got[a]["neighbours"], sorted(got[a]["neighbours"])) for a in atoms))
        return out

    def test_configured_turns_a_centre_whatever_the_block_wedges_and_a_group_is_still_turned_whole(self):
        # (asked as Meno asks - `op_stereoisomers` with `configured`: with no group, the configuration given is the one made; with
        #  and1 on both centres, both halves still come back, the group turned whole - the configuration given chooses neither, and
        #  Meno reads each half back by its centres, never by its place in the answer)
        turned_smiles = "C[C@H]1CCCC[C@@H]1O"
        for groups, made in (([], {turned_smiles}), ([("and", [1, 6])], {turned_smiles, "C[C@@H]1CCCC[C@H]1O"})):
            block = self.grouped("C[C@@H]1CCCC[C@H]1O", groups)
            mol, _ = self.worker.stereo_read([block])
            as_drawn = self.worker.configuration_of_isomer(mol, [1, 6], [])
            turned = {"centres": [{**c, "sense": -c["sense"]} for c in as_drawn["centres"]], "doubles": []}
            self.assertEqual(Chem.MolToSmiles(self.worker.configured(mol, turned)), turned_smiles, groups)
            got = self.worker.op_stereoisomers({"molblock": block, "configured": turned, "open": {"atoms": [1, 6], "bonds": []}, "most": 64, "inThreeD": True})
            self.assertEqual({i["smiles"] for i in got["isomers"]}, made, groups)
            self.assertEqual(len(got["isomers"]), len(made), groups)

    def test_a_group_is_turned_whole_never_in_part_and_each_half_tried_in_3d(self):
        # (trans-2-methylcyclohexan-1-ol, and1 on both centres: its two halves, each centre with the other)
        two = self.senses(self.grouped("C[C@@H]1CCCC[C@H]1O", [("and", [1, 6])]), [1, 6])
        self.assertEqual(len(two), 2)
        self.assertEqual({(a == b) for a, b in two}, {two[0][0] == two[0][1]})
        # (or1: the same two)
        self.assertEqual(len(self.senses(self.grouped("C[C@@H]1CCCC[C@H]1O", [("or", [1, 6])]), [1, 6])), 2)
        # (4-tert-butyl-2-methylcyclohexan-1-ol, and1 on C1 and C2, and2 on C4: four, C1 and C2 always turned together)
        four = self.senses(self.grouped("CC(C)(C)[C@H]1CC[C@@H](O)[C@@H](C)C1", [("and", [7, 9]), ("and", [4])]), [7, 9, 4])
        self.assertEqual(len(four), 4)
        self.assertEqual(len({(a * b, c) for a, b, c in four}), 2)
        self.assertEqual(len({a * b for a, b, _ in four}), 1)
        # (meso-butane-2,3-diol, and1 on both: one - its turned half is itself)
        self.assertEqual(len(self.senses(self.grouped("C[C@@H](O)[C@H](C)O", [("and", [1, 3])]), [1, 3])), 1)
        # (camphor: and1 on both bridgeheads, its enantiomers; on one alone, the turned half cannot be made in 3D)
        camphor = "C[C@@]12CC[C@@H](C1(C)C)CC2=O"
        self.assertEqual(len(self.senses(self.grouped(camphor, [("and", [1, 4])]), [1, 4])), 2)
        self.assertEqual(len(self.senses(self.grouped(camphor, [("and", [1])]), [1, 4])), 1)

    def test_a_bond_in_a_group_is_never_turned(self):
        # (an and1 collection holding a double bond beside its centre - written by hand: RDKit's own writer leaves the bond out)
        block = self.grouped("C/C=C/[C@H](O)CC", [("and", [3])]).replace("MDLV30/STERAC1 ATOMS=(1 4)", "MDLV30/STERAC1 ATOMS=(1 4) BONDS=(1 2)")
        self.assertIn("BONDS=(1 2)", block)
        made = self.worker.op_stereoisomers({"molblock": block, "open": {"atoms": [3], "bonds": [1]}, "most": 64, "inThreeD": True})
        self.assertEqual(len(made["isomers"]), 2)
        self.assertEqual({d["cis"] for i in made["isomers"] for d in i["configured"]["doubles"]}, {False})

    def test_each_half_drawn_has_its_whole_configuration_and_no_group(self):
        block = self.grouped("C[C@@H]1CCCC[C@H]1O", [("and", [1, 6])])
        made = self.worker.op_stereoisomers({"molblock": block, "open": {"atoms": [1, 6], "bonds": []}, "most": 64, "inThreeD": True, "drawings": True})
        self.assertEqual(len(made["isomers"]), 2)
        for i in made["isomers"]:
            self.assertNotIn("MDLV30/STE", i["molblock"])
            self.assertEqual(len(i["configuration"]["centres"]), 2)
