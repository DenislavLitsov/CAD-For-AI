"""Unit tests of lib/vessel/ribbon: radius functions, ring offsets, exact capacity and wall widths."""

from __future__ import annotations

import math

import manifold3d
import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.lib.vessel import ribbon
from cad_for_ai.testing import approx


def test_radius_expression_and_table() -> None:
    """Expressions are evaluated on arrays of theta (deg) and z (mm), unit literals included; tables interpolate in
    z; an unknown name is E_EXPR_INVALID; a table whose z does not increase is E_PARAM_RANGE."""
    fn = ribbon.radius_function("30mm + 2*sin(radians(6*theta)) + z/10")
    theta = np.array([0.0, 15.0, 45.0])
    assert fn(theta, np.array([0.0, 10.0, 20.0])) == approx(np.array([30.0, 33.0, 30.0]), abs=1e-12)
    assert ribbon.radius_function("max(z, 5) + min(theta, 1)")(np.zeros(2), np.array([1.0, 9.0])) == approx(
        np.array([5.0, 9.0])
    )
    table = ribbon.radius_function([[0, 20], [40, 30]])
    assert table(np.zeros(3), np.array([0.0, 20.0, 40.0])) == approx(np.array([20.0, 25.0, 30.0]))
    with pytest.raises(CadError) as info:
        ribbon.radius_function("30 + r")
    assert info.value.code == "E_EXPR_INVALID" and info.value.param == "mid_radius_mm"
    with pytest.raises(CadError) as info:
        ribbon.radius_function("30 if z else 2")
    assert info.value.code == "E_EXPR_INVALID"
    with pytest.raises(CadError) as info:
        ribbon.radius_function([[10, 20], [0, 30]])
    assert info.value.code == "E_PARAM_RANGE"


def test_radius_expression_with_units() -> None:
    """The formula follows the rules of every other formula: angles keep their unit (sin 30 deg = 0.5), a power belongs
    to the value (30 mm squared + z squared at z = 40 is 50 squared), and a radius is a length."""
    at = (np.array([0.0, 60.0]), np.array([40.0, 40.0]))
    for text, radii in (
        ("30mm + 1cm*sin(30deg)", [35, 35]),
        ("3cm + 2mm*sin(radians(theta) + 30deg)", [31, 32]),
        ("sqrt(30mm**2 + z**2)", [50, 50]),
        ("30 + 2*sin(theta*pi/180)", [30, 30 + math.sqrt(3)]),
        ("30 + 3*abs(radians(theta) - pi)", [30 + 3 * math.pi, 30 + 2 * math.pi]),  # 3 mm for each radian
    ):
        assert ribbon.radius_function(text)(*at) == approx(np.array(radii, dtype=float), rel=1e-12)
    for text, part in (("30deg", "length"), ("30mm + 5g", "mass"), ("theta > 3", "not a number"), ("1/0", "zero")):
        with pytest.raises(CadError) as info:
            ribbon.radius_function(text)(*at)
        assert info.value.code == "E_EXPR_INVALID" and part in info.value.msg and info.value.param == "mid_radius_mm"


def test_offset_ring_and_fold() -> None:
    """A regular 8-gon of circumradius 10 offset by 1 along its vertex normals is the 8-gon of circumradius 11 (the
    normals are radial); 60 ribs of depth 3 on r 30 (rib slopes about 1:1 over 1.6 mm) offset by -2 reverse
    edges: E_GEOM_OP_FAILED."""
    a = 2 * math.pi * np.arange(8) / 8
    ring = np.column_stack([10 * np.cos(a), 10 * np.sin(a)])
    moved = ribbon.offset_ring(ring, 1.0, 0.0)
    assert np.linalg.norm(moved, axis=1) == approx(np.full(8, 11.0))
    a = 2 * math.pi * np.arange(720) / 720
    r = 30 + 3 * np.sin(60 * a)
    ribs = np.column_stack([r * np.cos(a), r * np.sin(a)])
    with pytest.raises(CadError) as info:
        ribbon.offset_ring(ribs, -2.0, 5.0)
    assert info.value.code == "E_GEOM_OP_FAILED" and "z = 5.00" in info.value.msg


def test_capacity_is_exact_for_a_frustum() -> None:
    """Rings of a regular n-gon scaled linearly with z (a frustum): capacity = h/3 (A0 + sqrt(A0 A1) + A1) with
    n-gon areas n/2 r^2 sin(2 pi/n), r from 10 to 20 over 30 mm, plus the top ring's area held for 5 mm more."""
    n = 36
    a = 2 * math.pi * np.arange(n) / n
    unit = np.column_stack([np.cos(a), np.sin(a)])
    zs = np.linspace(0.0, 30.0, 7)
    rings = [unit * (10.0 + z / 3.0) for z in zs]
    a0, a1 = (n / 2 * r * r * math.sin(2 * math.pi / n) for r in (10.0, 20.0))
    expect = 30.0 / 3.0 * (a0 + math.sqrt(a0 * a1) + a1) + a1 * 5.0
    assert ribbon.capacity_mm3(rings, zs, 35.0) == approx(expect, rel=1e-12)


def test_build_and_wall_widths() -> None:
    """A cylinder vessel r 20 (centre), wall 2, floor 1, height 10, round lip: a closed outward mesh; the rings sit
    on every 0.2 mm boundary plus the floor and the lip start (9 mm); the columns n (a multiple of 8) keep the outer
    ring's chords within 0.002 mm (20 (1 - cos(pi/n)) (1 + 1/20) <= 0.002); every mid-layer slice between floor and
    lip is an n-gon ring 2 mm wide (vertex to vertex 2, edge to vertex 2 cos(pi/n)); a section through the floor is
    one contour and is skipped."""
    spec = ribbon.VesselSpec(height_mm=10.0, wall_mm=2.0, floor_mm=1.0)
    built = ribbon.build(ribbon.radius_function("20"), spec)
    mesh = manifold3d.Manifold(
        manifold3d.Mesh(
            vert_properties=np.ascontiguousarray(built.verts, dtype=np.float32),
            tri_verts=np.ascontiguousarray(built.tris, dtype=np.uint32),
        )
    )
    assert mesh.status() == manifold3d.Error.NoError and mesh.volume() > 0
    assert built.inner_z[0] == approx(1.0) and built.inner_z[-1] == approx(9.0)
    n = built.columns
    assert n % 8 == 0 and 21.0 * (1 - math.cos(math.pi / n)) <= 0.002 and built.chord_mm <= 0.002
    lo, hi, layers = ribbon.wall_widths(mesh, [0.5, 1.1, 5.0, 8.9])
    assert layers == 3
    assert lo == approx(2.0 * math.cos(math.pi / n), abs=1e-5) and hi == approx(2.0, abs=1e-5)
    with pytest.raises(CadError) as info:
        ribbon.build(ribbon.radius_function("20"), ribbon.VesselSpec(height_mm=10.0, wall_mm=2.0, floor_mm=9.5))
    assert info.value.code == "E_PARAM_RANGE" and info.value.param == "floor_mm"
    with pytest.raises(CadError) as info:
        ribbon.build(ribbon.radius_function("0.5"), spec)
    assert info.value.code == "E_PARAM_RANGE" and info.value.param == "mid_radius_mm"
