"""Profiles (section 4.13): every built-in profile kind is registered with its key schema (and its JSON Schema
profile-<kind>-1); load_profile searches the workspace, the user config dir, plugin data and package data in that
order, deep-merges "inherits" chains, and reports cycles, missing parents, missing keys and wrong types all at once
(E_PROFILE_INVALID); plugins register kinds with dotted keys; testing.profile overlays are validated against the
kind's required keys and come first."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from cad_for_ai.core import paths
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.extensions import forget_extension
from cad_for_ai.core.profiles import (
    BUILTIN_KINDS,
    FIT_KEYS,
    Profile,
    ProfileKind,
    kinds,
    list_profiles,
    load_profile,
    profile_digest,
    profile_kind,
    profile_schema,
    register_profile_kind,
)
from cad_for_ai.core.registry import active
from cad_for_ai.core.resources import recording
from cad_for_ai.core.schemas import get_schema, problems
from cad_for_ai.core.workspace import Workspace
from cad_for_ai.testing import profile

KINDS = ("printer", "material", "sheet", "machine", "tool", "molding", "cut2d", "slicer")


def _write(path: Path, data: object) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_every_builtin_kind_is_registered_with_its_schema() -> None:
    assert set(KINDS) == set(BUILTIN_KINDS) <= set(kinds())
    for kind in KINDS:
        info = active().extension("profile_kind", kind)
        assert isinstance(info, ProfileKind) and info.kind == kind and info.module == "cad_for_ai.core.profiles"
        schema = get_schema(f"profile-{kind}-1")
        assert schema == profile_schema(kind)
        assert schema["properties"]["kind"] == {"type": "string", "enum": [kind]}
        assert schema.get("required", []) == sorted(info.required)
    printer = profile_kind("printer")
    assert set(FIT_KEYS) <= set(printer.keys)
    assert [k.split(".")[1] for k in FIT_KEYS] == [
        "sliding_mm",
        "running_mm",
        "press_mm",
        "snap_mm",
        "pip_radial_mm",
        "pip_face_mm",
        "pip_bridge_mm",
    ]  # the joints of fit.print_clearance with _mm appended
    assert profile_kind("material").required == {"density_g_cm3": "g_cm3"}
    assert get_schema("profile-printer-1")["properties"]["fit"]["properties"]["pip_radial_mm"] == {
        "type": "number",
        "x-unit": "mm",
    }
    assert get_schema("profile-printer-1")["properties"]["bed_mm"]["minItems"] == 3
    with pytest.raises(CadError) as info:
        profile_kind("printr")
    assert info.value.code == "E_PROFILE_NOT_FOUND" and info.value.did_you_mean == ("printer",)


def test_the_4_13_example_is_a_valid_printer_material_and_cut2d_profile() -> None:
    printer = {
        "kind": "printer",
        "id": "fdm_generic_0.4",
        "process": "fdm",
        "inherits": None,
        "source": "generic 0.4 mm bed-slinger values",
        "bed_mm": [220, 220, 250],
        "nozzle_mm": 0.4,
        "filament_mm": 1.75,
        "layer_mm": 0.2,
        "first_layer_mm": 0.2,
        "line_width_mm": {"outer": 0.42, "inner": 0.45, "solid": 0.45},
        "walls": 2,
        "top_layers": 4,
        "bottom_layers": 4,
        "infill": {"density_ratio": 0.15, "pattern": "grid"},
        "overhang_deg": 45,
        "bridge_max_mm": 10,
        "min_wall_mm": 0.8,
        "elephant_foot_mm": 0.15,
        "fit": {
            "sliding_mm": 0.25,
            "running_mm": 0.3,
            "press_mm": -0.05,
            "snap_mm": 0.1,
            "pip_radial_mm": 0.35,
            "pip_face_mm": 0.45,
            "pip_bridge_mm": 0.6,
        },
    }
    material = {
        "kind": "material",
        "id": "pla",
        "inherits": None,
        "source": "typical datasheet ranges, not a specific product",
        "density_g_cm3": 1.24,
        "e_mpa": 3500,
        "poisson_ratio": 0.36,
        "yield_mpa": 55,
        "uts_mpa": 60,
        "alpha_per_c": 6.8e-5,
        "fdm": {"e_z_ratio": 0.75, "e_across_ratio": 0.9, "bond_strength_ratio": 0.5},
        "uncertainty_ratio": 0.3,
    }
    cut2d = {
        "kind": "cut2d",
        "id": "co2_60w_acrylic_3mm",
        "process": "laser",
        "inherits": "co2_60w_generic",
        "source": "generic 60 W CO2 values",
        "material": "material:acrylic",
        "thickness_mm": 3,
        "kerf_mm": 0.15,
        "min_feature_mm": 0.5,
        "min_web_mm": 1.5,
        "pierce_s": 0.3,
        "speed_mm_s": 15,
    }
    for kind, data in (("printer", printer), ("material", material), ("cut2d", cut2d)):
        assert problems(data, get_schema(f"profile-{kind}-1")) == [], kind


def test_search_order_and_inheritance(ws: Workspace) -> None:
    package = load_profile("printer:fdm_generic_0.4")
    assert package.source == "package" and package.path == "cad_for_ai/data/profiles/printer/fdm_generic_0.4.json"
    child = load_profile("printer:fdm_generic_0.6")
    assert child["nozzle_mm"] == 0.6 and child["walls"] == 2  # walls inherited
    assert child["line_width_mm"]["outer"] == 0.62 and child["infill"]["pattern"] == "grid"  # nested objects merge
    assert child["fit.pip_radial_mm"] == 0.55 and child.get("fit.nothing", 1) == 1 and "fit.snap_mm" in child
    assert child.data["inherits"] == "fdm_generic_0.4" and child.data["id"] == "fdm_generic_0.6"
    user = _write(paths.config_dir() / "profiles" / "printer" / "fdm_generic_0.4.json", {"inherits": None})
    with pytest.raises(CadError) as info:
        load_profile("printer:fdm_generic_0.4")  # the user copy wins and lacks the fdm keys
    assert info.value.code == "E_PROFILE_INVALID"
    user.unlink()
    local = _write(
        ws.root / "cadforai_profiles" / "printer" / "fdm_generic_0.4.json",
        {"inherits": None, **{k: v for k, v in package.data.items() if k not in ("inherits", "id")}, "walls": 3},
    )
    found = load_profile("printer:fdm_generic_0.4")
    assert found.source == "workspace" and found["walls"] == 3
    assert found.path == "cadforai_profiles/printer/fdm_generic_0.4.json"
    assert load_profile("printer:fdm_generic_0.6")["walls"] == 3  # the parent is looked up by the same order
    assert ("printer:fdm_generic_0.4", "workspace") in list_profiles("printer")
    local.unlink()
    assert load_profile("printer:fdm_generic_0.4")["walls"] == 2  # the memo notices the file is gone


def test_every_problem_is_reported(ws: Workspace) -> None:
    folder = ws.root / "cadforai_profiles" / "printer"
    _write(
        folder / "broken.json",
        {"process": "fdm", "nozzle_mm": "wide", "walls": -1, "bed_mm": [200, 200], "fit": {"sliding_mm": "x"}},
    )
    with pytest.raises(CadError) as info:
        load_profile("printer:broken")
    msg = info.value.msg
    assert info.value.code == "E_PROFILE_INVALID" and msg.startswith("printer:broken: ")
    for part in (
        "nozzle_mm: expected number",
        "walls: -1 is below the minimum 0",
        "bed_mm: needs at least 3 items",
        "fit.sliding_mm: expected number",
        "layer_mm: missing (required for process fdm)",
    ):
        assert part in msg, part
    _write(folder / "a.json", {"inherits": "b"})
    _write(folder / "b.json", {"inherits": "printer:a"})
    with pytest.raises(CadError) as info:
        load_profile("printer:a")
    assert info.value.code == "E_PROFILE_INVALID" and "cycle" in info.value.msg
    _write(folder / "orphan.json", {"inherits": "nowhere"})
    with pytest.raises(CadError) as info:
        load_profile("printer:orphan")
    assert "printer:nowhere, which does not exist" in info.value.msg
    _write(folder / "mixed.json", {"inherits": "material:pla"})
    with pytest.raises(CadError) as info:
        load_profile("printer:mixed")
    assert "another kind" in info.value.msg
    _write(folder / "renamed.json", {"id": "other", "kind": "material", "process": "sls"})
    with pytest.raises(CadError) as info:
        load_profile("printer:renamed")
    for part in ("kind is 'material'", "id is 'other'", "min_escape_hole_mm: missing (required for process sls)"):
        assert part in info.value.msg
    _write(ws.root / "cadforai_profiles" / "material" / "nodensity.json", {"e_mpa": 1000})
    with pytest.raises(CadError) as info:
        load_profile("material:nodensity")
    assert "density_g_cm3: missing" in info.value.msg
    with pytest.raises(CadError) as info:
        load_profile("printer:fdm_generic_04")
    assert info.value.code == "E_PROFILE_NOT_FOUND" and info.value.did_you_mean[0] == "printer:fdm_generic_0.4"
    with pytest.raises(CadError) as info:
        load_profile("fdm_generic_0.4")
    assert info.value.code == "E_PROFILE_NOT_FOUND"


def test_missing_keys_name_the_profile() -> None:
    sla = load_profile("printer:sla_generic_msla")
    with pytest.raises(CadError) as info:
        sla["nozzle_mm"]
    err = info.value
    assert err.code == "E_PROFILE_INVALID" and "printer:sla_generic_msla" in err.msg and "nozzle_mm" in err.msg
    assert "layer_mm" in err.allowed


def test_digests_follow_edits_and_are_recorded(ws: Workspace) -> None:
    path = _write(ws.root / "cadforai_profiles" / "material" / "shop_pla.json", {"inherits": "material:pla"})
    deps: dict[str, str] = {}
    with recording(deps):
        first = load_profile("material:shop_pla")
    assert deps == {"profile:material:shop_pla": first.digest}
    assert first["density_g_cm3"] == 1.24 and profile_digest("material:shop_pla") == first.digest
    _write(path, {"inherits": "material:pla", "density_g_cm3": 1.3})
    assert profile_digest("material:shop_pla") != first.digest


def test_plugin_kinds_with_dotted_keys() -> None:
    try:
        register_profile_kind(
            "fakegrinder",
            required={"wheel.d_mm": "mm", "rpm_max_rpm": "rpm"},
            optional={"grit": "count", "bond": "enum:resin|metal", "coolant": "bool", "pairs": "mm[]"},
            doc="a fake grinder kind",
        )
        info = profile_kind("fakegrinder")
        assert info.required == {"wheel": "dict", "rpm_max_rpm": "rpm"}
        assert info.required_keys == ("wheel.d_mm", "rpm_max_rpm")
        assert info.module == __name__
        schema = get_schema("profile-fakegrinder-1")
        assert schema["properties"]["wheel"]["properties"]["d_mm"] == {"type": "number", "x-unit": "mm"}
        assert schema["properties"]["bond"]["enum"] == ["resin", "metal"]
        with pytest.raises(ValueError):
            register_profile_kind("fakegrinder2", required={"speed_furlongs": "furlong"}, doc="bad unit")
        with pytest.raises(ValueError):
            register_profile_kind("std", required={}, doc="a data area name")
        with pytest.raises(CadError) as err, profile("fakegrinder", "small", {"rpm_max_rpm": 3000}):
            pass
        assert err.value.code == "E_PROFILE_INVALID" and "wheel" in err.value.msg
        with profile("fakegrinder", "small", {"wheel": {"d_mm": 125}, "rpm_max_rpm": 3000}) as ref:
            assert load_profile(ref)["wheel"]["d_mm"] == 125  # overlays read flat keys (testing.profile)
    finally:
        forget_extension("profile_kind", "fakegrinder")
        forget_extension("schema", "profile-fakegrinder-1")


def test_kind_units_are_checked_without_the_registry(monkeypatch: pytest.MonkeyPatch) -> None:
    """register_profile_kind runs when its module is imported, so its unit check reads only the units this process
    registered (units.registered_unit) and never asks the registry, whose lookup could build the manifest while a
    module is half imported; an unknown unit is a ValueError saying to import the unit's module first."""
    from cad_for_ai.core import registry

    def consulted(*args: object, **kwargs: object) -> None:
        raise AssertionError("the registry was consulted while a profile kind registered")

    monkeypatch.setattr(registry, "active", consulted)
    with pytest.raises(ValueError) as info:
        register_profile_kind("fakegrinder3", required={"speed_furlongs": "furlong"}, doc="an unknown unit")
    assert "import the module that registers a plugin unit" in str(info.value)


