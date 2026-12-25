"""Unit tests of lib/pip: fits, labelled solids, the relief cutter and the hinge construction."""

from __future__ import annotations

import math

import manifold3d
import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.lib.pip import fit, hinge, relieve
from cad_for_ai.testing import approx


def test_fit_from_printer() -> None:
    """Explicit fits win over the profile's fit.pip_*_mm, the generic defaults fill what the profile lacks; a fit
    of 0 is E_PARAM_RANGE; fit keys drop trailing zeros."""
    prof = {"fit.pip_radial_mm": 0.3, "fit.pip_face_mm": 0.5}
    got = fit.Fit.from_printer(prof, face=0.4)
    assert (got.radial, got.face, got.bridge) == (0.3, 0.4, 0.6)
    with pytest.raises(CadError):
        fit.Fit.from_printer(None, radial=0.0)
    assert [fit.fit_key(v) for v in (0.25, 0.3, 1.0, 0.125)] == ["0.25", "0.3", "1", "0.125"]


def test_fits_of_the_profile_leave_two_layers_empty() -> None:
    """Two layers of 0.28 mm are 0.56 mm high. A gap taken square to 45 deg faces is sqrt(2) times as high as wide, so
    it needs 0.396 mm, rounded up to 0.40; under a flat ceiling 0.56 are enough. What the caller gives stays, and so
    does the face fit, unless one part prints over the other with it. Powder has no strands that could sag."""
    prof = {"fit.pip_radial_mm": 0.35, "fit.pip_face_mm": 0.45, "fit.pip_bridge_mm": 0.6}
    for layer, want in ((0.12, (0.35, 0.45, 0.6)), (0.2, (0.35, 0.45, 0.6)), (0.28, (0.4, 0.45, 0.6))):
        got = fit.Fit.from_printer({**prof, "layer_mm": layer})
        assert (got.radial, got.face, got.bridge) == approx(want)
        assert got.widened == (("radial",) if layer == 0.28 else ())
    coarse = {**prof, "layer_mm": 0.35}
    for over, face in ((("radial", "bridge"), 0.45), (("radial", "face", "bridge"), 0.5)):
        got = fit.Fit.from_printer(coarse, over=over)
        assert (got.radial, got.face, got.bridge) == approx((0.5, face, 0.7)) and got.widened == over
    given = fit.Fit.from_printer(coarse, radial=0.35, face=0.45, bridge=0.5, over=("radial", "face", "bridge"))
    assert (given.radial, given.face, given.bridge, given.widened) == (0.35, 0.45, 0.5, ())
    assert [fit.least_fit(name, 0.35) for name in ("radial", "face", "bridge")] == approx([0.495, 0.495, 0.7], abs=1e-3)
    powder = fit.Fit.from_printer({**coarse, "process": "sls"})
    assert (powder.radial, powder.bridge, powder.widened) == (0.35, 0.6, ())
    assert [fit.strand_layer(p) for p in (coarse, {**coarse, "process": "sls"}, None)] == [0.35, 0, 0]
    assert fit.printer_gap({"fit.pip_radial_mm": 0.3}) == 0.3 and fit.printer_gap(None) == 0.35


def test_labelled_union_and_specks() -> None:
    """labelled() stamps one face id on every triangle (kept through a boolean); drop_specks removes bodies below
    the volume limit; polygon_circumradius inverts the apothem."""
    a = fit.labelled(manifold3d.Manifold.cube((2.0, 2.0, 2.0)), 7)
    b = fit.labelled(manifold3d.Manifold.cube((1.0, 1.0, 1.0)).translate((1.5, 0.0, 0.0)), 9)
    u = fit.union([a, b, None])
    assert set(np.unique(np.asarray(u.to_mesh64().face_id)).tolist()) == {7, 9}
    tiny = manifold3d.Manifold.cube((0.1, 0.1, 0.1)).translate((10.0, 0.0, 0.0))
    assert len(fit.drop_specks(a + tiny).decompose()) == 1
    apart = a + manifold3d.Manifold.cube((1.0, 1.0, 1.0)).translate((5.0, 0.0, 0.0))
    assert fit.drop_specks(apart + tiny).volume() == approx(9.0)
    assert fit.polygon_circumradius(math.cos(math.pi / 8), 8) == approx(1.0)


