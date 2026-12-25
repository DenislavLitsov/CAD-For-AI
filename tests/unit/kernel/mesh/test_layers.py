"""Layer plans and exact layer sections (section 4.10.6; regression R-core-0003).

- A plan with first layer f and height h covering H has 1 + ceil((H - f) / h) layers: 100 for H = 20, f = h = 0.2.
- Slice heights are mid-layer: (top[i-1] + top[i]) / 2 with top[-1] = 0; a last layer that passes the model's top H
  is sliced at (top[-2] + H) / 2, the middle of what it prints.
- A regular n-gon prism has the same section at every height, so sum(area) x h = A_n x H exactly
  (A_n = (n / 2) r^2 sin(2 pi / n)).
- For a sphere the midpoint rule errs by pi R h^2 / 6 = 0.2094 mm3 (R 10, h 0.2) for the exact sphere; the
  polyhedron's sum lies within that of the polyhedron's own volume.
"""

from __future__ import annotations

import math
import time

import manifold3d as m3
import numpy as np
import pytest

from cad_for_ai.kernel.layers import LayerPlan, layer_sections
from cad_for_ai.kernel.mesh import MeshModel


def sphere32k() -> MeshModel:
    m = MeshModel.from_manifold(m3.Manifold.sphere(10.0, 256), feature="ball")
    assert m.tris() == 32768
    return m


def test_plan_tops_mids_and_counts() -> None:
    plan = LayerPlan()
    assert plan.count(20.0) == 100
    assert plan.tops(1.0) == pytest.approx([0.2, 0.4, 0.6, 0.8, 1.0])
    assert plan.mids(1.0) == pytest.approx([0.1, 0.3, 0.5, 0.7, 0.9])
    assert plan.count(1.01) == 5  # slicers cut layer 6 at 1.1, above the part: it prints nothing
    assert plan.count(1.11) == 6
    assert plan.count(0.0) == 0
    first = LayerPlan(first_mm=0.3, height_mm=0.2)
    assert first.tops(1.0) == pytest.approx([0.3, 0.5, 0.7, 0.9, 1.1])
    assert first.mids(0.6)[:2] == pytest.approx([0.15, 0.4])
    var = LayerPlan(z_tops_mm=(0.2, 0.3, 0.5))
    assert var.tops(0.45) == pytest.approx([0.2, 0.3, 0.5])
    assert var.tops(0.9) == pytest.approx([0.2, 0.3, 0.5, 0.7, 0.9])
    with pytest.raises(ValueError):
        LayerPlan(height_mm=0.0)
    with pytest.raises(ValueError):
        LayerPlan(z_tops_mm=(0.3, 0.2))


def test_plan_from_profile() -> None:
    plan = LayerPlan.from_profile({"layer_mm": 0.28, "first_layer_mm": 0.3})  # type: ignore[arg-type]
    assert (plan.first_mm, plan.height_mm) == (0.3, 0.28)


def test_400_exact_slices_of_a_32k_sphere_are_fast_and_complete() -> None:
    model = sphere32k()
    plan = LayerPlan(first_mm=0.05, height_mm=0.05)
    best = math.inf
    for _ in range(3):
        start = time.perf_counter()
        sections = layer_sections(model, plan)
        best = min(best, time.perf_counter() - start)
    assert len(sections) == 400
    assert not any(cs.is_empty() for cs in sections)
    assert best < 0.3


def test_prism_slices_sum_to_its_volume() -> None:
    """64-gon prism r 10, h 20 resting on z = 0: sum(area) x 0.2 = A_64(10) x 20 to 1e-9 relative."""
    prism = MeshModel.from_manifold(m3.Manifold.cylinder(20.0, 10.0, -1.0, 64), feature="prism")
    sections = layer_sections(prism, LayerPlan())
    assert len(sections) == 100
    total = sum(cs.area() for cs in sections) * 0.2
    exact = 64 / 2 * 100 * math.sin(2 * math.pi / 64) * 20
    assert total == pytest.approx(exact, rel=1e-9)
    assert prism.volume_mm3() == pytest.approx(exact, rel=1e-9)


def test_prism_fixture_slices_sum_to_its_volume() -> None:
    from cad_for_ai.kernel.fixtures import get_fixture

    try:
        model, exact = get_fixture("prism")
    except NotImplementedError:
        pytest.skip("kernel.fixtures is not implemented yet")
    sections = layer_sections(model, LayerPlan())
    assert len(sections) == 100
    assert sum(cs.area() for cs in sections) * 0.2 == pytest.approx(exact["volume_mm3"], rel=1e-9)