def test_testing_profile_checks_the_required_keys_of_builtin_kinds() -> None:
    with pytest.raises(CadError) as info, profile("material", "ghost", {"e_mpa": 100}):
        pass
    assert info.value.code == "E_PROFILE_INVALID" and "density_g_cm3" in info.value.msg
    with profile("material", "dense", {"inherits": "pla", "density_g_cm3": 2.0}) as ref:
        found = load_profile(ref)
        assert found["density_g_cm3"] == 2.0 and found["e_mpa"] == 3500  # inherits the shipped profile
        assert isinstance(found, Profile) and ("material:dense", "test") in list_profiles("material")


def test_pushed_overlays_are_validated_and_read_like_profile_files() -> None:
    """core.ctx.push_profile (what testing.profile and plugin test kits call) checks the data against the kind's
    schema: unit and type of every declared key and the required keys, every problem in one E_PROFILE_INVALID,
    nothing pushed; the keys a printer file needs for its process are not required of a partial test profile. The
    overlay is a plain Profile, so dotted keys read nested values exactly as for a file."""
    from cad_for_ai.core.ctx import overlay_profile, pop_overlay, push_profile

    with pytest.raises(CadError) as info:
        push_profile("printer:bad", {"nozzle_mm": "wide", "walls": -3, "process": "laser"})
    assert info.value.code == "E_PROFILE_INVALID"
    assert all(key in info.value.msg for key in ("nozzle_mm", "walls", "process"))
    assert overlay_profile("printer:bad") is None
    with pytest.raises(CadError) as info:
        push_profile("material:thin", {"e_mpa": 3500})
    assert info.value.code == "E_PROFILE_INVALID" and "density_g_cm3" in info.value.msg
    push_profile("printer:partial", {"min_wall_mm": 0.6, "fit": {"pip_radial_mm": 0.3}})
    try:
        found = load_profile("printer:partial")
        assert type(found) is Profile and found.ref == "printer:partial"
        assert found["fit.pip_radial_mm"] == 0.3 and found["min_wall_mm"] == 0.6 and "fit.pip_face_mm" not in found
    finally:
        pop_overlay("profile", "printer:partial")
    push_profile("fakeunknownkind:x", {"anything": "goes"})  # a kind nobody registered: accepted unvalidated
    pop_overlay("profile", "fakeunknownkind:x")


