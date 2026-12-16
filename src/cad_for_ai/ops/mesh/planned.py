"""Reserved contracts of the mesh namespace (section 7.4, work_packages.json WP-mesh "reserved"): typed signatures with
one analytic acceptance case each; calling them gives E_NOT_IMPLEMENTED with the plugin command."""

from __future__ import annotations

from typing import Any, Literal

from cad_for_ai.core.extensions import fixture
from cad_for_ai.core.op import Case, Metric, interface
from cad_for_ai.core.types import MeshIn, PosLength


@fixture("mesh_cube_shifted", kernels=("mesh",))
def _mesh_cube_shifted(kernel: str, dx_mm: float = 5, size_mm: float = 10) -> tuple[Any, dict[str, float]]:
    """fixture:cube of edge size_mm moved dx_mm along +x (x from dx - s/2 to dx + s/2, y centred, z 0..s). With
    fixture:cube it overlaps (s - |dx|) s^2: cube minus this cube leaves min(|dx|, s) s^2 (500 for s 10, dx 5)."""
    from cad_for_ai.kernel.fixtures import get_fixture

    s, dx = float(size_mm), float(dx_mm)
    cube, _ = get_fixture("cube", size_mm=s)
    keep = min(abs(dx), s) * s * s
    return cube.translate((dx, 0.0, 0.0)), {"volume_mm3": s**3, "cube_minus_this_mm3": keep}


@interface(
    "mesh.retopology",
    version="1.0.0",
    returns={
        "tris": Metric("count", "triangles of the result", priority=0),
        "quads": Metric("count", "quads of the result (0 when quads is false)", priority=0),
        "max_dev_mm": Metric("mm", "largest distance between the input and the result surface", priority=0),
        "area_mm2": Metric("mm2", "surface area of the result"),
    },
    produces="mesh",
    acceptance=[
        Case(
            {"model": "fixture:sphere:r_mm=10", "edge_mm": 1},
            {"area_mm2": (1256.637, 0.005), "max_dev_mm": (0.025, 1.0)},
            "4 pi r^2 = 1256.637 for r 10 (area within 0.5 %); max_dev_mm <= 0.05 at edge 1 mm (0.025 +- 100 %)",
        )
    ],
)
def retopology(model: MeshIn, edge_mm: PosLength, quads: bool = True) -> Any:
    """Rebuild a mesh with even, feature-aligned triangles or quads of about edge_mm (planned).

    Args:
        model: the mesh to rebuild (B-reps are tessellated).
        edge_mm: target edge length of the new mesh.
        quads: quad-dominant output (pairs of triangles), else triangles only.

    Notes:
        Unlike mesh.remesh (which only splits edges), retopology moves vertices along the surface and flips and
        collapses edges for isotropic elements; max_dev_mm is measured like mesh.decimate's Hausdorff distance.
    """


@interface(
    "mesh.boolean_exact",
    version="1.0.0",
    returns={"volume_mm3": Metric("mm3", "volume of the result (exact rational arithmetic)", priority=0)},
    produces="mesh",
    acceptance=[
        Case(
            {"a": "fixture:cube", "b": "fixture:mesh_cube_shifted:dx_mm=5", "op": "cut"},
            {"volume_mm3": (500.0, 1e-12)},
            "rational arithmetic: cube 10 minus the same cube shifted 5 in x leaves 10 x 10 x 5 = 500 exactly",
        )
    ],
)
def boolean_exact(a: MeshIn, b: MeshIn, op: Literal["union", "cut", "intersect"]) -> Any:
    """Union, cut or intersect meshes in exact rational arithmetic (planned).

    Args:
        a: the first operand.
        b: the second operand.
        op: union, cut (a minus b) or intersect.

    Notes:
        For coplanar and nearly degenerate input where mesh.boolean's floating-point result needs the kernel guards;
        labels are kept as in mesh.boolean.
    """
