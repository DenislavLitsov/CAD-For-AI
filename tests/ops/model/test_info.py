"""model.info acceptance (ARCHITECTURE.md 8.9): kind, name, version, hash, provenance, tags, intents and names."""

from __future__ import annotations

import cad_for_ai
from cad_for_ai.ops.model import info as _info  # noqa: F401 - registers model.info
from cad_for_ai.testing import call, envelope


def test_fixture_info() -> None:
    """fixture:cube: a mesh named cube (no stored version), native units, its six face names; the hash is the
    first 8 hex digits of the version hash."""
    from cad_for_ai.kernel.fixtures import get_fixture

    res = call("model.info", model="fixture:cube")
    d = res.data
    assert d["kind"] == "mesh" and d["name"] == "cube" and "version" not in d
    assert d["hash"] == get_fixture("cube")[0].version_hash()[:8] and d["units_source"] == "native"
    assert d["names"] == ["cube.bottom", "cube.side[+x]", "cube.side[+y]", "cube.side[-x]", "cube.side[-y]", "cube.top"]


def test_workspace_versions_tags_intents() -> None:
    """A model saved twice is name@v2; its tags (selector strings) and intents (id, kind, targets) are listed."""
    from cad_for_ai.kernel.fixtures import get_fixture
    from cad_for_ai.kernel.model import Intent

    cube, _ = get_fixture("cube")
    cad_for_ai.save(cube, "block")
    tagged = cube.evolve(
        tags={"lid": "cube.top"},
        intents=(Intent("wall_min", "min_wall", ("cube.side[+x]",), {"min_mm": 1.2}),),
    )
    assert cad_for_ai.save(tagged, "block") == "block@v2"
    d = call("model.info", model="block").data
    assert (d["name"], d["version"]) == ("block", 2)
    assert d["tags"] == {"lid": "cube.top"}
    assert d["intents"] == {"cols": ["id", "kind", "targets"], "rows": [["wall_min", "min_wall", "cube.side[+x]"]]}
    first = call("model.info", model="block@v1").data
    assert first["version"] == 1 and "tags" not in first
    env = envelope("model.info", model="block")
    assert env["summary"].startswith("block@v2: mesh, hash ")


def test_names_with_equal_content() -> None:
    """Two names hold the same box, and alpha is changed and then saved with its first content again: each question
    is answered for the name and version it asked about, with the op that made that version (an op without an input
    model leaves no record in the model itself)."""

    def box(name: str, z_mm: float) -> None:
        call("mesh.primitive", shape="box", size_mm=[10, 10, z_mm], feature="b", save_as=name)

    box("alpha", 4)
    box("beta", 4)
    for _ in range(2):
        for name in ("alpha", "beta", "beta@v1"):
            d = call("model.info", model=name).data
            assert (d["name"], d["version"]) == (name[:-3] if "@" in name else name, 1)
    box("alpha", 5)
    box("alpha", 4)
    env = envelope("model.info", model="alpha")
    assert (env["data"]["name"], env["data"]["version"]) == ("alpha", 3)
    assert env["summary"].startswith("alpha@v3: mesh, hash ") and "made by mesh.primitive" in env["summary"]
    assert call("model.info", model="alpha@v1").data["version"] == 1
    moved = call("model.transform", model="beta", translate_mm=[0, 0, 0], save_as="gamma").models["out"]
    assert moved.version_hash()[:8] == env["data"]["hash"]
    makers = [call("model.info", model=name).data["provenance_op"] for name in ("beta", "gamma")]
    assert makers == ["mesh.primitive", "model.transform"]


def test_assembly_parts() -> None:
    """An assembly lists its parts with their source and material."""
    from cad_for_ai.kernel.asm import AsmModel, PartRef
    from cad_for_ai.kernel.fixtures import get_fixture

    cube, _ = get_fixture("cube")
    asm = AsmModel(parts={"lid": PartRef(cube.version_hash(), "lid@v1", "material:pla")}).with_parts({"lid": cube})
    d = call("model.info", model=asm).data
    assert d["kind"] == "asm" and d["parts"]["rows"] == [["lid", "lid@v1", "material:pla"]]
