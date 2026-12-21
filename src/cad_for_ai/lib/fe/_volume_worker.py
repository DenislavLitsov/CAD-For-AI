"""Isolated optional mesher. No CAD application or GUI is opened.

Run in a separate interpreter to keep Netgen's OCCT shared libraries
independent from the versions loaded by build123d and the native CAD kernel.
"""

from __future__ import annotations

import sys
from pathlib import Path


def main() -> int:
    import numpy as np

    try:
        from netgen.meshing import SetMessageImportance

        SetMessageImportance(0)
        if Path("solid.step").is_file():
            from netgen.occ import OCCGeometry

            geometry = OCCGeometry("solid.step")
        else:
            from netgen.stl import STLGeometry

            geometry = STLGeometry("solid.stl")
    except (ImportError, OSError):
        return 2
    mesh = geometry.GenerateMesh(maxh=float(sys.argv[1]), curvaturesafety=1, segmentsperedge=1)
    if not mesh.ne:
        return 3
    if mesh.ne > int(sys.argv[2]):
        return 4
    mesh.SecondOrder()
    nodes = np.array([list(node.p) for node in mesh.Points()], dtype=float)
    cells = np.array([[p.nr - 1 for p in elem.points] for elem in mesh.Elements3D()], dtype=np.int64)
    if cells.ndim != 2 or cells.shape[1] != 10:
        return 3
    np.savez("volume.npz", xyz=nodes, cells=cells)
    return 0


if __name__ == "__main__":
    sys.exit(main())
