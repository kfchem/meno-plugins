"""Conformers optimised in UFF, each with angles of its own held (a molecule
with metals: worker `uff_with_metals`), or the ends of its cumulated double
bonds (worker `ends_held`): RDKit optimises many conformers at
once only where one force field does for them all, so each of these is
optimised alone - in processes of their own, where there are many, as
ForceField.Minimize holds Python's lock and threads would take turns.

A chunk is the molecule (RDKit's binary form, its one conformer any), how it
is optimised, what is held in every conformer, and the conformers to
optimise: each its places, its own angles, and its own ends held. Each comes back as
ForceField.Minimize answers - not converged (0 or 1) - with UFF's own energy,
what is held not counted in, and the places it ended at. The same chunk gives
the same answer here and in a process of its own (mmff_tight `watch` ends
one): nothing of the process is used but the molecule."""

from rdkit import Chem
from rdkit.Chem import rdForceFieldHelpers
from rdkit.Geometry import Point3D

#: How strongly an angle is held, in kcal/mol/rad^2 as RDKit's UFF angle constraint takes it.
HOLD_ANGLE = 200.0


def optimised(chunk):
    """[(not converged, energy, places)] for each conformer of the chunk:
    (molecule, steps at most, whether nothing between fragments counts,
    [(i, j, low, high, k)], [(places, [(i, j, k, (low, high))], ends held)])."""
    binary, iters, interfrag, distances, conformers = chunk
    mol = Chem.Mol(binary)
    conf = mol.GetConformer()

    def uff():
        return rdForceFieldHelpers.UFFGetMoleculeForceField(mol, confId=conf.GetId(), ignoreInterfragInteractions=interfrag)

    out = []
    for xyz, angles, ends in conformers:
        for i in range(mol.GetNumAtoms()):
            conf.SetAtomPosition(i, Point3D(xyz[3 * i], xyz[3 * i + 1], xyz[3 * i + 2]))
        # (the force field works on the conformer's own places: the molecule is kept while it does)
        ff = uff()
        for i, j, low, high, k in distances:
            ff.UFFAddDistanceConstraint(i, j, False, low, high, k)
        for i, c, j, (low, high) in angles:
            ff.UFFAddAngleConstraint(i, c, j, False, low, high, HOLD_ANGLE)
        for i, j, k, l, degrees, strength in ends:
            ff.UFFAddTorsionConstraint(i, j, k, l, False, degrees, degrees, strength)
        ff.Initialize()
        more = ff.Minimize(maxIts=iters)
        out.append((more, uff().CalcEnergy(), list(ff.Positions())))
    return out