def test_sphere_slices_follow_the_midpoint_rule() -> None:
    bound = math.pi * 10 * 0.2**2 / 6
    assert bound == pytest.approx(0.2094, abs=1e-4)
    model = sphere32k()
    sections = layer_sections(model, LayerPlan())
    assert len(sections) == 100
    total = sum(cs.area() for cs in sections) * 0.2
    assert abs(total - model.volume_mm3()) <= bound


@pytest.mark.parametrize(
    ("height", "layers"),
    [
        (20.0, 100),
        (20.0006, 100),  # the top of a round knuckle that ends just above a layer
        (float(np.float32(20.2)), 101),  # a box read from an STL file: 20.200000762939453
        (float(np.float32(20.4)), 102),  # 20.399999618530273
        (20.05, 100),
        (20.0989, 100),
        (20.11, 101),
        (20.15, 101),
        (0.05, 0),  # thinner than half a layer: nothing prints
        (0.0989, 0),
        (0.11, 1),
        (0.29, 1),
    ],
)
def test_a_part_that_ends_below_the_middle_of_a_layer_has_no_such_layer(height: float, layers: int) -> None:
    """Slicers cut every layer in its middle (print_z + height / 2) and stop where that lies above the part, so what
    ends less than half a layer above the last full one is not printed. The same with explicit layer heights, where the
    last one repeats above them, and for a first layer of another height."""
    plan = LayerPlan()
    assert plan.count(height) == len(plan.mids(height)) == layers
    assert all(0 < z < height for z in plan.mids(height))
    box = MeshModel.from_manifold(m3.Manifold.cube((10.0, 10.0, height)), feature="slab")
    sections = layer_sections(box, plan)
    assert [cs.area() for cs in sections] == pytest.approx([100.0] * layers, rel=1e-12)


def test_the_last_layer_of_a_plan_with_other_heights() -> None:
    """First layer 0.3 then 0.2; heights read from a toolpath (0.2, 0.3, 0.5), the last of which goes on above."""
    first = LayerPlan(first_mm=0.3, height_mm=0.2)
    assert [first.count(z) for z in (0.14, 0.16, 0.39, 0.41, 0.59, 0.61)] == [0, 1, 1, 2, 2, 3]
    read = LayerPlan(z_tops_mm=(0.2, 0.3, 0.5))
    assert [read.count(z) for z in (0.09, 0.11, 0.24, 0.26, 0.39, 0.41, 0.59, 0.61, 0.79, 0.81)] == [
        *(0, 1, 1, 2, 2, 3, 3, 4, 4, 5),
    ]


@pytest.mark.parametrize(("height", "layers"), [(20.1, 101), (20.3, 102), (2.5, 13), (0.1, 1)])
def test_a_partial_top_layer_is_sliced_inside_the_part(height: float, layers: int) -> None:
    """A flat top exactly in the middle of a layer (H = k h + h/2) still ends with that layer: 101 for 20.1, 102 for
    20.3, 13 for 2.5, 1 for 0.1 (in a slicer the last digit decides). Its nominal middle would lie on the top face,
    where Manifold.slice is empty (R-core-0003: no layer is missing); it is sliced in the middle of the part it
    prints, (bottom + H) / 2, so every layer of the 10 x 10 box has the full 100 mm2."""
    plan = LayerPlan()
    box = MeshModel.from_manifold(m3.Manifold.cube((10.0, 10.0, height)), feature="slab")
    mids = plan.mids(height)
    assert len(mids) == plan.count(height) == layers
    bottom = 0.2 * (layers - 1)
    assert mids[-1] == pytest.approx((bottom + height) / 2, abs=1e-12)
    assert 0.0 < mids[-1] < height
    sections = layer_sections(box, plan)
    assert len(sections) == layers
    assert all(cs.area() == pytest.approx(100.0, rel=1e-12) for cs in sections)
    raised = MeshModel.from_manifold(m3.Manifold.cube((10.0, 10.0, height)).translate((0, 0, 3.7)), feature="slab")
    assert all(cs.area() == pytest.approx(100.0, rel=1e-12) for cs in layer_sections(raised, plan))


def test_sections_are_relative_to_the_lowest_point() -> None:
    raised = MeshModel.from_manifold(m3.Manifold.cube((10, 10, 1.0)).translate((0, 0, 7.0)), feature="slab")
    sections = layer_sections(raised, LayerPlan())
    assert len(sections) == 5
    assert all(cs.area() == pytest.approx(100.0) for cs in sections)
    assert np.allclose([s.area() for s in layer_sections(raised, LayerPlan(0.5, 0.5))], 100.0)
