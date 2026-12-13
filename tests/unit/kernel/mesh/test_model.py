"""The Model base behaviour, the model-kind and intent-kind registries, intents and selections (section 4.10.1)."""

from __future__ import annotations

import dataclasses
import os
import types
from pathlib import Path
from types import MappingProxyType
from typing import ClassVar

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.extensions import extension_owner, forget_extension, lookup_extension
from cad_for_ai.kernel import model as km
from cad_for_ai.kernel.model import (
    FaceProps,
    Intent,
    Model,
    Provenance,
    Selection,
    atomic_write_bytes,
    check_intent,
    load_model,
    model_kind,
    read_npz,
    register_intent_kind,
    register_model_kind,
    write_npz,
)
from cad_for_ai.kernel.names import NameTable


@dataclasses.dataclass(frozen=True, eq=False, kw_only=True)
class DotsModel(Model):
    """A test model kind: a few points."""

    kind: ClassVar[str] = "testdots"
    pts: np.ndarray

    def version_hash(self) -> str:
        return self.hash_with(self.pts)

    def bbox(self):  # type: ignore[override]
        lo, hi = self.pts.min(axis=0), self.pts.max(axis=0)
        return tuple(lo.tolist()), tuple(hi.tolist())

    def save(self, stem: Path) -> list[Path]:
        return [write_npz(Path(f"{stem}.npz"), {"pts": self.pts}), self.write_meta(stem, {"count": len(self.pts)})]

    @classmethod
    def load(cls, stem: Path) -> DotsModel:
        rec = cls.read_meta(stem)
        return cls(pts=read_npz(Path(f"{stem}.npz"))["pts"], **cls.base_fields(rec))

    def face_props(self, i: int) -> FaceProps:
        p = tuple(float(c) for c in self.pts[i])
        return FaceProps(i, None, "plane", 1.0 + i, p, (0.0, 0.0, 1.0), None, None, None, None, None, None)


@pytest.fixture
def dots_kind(monkeypatch: pytest.MonkeyPatch) -> type[DotsModel]:
    monkeypatch.delitem(km.MODEL_KINDS, "testdots", raising=False)
    register_model_kind("testdots", DotsModel, ext="npz")
    yield DotsModel
    km.MODEL_KINDS.pop("testdots", None)
    forget_extension("model_kind", "testdots")


def _dots(**kw: object) -> DotsModel:
    pts = np.array([[0.0, 0.0, 0.0], [1.0, 2.0, 3.0]])
    return DotsModel(pts=pts, **kw)  # type: ignore[arg-type]


def test_model_kind_registry(dots_kind: type[DotsModel]) -> None:
    info = model_kind("testdots")
    assert info.cls is DotsModel
    assert lookup_extension("model_kind", "testdots") is info
    assert extension_owner("model_kind", "testdots") == __name__
    assert info.ext == "npz"
    assert info.module == __name__
    register_model_kind("testdots", DotsModel, ext="npz")  # same values: no-op
    # another module may not take the name: the same call made from a function whose module is "some_plugin"

    def register_elsewhere() -> None:
        register_model_kind("testdots", DotsModel, ext="json")

    other = {"__name__": "some_plugin", "register_model_kind": register_model_kind, "DotsModel": DotsModel}
    with pytest.raises(ValueError):
        types.FunctionType(register_elsewhere.__code__, other)()
    with pytest.raises(ValueError):
        register_model_kind("Bad-Name", DotsModel, ext="npz")
    with pytest.raises(ValueError):
        register_model_kind("otherdots", DotsModel, ext="npz")  # cls.kind differs
    with pytest.raises(CadError) as info_err:
        model_kind("nosuchkind")
    assert info_err.value.code == "E_MODEL_LOAD"


