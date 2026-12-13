"""Unit tests of lib/formats/sidecar.py: canonical triangle digests, run-length codes, units precedence, records and
fingerprint re-matching (section 2.6 and 8.2)."""

from __future__ import annotations

import manifold3d
import numpy as np
import pytest

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.kernel.model import Intent
from cad_for_ai.lib.formats import sidecar


def _box() -> MeshModel:
    return MeshModel.from_manifold(manifold3d.Manifold.cube((10, 20, 30)), feature="plate", roles_by_normal=True)


def test_canonical_digest_ignores_triangle_order_and_corner_rotation() -> None:
    """Reordering triangles and rotating each triangle's corners (orientation kept) leaves the digest; flipping one
    triangle (orientation changed) or moving a vertex by one float32 step changes it."""
    verts, tris, _ = _box().arrays()
    corners = verts[tris]
    order, digest = sidecar.canonical_triangles(corners)
    rng = np.random.default_rng(1)
    perm = rng.permutation(len(corners))
    rotated = np.stack([np.roll(c, -int(k), axis=0) for c, k in zip(corners[perm], rng.integers(0, 3, len(perm)))])
    _order2, digest2 = sidecar.canonical_triangles(rotated)
    assert digest2 == digest
    assert np.array_equal(np.sort(order), np.arange(len(corners)))
    flipped = corners.copy()
    flipped[0] = flipped[0][[0, 2, 1]]
    assert sidecar.canonical_triangles(flipped)[1] != digest
    moved = corners.copy()
    moved[0, 0, 0] = np.nextafter(np.float32(moved[0, 0, 0]), np.float32(np.inf))
    assert sidecar.canonical_triangles(moved)[1] != digest


def test_canonical_digest_is_float32_tolerant() -> None:
    """Corners stored as float32 (STL, glTF) give the same digest as their float64 originals."""
    verts, tris, _ = _box().arrays()
    corners = verts[tris] + 0.123456789012
    as32 = corners.astype(np.float32).astype(np.float64)
    assert sidecar.canonical_triangles(as32)[1] == sidecar.canonical_triangles(corners)[1]


def test_rle_round_trip_and_broken_runs() -> None:
    """[label, run, ...] decodes to the original; runs that do not cover n values give None."""
    a = np.array([3, 3, 3, 0, 5, 5, 3], dtype=np.uint32)
    runs = sidecar.rle_encode(a)
    assert runs == [3, 3, 0, 1, 5, 2, 3, 1]
    assert np.array_equal(sidecar.rle_decode(runs, len(a)), a)
    assert sidecar.rle_decode(runs, len(a) + 1) is None
    assert sidecar.rle_decode([1, 2, 3], 5) is None
    assert sidecar.rle_encode(np.zeros(0)) == []


def test_units_precedence(ws: object) -> None:
    """units= > the file's declared unit > the record's unit > settings.unitless_files (assumed); units= that replaces
    a declared unit names it in `overrides` (warn_assumed then warns W_UNITS_ASSUMED); a record that no longer matches
    the file (record_ok false) is not used and is named in `stale`."""
    rec = {"units": "in"}
    got = sidecar.resolve_units("cm", declared="m", record=rec)
    assert got == sidecar.Units("cm", 10.0, "param", overrides="m")
    assert sidecar.resolve_units("mm", declared="mm").overrides is None
    stale = sidecar.resolve_units(None, record=rec, record_ok=False)
    assert (stale.unit, stale.source, stale.assumed, stale.stale) == ("mm", "assumed", True, "in")
    assert sidecar.resolve_units(None, declared="m", declared_source="gltf_metres", record=rec).scale == 1000.0
    got = sidecar.resolve_units(None, record=rec)
    assert (got.unit, got.scale, got.source, got.assumed) == ("in", 25.4, "sidecar", False)
    assumed = sidecar.resolve_units(None, ctx=Ctx(op="io.read"))
    assert (assumed.unit, assumed.scale, assumed.source, assumed.assumed) == ("mm", 1.0, "assumed", True)
    with pytest.raises(CadError) as info:
        sidecar.resolve_units("furlong")
    assert info.value.code == "E_UNIT_UNKNOWN"


