"""Metric thread design diameters, handedness, fit allowance and screw-motion volume in both kernels."""

from __future__ import annotations

import math
import sys

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import call


def test_m6_basic_dimensions() -> None:
    result = call("std.thread", spec="M6", length_mm=1)
    assert {k: result.data[k] for k in ("d_mm", "pitch_mm", "d2_mm", "d1_mm", "d3_mm")} == pytest.approx(
        {"d_mm": 6, "pitch_mm": 1, "d2_mm": 5.350, "d1_mm": 4.917, "d3_mm": 4.773}, abs=0.0005
    )
    mesh = result.models["out"]
    # A right-hand ridge passes +Y at 1/4 pitch, then -Y at 3/4 pitch.
    pts = np.array([[0, 2.8, 0.25], [0, -2.8, 0.25], [0, 2.8, 0.75], [0, -2.8, 0.75]])
    assert (mesh.winding(pts) != 0).tolist() == [True, False, False, True]


@pytest.mark.parametrize("kernel", ["mesh", pytest.param("brep", marks=pytest.mark.brep)])
@pytest.mark.parametrize("internal", [False, True])
def test_left_hand_phase_and_volume(kernel, internal):
    part = call("std.thread", spec="M6", length_mm=1.75, internal=internal, hand="left", kernel=kernel)
    assert part.data["hand"] == "left" and part.data["lead_mm"] == -1
    shape = part.models["out"]
    pts = [(0, 2.8, 0.25), (0, -2.8, 0.25), (0, 2.8, 0.75), (0, -2.8, 0.75)]
    if kernel == "mesh":
        assert shape.volume_mm3() == pytest.approx(1.75 * _m6_area(internal), rel=0.002)
        inside = (shape.winding(np.array(pts)) != 0).tolist()
    else:
        import build123d as bd

        solid = bd.Solid(shape.shape)
        assert solid.is_valid
        assert solid.volume == pytest.approx(1.75 * _m6_area(internal), rel=1e-4)
        inside = [solid.is_inside(p) for p in pts]
    assert inside == [False, True, True, False]


def test_left_hand_thread_inside_mating_bore():
    import manifold3d as md

    params = {"spec": "M6x1", "hand": "left", "length_mm": 1.5, "allowance_mm": 0.05}
    rod = call("std.thread", **params).models["out"].manifold
    cutter = call("std.thread", **params, internal=True).models["out"].manifold
    body = md.Manifold.cylinder(1.5, 6, quality=48) - cutter
    rotated = rod.rotate((0, 0, 90))
    assert (rotated.translate((0, 0, -0.25)) ^ body).volume() == pytest.approx(0, abs=1e-6)
    assert (rotated.translate((0, 0, 0.25)) ^ body).volume() > 0.1


def test_fine_thread_and_allowance() -> None:
    result = call("std.thread", spec="m8 × 1.0", length_mm="2 mm", allowance_mm=0.1)
    assert result.data["d2_mm"] == pytest.approx(7.350, abs=0.0005)
    assert result.data["pitch_mm"] == 1
    for internal in [False, True]:
        out = call("std.thread", spec="M8x1", length_mm=1, internal=internal, allowance_mm=0.1, feature="test")
        assert all(out.data[key] == result.data[key] for key in ("d_mm", "pitch_mm", "d2_mm", "d1_mm", "d3_mm"))
        assert out.data["internal"] == internal and out.data["turns"] == 1
        delta = 0.2 if internal else -0.2
        assert out.data["surface_pitch_d_mm"] == pytest.approx(out.data["d2_mm"] + delta)
        assert out.data["surface_major_mm"] == pytest.approx(out.data["d_mm"] + delta)
        mesh = out.models["out"]
        verts, faces, labels = mesh.arrays()
        flank = np.unique(faces[np.isin(labels, mesh.names.ids("test.thread"))])
        radii = np.linalg.norm(verts[flank, :2], axis=1)
        assert radii.max() == pytest.approx(4.1 if internal else 3.9, abs=1e-6)
        root = out.data["d1_mm" if internal else "d3_mm"] / 2
        assert out.data["surface_minor_mm"] == pytest.approx(2 * root + delta)
        assert radii.min() == pytest.approx(root + (0.1 if internal else -0.1), abs=1e-6)