def test_builtin_kinds_are_registered() -> None:
    import cad_for_ai.kernel  # noqa: F401  (imports every kernel module)

    for name in ("mesh", "surface", "pointcloud", "toolpath"):
        info = model_kind(name)
        assert info.cls.kind == name
        assert info.module == f"cad_for_ai.kernel.{name}"
        assert lookup_extension("model_kind", name) is info  # in the manifest's extension store
    assert extension_owner("intent_kind", "clearance") == "cad_for_ai.kernel.intents"
    assert "surface" in model_kind("mesh").conversions
    assert "mesh" in model_kind("surface").conversions


def test_base_fields_are_normalised_and_evolve_shares_geometry() -> None:
    m = _dots(tags={"mount": "faces(type=cyl)"}, intents=[], meta={"units_source": "native"})
    assert isinstance(m.tags, MappingProxyType)
    assert isinstance(m.meta, MappingProxyType)
    assert m.intents == ()
    assert isinstance(m.names, NameTable)
    e = m.evolve(tags={"mount": "faces(type=plane)"})
    assert e is not m
    assert e.pts is m.pts
    assert e.tags["mount"] == "faces(type=plane)"
    assert m.tags["mount"] == "faces(type=cyl)"
    with pytest.raises(dataclasses.FrozenInstanceError):
        m.meta = {}  # type: ignore[misc]


def test_version_hash_covers_geometry_names_tags_intents_meta_but_not_provenance() -> None:
    m = _dots()
    h = m.version_hash()
    assert len(h) == 64
    assert _dots().version_hash() == h
    prov = Provenance(op="x.test.op@1.0.0", params_hash="ab", inputs=(), kernels={"manifold3d": "4.0.0"})
    assert m.evolve(provenance=prov).version_hash() == h
    assert m.evolve(tags={"t": "all"}).version_hash() != h
    assert m.evolve(meta={"a": 1}).version_hash() != h
    names = NameTable({1: "pts.top"})
    assert m.evolve(names=names).version_hash() != h
    intent = Intent(id="envelope_1", kind="envelope", targets=("all",), params={"max_size_mm": [1, 2, 3]})
    assert m.evolve(intents=(intent,)).version_hash() != h
    moved = DotsModel(pts=m.pts + 1e-9)
    assert moved.version_hash() != h
    # dtype and shape are part of the chunk
    assert DotsModel(pts=m.pts.astype(np.float32)).version_hash() != h


def test_save_load_round_trip(tmp_path: Path, dots_kind: type[DotsModel]) -> None:
    intent = Intent(id="mass_1", kind="max_mass", targets=("all",), params={"max_g": 5.0}, why="light")
    prov = Provenance(
        op="x.test.op@1.0.0",
        params_hash="ab",
        inputs=("h1",),
        kernels={"manifold3d": "4.0.0"},
        tess={"tol_mm": 0.01},
        lineage=("x.test.op",),
    )
    m = _dots(
        names=NameTable({1: "pts.top"}, materials={1: 0}),
        tags={"mount": "pts.top"},
        intents=(intent,),
        provenance=prov,
        meta={"units_source": "assumed", "nested": {"k": [1, 2]}},
    )
    stem = tmp_path / "objects" / "ab" / "model"
    written = m.save(stem)
    assert [p.name for p in written] == ["model.npz", "model.meta.json"]
    rec = Model.read_meta(stem)
    assert rec["kind"] == "testdots"
    assert rec["count"] == 2
    back = load_model(stem)
    assert isinstance(back, DotsModel)
    assert back.version_hash() == m.version_hash()
    assert back.provenance == prov
    assert back.intents == (intent,)
    assert back.names == m.names
    assert dict(back.meta) == {"units_source": "assumed", "nested": {"k": [1, 2]}}
    with pytest.raises(CadError) as info:
        Model.read_meta(tmp_path / "missing")
    assert info.value.code == "E_MODEL_LOAD"