def test_relief_cutter_steps() -> None:
    """A 10 mm cube, layer tops 0.2, 0.4, 0.6, depth 0.4 and inset 0.4: two steps of 0.4 and 0.2 (the third layer
    starts at the depth); cutting gives first and second layer sections of 9.2^2 and 9.6^2."""
    cube = manifold3d.Manifold.cube((10.0, 10.0, 10.0))
    r = relieve.relief_cutter(cube, [0.2, 0.4, 0.6], 0.4, 0.4)
    assert r.steps == 2 and r.insets_mm == (approx(0.4), approx(0.2))
    cut = cube - r.cutter
    assert cut.slice(0.1).area() == approx(9.2**2, abs=1e-9) and cut.slice(0.3).area() == approx(9.6**2, abs=1e-9)
    assert cut.slice(0.5).area() == approx(100.0, abs=1e-9)


def test_parse_and_trim_knuckles() -> None:
    """Knuckles are sorted; touching a/b knuckles are trimmed by half the face gap each; same-part neighbours are
    not trimmed; the smallest a/b gap is reported."""
    ks = hinge.parse_knuckles(
        [
            {"start_mm": 10, "length_mm": 5, "part": "b"},
            {"start_mm": 0, "length_mm": 10, "part": "a"},
            {"start_mm": 16, "length_mm": 4, "part": "b"},
        ]
    )
    assert [k.start for k in ks] == [0, 10, 16]
    trimmed, gap = hinge._trim(ks, 0.4)
    assert trimmed[0].end == approx(9.8) and trimmed[1].start == approx(10.2) and trimmed[1].end == 15.0
    assert trimmed[2].start == 16.0 and gap == approx(0.4)


def test_frame_and_teardrop() -> None:
    """The frame is right-handed (w = z x u, z, u; det +1) with the axis point as origin; the teardrop's gable
    edges rise at exactly 45 deg from the 45 deg vertices to the apex r sqrt(2)."""
    m = hinge.frame((1.0, 2.0, 4.0), (0.0, 1.0, 0.0))
    assert np.linalg.det(m[:3, :3]) == approx(1.0) and m[:3, 0] == approx(np.array([-1.0, 0.0, 0.0]))
    td = hinge.teardrop(2.0, -3.0, 64)
    pts = np.vstack([np.asarray(p) for p in td.to_polygons()])
    top = pts[np.argmax(pts[:, 1])]
    assert top == approx(np.array([0.0, 2.0 * math.sqrt(2.0)]), abs=1e-9)
    assert pts[:, 1].min() == approx(-3.0)


def test_pin_facets_are_45_degrees() -> None:
    """The pin pyramid's facets make exactly 45 deg with the axis: each facet's normal has axial component
    1/sqrt(2) (in the local frame, the axis is z)."""
    pin = hinge._pyramid(2.0, 0.0, 1, 64)
    mm = pin.to_mesh64()
    v = np.asarray(mm.vert_properties)[:, :3]
    t = np.asarray(mm.tri_verts)
    n = np.cross(v[t[:, 1]] - v[t[:, 0]], v[t[:, 2]] - v[t[:, 0]])
    n /= np.linalg.norm(n, axis=1)[:, None]
    side = n[np.abs(n[:, 2] + 1.0) > 1e-9]  # drop the base
    assert side[:, 2] == approx(np.full(len(side), math.sqrt(0.5)), abs=1e-9)