@pytest.mark.parametrize("spec,pitch", [("M3", 0.5), ("M6", 1), ("M8x1", 1), ("M12", 1.75)])
def test_thread_pair_follows_screw_motion(spec, pitch):
    import manifold3d as md

    def part(internal):
        result = call("std.thread", spec=spec, internal=internal, allowance_mm=0.05, length_mm=2 * pitch)
        return result.models["out"].manifold

    rod = part(False)
    bored = md.Manifold.cylinder(2 * pitch, 9, quality=64) - part(True)
    for angle in (0, 90, 180):
        advanced = rod.rotate((0, 0, angle)).translate((0, 0, pitch * angle / 360))
        assert (advanced ^ bored).volume() == pytest.approx(0, abs=1e-6)
    assert (rod.rotate((0, 0, 180)) ^ bored).volume() > 0.1


def _m6_area(internal: bool) -> float:
    """Polar area equals pi times the mean squared radius. The major flat covers 1/8 of the pitch and
    the linear flanks cover 5/8. The remaining 1/4 is an internal flat or the external circular root."""
    h = math.sqrt(3) / 2
    a, b = 3, 3 - 5 * h / 8
    mean_square = a**2 / 8 + (5 / 8) * (a**2 + a * b + b**2) / 3
    if internal:
        return math.pi * (mean_square + b**2 / 4)
    # Integrate (c - sqrt(rho^2 - z^2))^2 over [-1/8, 1/8], where c = arc centre radius.
    rho, v = h / 6, 1 / 8
    c = b + rho / 2
    root = 2 * v * (c**2 + rho**2 - v**2 / 3) - 2 * c * (v * rho / 2 + rho**2 * math.pi / 3)
    return math.pi * (mean_square + root)


@pytest.mark.parametrize("internal", [False, True])
def test_thread_volume(internal: bool) -> None:
    out = call("std.thread", internal=internal, length_mm=2.375, feature="screw").models["out"]
    assert out.volume_mm3() == pytest.approx(2.375 * _m6_area(internal), rel=0.002)
    assert set(out.names.names()) == {"screw.thread", "screw.top", "screw.bottom"}


@pytest.mark.brep
@pytest.mark.parametrize("internal", [False, True])
def test_brep_thread(internal: bool) -> None:
    import build123d as bd

    out = call("std.thread", internal=internal, length_mm=2.375, kernel="brep", feature="screw").models["out"]
    solid = bd.Solid(out.shape)
    assert solid.is_valid and solid.volume == pytest.approx(2.375 * _m6_area(internal), rel=1e-4)
    assert "screw.top" in out.names.names() and "screw.bottom" in out.names.names()
    assert solid.is_inside((0, 2.8, 0.25)) and not solid.is_inside((0, -2.8, 0.25))


def test_brep_dependency_is_optional(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "OCP", None)
    monkeypatch.setitem(sys.modules, "build123d", None)
    with pytest.raises(CadError) as err:
        call("std.thread", kernel="brep")
    assert err.value.code == "E_DEP_MISSING" and err.value.retry == {"kernel": "mesh"}
    assert call("std.thread", length_mm=1).models["out"].kind == "mesh"


@pytest.mark.parametrize("spec", ["", "M", "M6x", "M6x1 extra", "M6x-1", "M6x0", "M6x1.25", "M500"])
def test_bad_specs(spec: str) -> None:
    with pytest.raises(CadError) as err:
        call("std.thread", spec=spec)
    assert err.value.code == "E_PARAM_RANGE" and err.value.param == "spec"


def test_invalid_allowance_and_size_limit() -> None:
    with pytest.raises(CadError) as err:
        call("std.thread", allowance_mm=2.4)
    assert err.value.code == "E_PARAM_RANGE" and err.value.retry == {"allowance_mm": 0}
    with pytest.raises(CadError) as err:
        call("std.thread", length_mm=1e7)
    assert err.value.code == "E_TOO_LARGE"