def test_atomic_write_retries_permission_errors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {"n": 0}
    real_replace = os.replace

    def flaky(src: str, dst: str) -> None:
        calls["n"] += 1
        if calls["n"] < 3:
            raise PermissionError("in use")
        real_replace(src, dst)

    monkeypatch.setattr(km.os, "replace", flaky)
    monkeypatch.setattr(km.time, "sleep", lambda s: None)
    target = tmp_path / "a.bin"
    atomic_write_bytes(target, b"abc")
    assert target.read_bytes() == b"abc"
    assert calls["n"] == 3
    assert [p.name for p in tmp_path.iterdir()] == ["a.bin"]


def test_intent_kind_registry_and_check_intent(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delitem(km.INTENT_KINDS, "x_test_gap", raising=False)
    register_intent_kind("x_test_gap", targets="2", params={"min_gap_mm": "mm"}, doc="test gap", near_policy="fail")
    info = km.intent_kind("x_test_gap")
    assert info.near_policy == "fail"
    assert lookup_extension("intent_kind", "x_test_gap") is info
    assert info.module == __name__
    ok = Intent(id="gap_1", kind="x_test_gap", targets=("a.f", "b.f"), params={"min_gap_mm": 0.3})
    assert check_intent(ok) == []
    bad = Intent(id="Gap", kind="x_test_gap", targets=("a.f",), params={"gap": 1})
    problems = check_intent(bad)
    assert len(problems) == 3
    assert any("takes 2 targets" in p for p in problems)
    with pytest.raises(ValueError):
        register_intent_kind("x_test_bad", targets="3", params={}, doc="x")  # type: ignore[arg-type]
    with pytest.raises(CadError) as err:
        km.intent_kind("x_test_gpa")
    assert err.value.code == "E_PARAM_RANGE"
    assert "x_test_gap" in err.value.did_you_mean
    km.INTENT_KINDS.pop("x_test_gap", None)
    forget_extension("intent_kind", "x_test_gap")


def test_intent_round_trip_and_normalisation() -> None:
    i = Intent(id="clearance_1", kind="clearance", targets=["a.f", "b.f"], params={"min_gap_mm": 0.35})
    assert i.targets == ("a.f", "b.f")
    assert isinstance(i.params, MappingProxyType)
    assert Intent.from_dict(i.to_dict()) == i
    with pytest.raises(TypeError):
        Intent(id="x", kind="clearance", targets="a.f", params={})  # type: ignore[arg-type]


def test_intent_params_take_their_json_form(tmp_path: Path) -> None:
    """Vector params given as tuples (or numpy arrays) are kept as lists, the form they have after a save and load,
    so the stored intent equals the in-memory one; intents are hashable."""
    env = Intent(id="envelope_1", kind="envelope", targets=("all",), params={"max_size_mm": (20, 20, 20)})
    assert env.params["max_size_mm"] == [20, 20, 20]
    arr = Intent(id="envelope_1", kind="envelope", targets=("all",), params={"max_size_mm": np.array([20, 20, 20])})
    assert arr == env
    m = _dots(intents=(env,))
    m.save(tmp_path / "m")
    back = DotsModel.load(tmp_path / "m")
    assert back.intents == (env,) and back.version_hash() == m.version_hash()
    assert hash(back.intents[0]) == hash(env) and len({env, back.intents[0]}) == 1


def test_selection_one() -> None:
    m = _dots()
    one = Selection(m, "face", (1,), ("pts.f1",))
    assert one.one() is one
    with pytest.raises(CadError) as none:
        Selection(m, "face", (), ()).one()
    assert none.value.code == "E_REF_NOT_FOUND"
    seven = DotsModel(pts=np.arange(21.0).reshape(7, 3))
    many = Selection(seven, "face", tuple(range(7)), ())
    with pytest.raises(CadError) as amb:
        many.one()
    assert amb.value.code == "E_REF_AMBIGUOUS"
    rows = amb.value.candidates
    assert len(rows) == 5
    # an unnamed entity's ref is its raw index with the version hash, so it can be pasted back (4.9 Output)
    raw = f"face:1@{seven.version_hash()[:8]}"
    assert rows[1] == {"ref": raw, "type": "plane", "area_mm2": 2.0, "centroid_mm": [3.0, 4.0, 5.0]}
    point = Selection(m, "point", (), (), geometry={"at_mm": (0.0, 0.0, 0.0)})
    assert point.one() is point


def test_selections_compare_and_hash_by_content() -> None:
    """Selections are hashable and equal when they hold the same entities of the same model object, also with an
    assembly frame and geometry (numpy arrays and mappings inside)."""
    m = _dots()
    a = Selection(m, "face", (1,), ("pts.f1",), qual="lid", frame=np.eye(4))
    b = Selection(m, "face", (1,), ("pts.f1",), qual="lid", frame=np.eye(4))
    assert a == b and hash(a) == hash(b) and len({a, b}) == 1
    assert a != Selection(_dots(), "face", (1,), ("pts.f1",), qual="lid", frame=np.eye(4))  # another model object
    assert a != Selection(m, "face", (0,), ("pts.f0",), qual="lid", frame=np.eye(4))
    geometry = {"point_mm": (0.0, 0.0, 0.0), "dir": (0.0, 0.0, 1.0)}
    axis = Selection(m, "axis", (), (), geometry=MappingProxyType(dict(geometry)))
    assert axis == Selection(m, "axis", (), (), geometry=geometry) and len({axis, axis}) == 1


def test_face_props_fingerprint() -> None:
    plane = FaceProps(0, "a.top", "plane", 4.0, (0, 0, 1), (0, 0, 1), None, None, None, None, None, None)
    fp = plane.fingerprint()
    assert (fp.dir, fp.dir_kind, fp.radius_mm) == ((0, 0, 1), "normal", None)
    cyl = FaceProps(1, "h.wall", "cyl", 9.0, (1, 0, 0), None, (0, 0, 1), (1, 0, 0), 2.0, None, False, None)
    fp2 = cyl.fingerprint()
    assert (fp2.dir, fp2.dir_kind, fp2.radius_mm) == ((0, 0, 1), "axis", 2.0)


def test_unknown_names_keep_the_error_envelope_small() -> None:
    """4.8: an error envelope stays <= 120 tokens (core.render.estimate_tokens) not counting candidates. Registries
    that plugins extend (intent kinds, fixtures) do not list every entry in `allowed`: a near miss gives did_you_mean
    alone, and a long list is left to the docs."""
    import json

    import cad_for_ai.kernel  # noqa: F401  (registers the built-in intent kinds)
    from cad_for_ai.core.render import estimate_tokens
    from cad_for_ai.kernel.fixtures import get_fixture
    from cad_for_ai.kernel.model import brief_allowed, intent_kind

    def tokens(err: CadError, op: str) -> int:
        error = err.to_dict()
        error.pop("candidates", None)
        env = {"ok": False, "op": op, "id": "r:0c1f9e22", "error": error, "meta": {"v": 1}}
        return estimate_tokens(json.dumps(env, separators=(",", ":"), ensure_ascii=True))

    cases = [
        (lambda: intent_kind("clearence"), "model.intent@1.0.0", "clearance"),
        (lambda: get_fixture("cubez"), "measure.volume@1.0.0", "cube"),
        (lambda: intent_kind("zzzz"), "model.intent@1.0.0", None),
    ]
    for call, op, near in cases:
        with pytest.raises(CadError) as err:
            call()
        assert tokens(err.value, op) <= 120
        if near is not None:
            assert near in err.value.did_you_mean and err.value.allowed is None
    assert brief_allowed(["a", "b"]) == ["a", "b"] and brief_allowed(["a", "b"], ["a"]) is None
    assert brief_allowed([f"kind_{i}" for i in range(40)]) is None