def _python(code: str, tmp_path: Path) -> dict:
    import os
    import subprocess
    import sys
    import textwrap

    env = {**os.environ, "CADFORAI_WORKSPACE": (tmp_path / "ws").as_posix()}
    out = subprocess.run(
        [sys.executable, "-c", textwrap.dedent(code)],
        capture_output=True,
        text=True,
        timeout=120,
        check=True,
        env=env,
        cwd=tmp_path,
    )
    return json.loads(out.stdout.strip().splitlines()[-1])


def test_a_fresh_process_finds_profile_kinds_through_the_warm_manifest(tmp_path: Path) -> None:
    """Acceptance 8.1 (integration item, material profile part): with a warm manifest whose extension index records
    the built-in kinds, a fresh process resolves the material kind by importing core.profiles lazily, then loads
    material:pla."""
    cache = (tmp_path / "cache").as_posix()
    cold = _python(
        f"""
        import json
        from cad_for_ai.core.registry import Registry
        reg = Registry(packages=("cad_for_ai.core.profiles",), plugins=False, cache_dir={cache!r})
        reg.manifest()
        print(json.dumps({{"kinds": reg.extension_keys("profile_kind"), "schemas": reg.extension_keys("schema")}}))
        """,
        tmp_path,
    )
    assert set(KINDS) <= set(cold["kinds"]) and "profile-material-1" in cold["schemas"]
    warm = _python(
        f"""
        import json, sys
        from cad_for_ai.core.registry import Registry
        reg = Registry(packages=("cad_for_ai.core.profiles",), plugins=False, cache_dir={cache!r})
        before = "cad_for_ai.core.profiles" in sys.modules
        kind = reg.extension("profile_kind", "material")
        from cad_for_ai.core.profiles import load_profile
        pla = load_profile("material:pla")
        print(json.dumps({{"before": before, "kind": [type(kind).__name__, kind.kind], "density": pla["density_g_cm3"],
                          "heavy": [m for m in ("scipy", "shapely", "OCP", "build123d") if m in sys.modules]}}))
        """,
        tmp_path,
    )
    assert warm == {"before": False, "kind": ["ProfileKind", "material"], "density": 1.24, "heavy": []}