def test_import_feature_rule() -> None:
    """The generated read<n> feature gives import (2.6: imported faces are import.f<k>); an explicit one is kept."""
    assert sidecar.import_feature(Ctx(op="io.read", feature="read1")) == "import"
    assert sidecar.import_feature(Ctx(op="io.read", feature="")) == "import"
    assert sidecar.import_feature(Ctx(op="io.read", feature="bracket")) == "bracket"
    assert sidecar.feature_of({"feature": "lid"}) == "lid"
    assert sidecar.feature_of({"feature": "Bad Name"}) == "import"


def test_triangle_record_restores_labels_only_on_matching_digest() -> None:
    """A record restores the labels and names of the same triangles in any order; other triangles give None."""
    box = _box()
    verts, tris, labels = box.arrays()
    corners = verts[tris]
    record = sidecar.triangle_record(box, corners=corners, labels=labels, units="mm")
    assert record["tris"] == 12 and record["kind"] == "mesh"
    perm = np.random.default_rng(3).permutation(12)
    got = sidecar.labels_from_record(record, corners[perm])
    assert got is not None
    restored, names = got
    assert [names.name(int(x)) for x in restored] == [box.names.name(int(x)) for x in labels[perm]]
    edited = corners.copy()
    edited[:, :, 0] += 1.0
    assert sidecar.labels_from_record(record, edited) is None


def test_record_material_map_drops_or_remaps() -> None:
    """material_map {} drops label materials (formats without materials); {2: 0} remaps index 2 to 0."""
    from cad_for_ai.kernel.names import NameTable

    box = _box()
    verts, tris, labels = box.arrays()
    table = NameTable()
    for label, nm in box.names.items():
        table.add(nm, [label], material=2)
    painted = box.evolve(names=table)
    dropped = sidecar.triangle_record(painted, corners=verts[tris], labels=labels, units="mm", material_map={})
    assert "materials" not in dropped["names"]
    remapped = sidecar.triangle_record(painted, corners=verts[tris], labels=labels, units="mm", material_map={2: 0})
    assert set(remapped["names"]["materials"].values()) == {0}


def test_rematch_rebinds_names_after_a_small_move() -> None:
    """A box moved by 1 mm along x: every face keeps its type, area and direction; c_pos = 1 / 37.417 = 0.0267, so
    confidence = 1 - 0.4 x 0.0267 = 0.989 >= 0.9 and all six names rebind (W_REF_UNSTABLE says so)."""
    from cad_for_ai.kernel import guards
    from cad_for_ai.kernel.segment import segment

    box = _box()
    verts, tris, labels = box.arrays()
    record = sidecar.triangle_record(box, corners=verts[tris], labels=labels, units="mm")
    moved = segment(box.translate((1.0, 0.0, 0.0)), feature="import")
    with guards.collect_warnings() as warned:
        out, rebound, unbound = sidecar.rematch_names(moved, record, feature="import", ctx=None, name="x.stl", why="t")
    assert (rebound, unbound) == (6, 0)
    assert sorted(out.names.names()) == sorted(box.names.names())
    assert [w["code"] for w in warned] == ["W_REF_UNSTABLE"]


def test_tags_and_intents_validated_on_restore() -> None:
    """An intent whose target is gone is dropped with W_INTENT_LOST; a resolving tag is kept."""
    from cad_for_ai.kernel import guards

    box = _box().evolve(
        tags={"mount": "plate.bottom"},
        intents=(
            Intent("wall", "min_wall", ("plate.top",), {"min_mm": 1.2}),
            Intent("gone", "min_wall", ("plate.missing",), {"min_mm": 1.2}),
        ),
    )
    with guards.collect_warnings() as warned:
        out = sidecar.check_tags_intents(box, None)
    assert dict(out.tags) == {"mount": "plate.bottom"}
    assert [i.id for i in out.intents] == ["wall"]
    assert "W_INTENT_LOST" in [w["code"] for w in warned]


def test_record_files_round_trip(tmp_path: object) -> None:
    """write_record_file writes <file>.cadforai.json; read_record_file reads it back; other JSON is not a record."""
    from pathlib import Path

    target = Path(str(tmp_path)) / "part.stl"
    target.write_bytes(b"x")
    side = sidecar.write_record_file(target, {"cadforai": 1, "kind": "mesh", "units": "mm"})
    assert side.name == "part.stl.cadforai.json"
    assert sidecar.read_record_file(target) == {"cadforai": 1, "kind": "mesh", "units": "mm"}
    side.write_text('{"something": "else"}', encoding="utf-8")
    assert sidecar.read_record_file(target) is None
