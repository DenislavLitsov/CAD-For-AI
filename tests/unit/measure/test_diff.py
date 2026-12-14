"""lib/measure/diff.py: surface shifts per face type and the name-then-fingerprint pairing."""

from __future__ import annotations

from cad_for_ai.kernel.model import FaceProps
from cad_for_ai.lib.measure import diff as ld
from cad_for_ai.testing import approx


def _props(kind: str, **kw: object) -> FaceProps:
    base: dict[str, object] = {
        "id": 0,
        "name": None,
        "type": kind,
        "area_mm2": 100.0,
        "centroid_mm": (0.0, 0.0, 0.0),
        "normal": None,
        "axis": None,
        "axis_point_mm": None,
        "radius_mm": None,
        "half_angle_deg": None,
        "convex": None,
        "fit_rms_mm": None,
    }
    base.update(kw)
    return FaceProps(**base)  # type: ignore[arg-type]


def test_surface_shift() -> None:
    """A plane z = 0 slid within itself does not move (0) but lifted by 2 moves 2; a cylinder's axis moved by (3, 4)
    moves 5 whatever slides along it; a sphere's centre moved by 1 moves 1; different types fall back to the
    centroid distance."""
    p0 = _props("plane", normal=(0.0, 0.0, 1.0))
    assert ld.surface_shift(p0, _props("plane", normal=(0.0, 0.0, 1.0), centroid_mm=(7.0, 1.0, 0.0))) == 0.0
    assert ld.surface_shift(p0, _props("plane", normal=(0.0, 0.0, 1.0), centroid_mm=(0.0, 0.0, 2.0))) == approx(2.0)
    c0 = _props("cyl", axis=(0.0, 0.0, 1.0), axis_point_mm=(0.0, 0.0, 0.0), radius_mm=5.0)
    c1 = _props("cyl", axis=(0.0, 0.0, 1.0), axis_point_mm=(3.0, 4.0, 9.0), radius_mm=5.0)
    assert ld.surface_shift(c0, c1) == approx(5.0)
    s0 = _props("sphere", axis_point_mm=(0.0, 0.0, 0.0))
    assert ld.surface_shift(s0, _props("sphere", axis_point_mm=(1.0, 0.0, 0.0))) == approx(1.0)
    assert ld.surface_shift(p0, _props("cyl", centroid_mm=(0.0, 3.0, 4.0))) == approx(5.0)


def test_pairing_by_name_then_fingerprint() -> None:
    """a: top (plane z 10) and wall (cyl); b: top lifted by 1 and an unnamed cylinder at the same place as the wall:
    top pairs by name and moved 1; the cylinder pairs by fingerprint (confidence 1) and is unchanged; a plane only
    in b is added."""
    top_a = ld.FaceRec(0, "p.top", _props("plane", normal=(0.0, 0.0, 1.0), centroid_mm=(0.0, 0.0, 10.0)), "p.top")
    wall = _props(
        "cyl", axis=(0.0, 0.0, 1.0), axis_point_mm=(0.0, 0.0, 5.0), radius_mm=2.0, centroid_mm=(0.0, 0.0, 5.0)
    )
    wall_a = ld.FaceRec(1, "h.wall", wall, "h.wall")
    top_b = ld.FaceRec(0, "p.top", _props("plane", normal=(0.0, 0.0, 1.0), centroid_mm=(0.0, 0.0, 11.0)), "p.top")
    wall_b = ld.FaceRec(1, None, wall, "face:1@00000000")
    extra = ld.FaceRec(2, "x.side", _props("plane", normal=(1.0, 0.0, 0.0), centroid_mm=(9.0, 0.0, 5.0)), "x.side")
    got = ld.diff([top_a, wall_a], [top_b, wall_b, extra], size_mm=30.0, tol_mm=1e-6)
    assert got.moved == [["p.top", approx(1.0)]] and got.unchanged == 1 and got.rematched == 1
    assert got.added == ["x.side"] and got.removed == []