def test_knuckle_radius_and_pockets() -> None:
    """R = pin_r + radial sqrt(2) / cos(pi/64) + max(0, bridge - radial sqrt(2)) + wall = 2 + 0.4956 + 0.1050 + 1.2.
    Over the pin's top ridge the pocket's ceiling is (pocket - pin circumradius) + lift = radial sqrt(2) / cos(pi/64)
    + bridge - radial sqrt(2) above it (>= fit_bridge, 0.6006): a thin vertical needle at x = 9 (inside the b
    knuckle, 1.225 mm from the pin's base) from the pin's top up meets part b that far up."""
    ks = hinge.parse_knuckles(
        [
            {"start_mm": 0, "length_mm": 8, "part": "a"},
            {"start_mm": 8, "length_mm": 8, "part": "b"},
            {"start_mm": 16, "length_mm": 8, "part": "a"},
        ]
    )
    s = hinge.build(hinge.Hinge(origin=(0.0, 0.0, 4.0), axis=(1.0, 0.0, 0.0), knuckles=ks, pin_r=2.0, fit=fit.Fit()))
    cos_n = math.cos(math.pi / 64)
    lift = 0.6 - 0.35 * math.sqrt(2.0)
    assert s.knuckle_r == approx(2.0 + 0.35 * math.sqrt(2.0) / cos_n + lift + 1.2)
    d = 9.0 - 7.775
    pin_top = 4.0 + 2.0 - d / cos_n
    needle = manifold3d.Manifold.cube((1e-6, 1e-6, 3.0), center=True).translate((9.0, 0.0, pin_top + 1.5 + 1e-6))
    ceiling = (needle ^ s.add_b).bounding_box()[2]
    assert ceiling - pin_top == approx(0.35 * math.sqrt(2.0) / cos_n + lift, abs=1e-4)
    assert ceiling - pin_top >= 0.6


def test_swivel_sizes_and_cavity() -> None:
    """Scale 1 with the generic fits (0.35 / 0.45 / 0.6), line 0.4 and layer 0.2: neck r 2.5; the tongue 2.0 high
    under a slot ceiling 0.6 higher (2.6); the seat max(0.8 x 2.5, 4 x 0.2 + 0.4) = 2.0 over it (flare from 4.6 to
    6.1), the head 1.0 high (to 7.1), the cone in to the flat top r 1.0 at 7.1 + 3.0 = 10.1, the ceiling max(0.35,
    0.6) over it (10.7) and the cover max(5 x 0.2, 0.5 x 2.5) = 1.25 on top (ring height 11.95). The cavity profile
    is the pin's grown by fit_radial / cos(pi/64) round the neck (the polygon-exact revolution), one line wider in the
    bridge relief just over the slot ceiling, and reaches the ceiling over the top. Smallest scale: (0.35 + 2 x 0.4)
    / (0.6 x 2.5 cos(pi/64)) = 0.7676."""
    from cad_for_ai.lib.pip import swivel

    cos_n = math.cos(math.pi / 64)
    sz = swivel.sizes(1.0, fit.Fit(), 0.4, 0.2)
    assert (sz.neck_r, sz.tongue_h, sz.slot_top, sz.neck_top) == (2.5, 2.0, approx(2.6), approx(4.6))
    assert (sz.head_top, sz.pin_top, sz.ceiling, sz.ring_h) == (approx(7.1), approx(10.1), approx(10.7), approx(11.95))
    prof = swivel._cavity_profile(sz)

    def width_at(z: float) -> float:
        return (prof ^ manifold3d.CrossSection.square((20.0, 1e-3)).translate((0.0, z))).bounds()[2]

    assert width_at(1.0) == approx(2.5 + 0.35 / cos_n, abs=1e-9)
    assert width_at(2.8) == approx(2.5 + (0.35 + 0.4) / cos_n, abs=1e-9)
    assert width_at(4.2) == approx(2.5 + 0.35 / cos_n, abs=1e-9)
    assert prof.bounds()[3] == approx(10.7, abs=1e-9)
    assert swivel.min_scale(fit.Fit(), 0.4, 0.2) == approx(1.15 / (1.5 * cos_n))
