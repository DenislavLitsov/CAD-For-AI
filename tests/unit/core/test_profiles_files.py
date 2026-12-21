"""The generic printer, material and sheet profiles WP-core ships (section 3, section 4.13): exactly the files of the
layout, each valid for its kind, each with a "source" naming a public source class (datasheet, handbook, standard or
public design-guide class) and nothing about a specific person, printer or shop; physically consistent values.

Closed forms checked:
- fdm_generic_0.4 carries the values of the 4.13 example.
- steel_generic has E = 210 GPa and rho = 7.85 g/cm3 (the fe.modal acceptance derivation of 7.4).
- sheet K-factors follow DIN 6935, K = (0.65 + 0.5 lg(r/s)) / 2 = 0.325 at r = s; the design-guide minimums are
  flange 4t, hole to bend 2.5t + r, hole to edge 2t, hole diameter t, relief t wide and r + t deep.
- isotropic metals: G = E / (2 (1 + nu)) within 5 % (handbook moduli are rounded independently).
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

import pytest

from cad_for_ai.core.profiles import FIT_KEYS, load_profile
from cad_for_ai.core.resources import package_data_dir

PRINTERS = (
    "fdm_generic_0.4",
    "fdm_generic_0.6",
    "sla_generic_msla",
    "sls_generic_pa12",
    "mjf_generic_pa12",
    "dmls_generic",
)
MATERIALS = [
    "pla",
    "petg",
    "abs",
    "asa",
    "tpu95a",
    "pa12_sls",
    "pa6",
    "pc",
    "pom",
    "resin_standard",
    "abs_molding",
    "pp_molding",
    "al6061",
    "al5052",
    "steel_s235",
    "steel_generic",
    "stainless_304",
    "brass",
    "copper",
    "ti6al4v",
    "acrylic",
    "plywood",
    "mdf",
    "cardboard",
]
SHEETS = ("steel_1mm", "steel_2mm", "al_1_5mm", "al5052_1mm", "al5052_2mm")
METALS = ("al6061", "al5052", "steel_s235", "steel_generic", "stainless_304", "brass", "copper", "ti6al4v")
SOURCE_CLASS = re.compile(r"\bclass\b|\b(EN|ASTM|DIN|ISO) ?[A-Z]?[0-9]")
PERSONAL = re.compile(r"[A-Za-z]:[/\\]|@|https?://|\bmy\b|\bour\b", re.IGNORECASE)

FILES = [("printer", p) for p in PRINTERS] + [("material", m) for m in MATERIALS] + [("sheet", s) for s in SHEETS]


def test_exactly_the_files_of_the_layout() -> None:
    root = package_data_dir() / "profiles"
    for kind, ids in (("printer", PRINTERS), ("material", MATERIALS), ("sheet", SHEETS)):
        assert sorted(p.stem for p in (root / kind).glob("*.json")) == sorted(ids), kind


@pytest.mark.parametrize(("kind", "pid"), FILES, ids=[f"{k}:{p}" for k, p in FILES])
def test_each_profile_loads_and_names_its_source(kind: str, pid: str) -> None:
    path = package_data_dir() / "profiles" / kind / f"{pid}.json"
    raw = path.read_bytes()
    assert raw.isascii()
    own = json.loads(raw)
    assert own["kind"] == kind and own["id"] == pid and "inherits" in own
    assert SOURCE_CLASS.search(own["source"]), own["source"]
    assert "not a specific" in own["source"]
    assert not PERSONAL.search(raw.decode("ascii")), pid
    found = load_profile(f"{kind}:{pid}")
    assert found.source == "package" and len(found.digest) == 64


def test_the_fdm_profile_carries_the_4_13_example() -> None:
    p = load_profile("printer:fdm_generic_0.4").data
    assert (p["process"], list(p["bed_mm"]), p["nozzle_mm"], p["filament_mm"]) == ("fdm", [220, 220, 250], 0.4, 1.75)
    assert (p["layer_mm"], p["first_layer_mm"], p["walls"], p["top_layers"], p["bottom_layers"]) == (0.2, 0.2, 2, 4, 4)
    assert dict(p["line_width_mm"]) == {"outer": 0.42, "inner": 0.45, "solid": 0.45}
    assert dict(p["infill"]) == {"density_ratio": 0.15, "pattern": "grid"}
    assert (p["overhang_deg"], p["bridge_max_mm"], p["min_wall_mm"], p["elephant_foot_mm"]) == (45, 10, 0.8, 0.15)
    assert dict(p["fit"]) == {
        "sliding_mm": 0.25,
        "running_mm": 0.3,
        "press_mm": -0.05,
        "snap_mm": 0.1,
        "pip_radial_mm": 0.35,
        "pip_face_mm": 0.45,
        "pip_bridge_mm": 0.6,
    }


def test_printers_are_consistent() -> None:
    for pid in PRINTERS:
        p = load_profile(f"printer:{pid}")
        assert len(p["fit"]) == len(FIT_KEYS) == 7
        assert p["fit"]["press_mm"] < 0 < p["fit"]["sliding_mm"] <= p["fit"]["running_mm"]
        assert p["fit"]["pip_radial_mm"] <= p["fit"]["pip_bridge_mm"]
        assert all(v > 0 for v in p["bed_mm"]) and p["layer_mm"] > 0 and p["min_wall_mm"] > 0
    big = load_profile("printer:fdm_generic_0.6")
    small = load_profile("printer:fdm_generic_0.4")
    assert big["nozzle_mm"] == 0.6 and big["line_width_mm"]["outer"] > small["line_width_mm"]["outer"]
    assert big["fit"]["pip_radial_mm"] > small["fit"]["pip_radial_mm"]  # wider beads need wider gaps
    for p in (big, small):
        assert p["nozzle_mm"] <= p["line_width_mm"]["outer"] <= 1.2 * p["nozzle_mm"]
        assert p["layer_mm"] <= 0.8 * p["nozzle_mm"]  # layer height at most 80 % of the nozzle
    assert load_profile("printer:sls_generic_pa12")["min_clearance_mm"] == 0.5


def test_materials_are_physically_consistent() -> None:
    for mid in MATERIALS:
        m = load_profile(f"material:{mid}")
        assert 0.1 < m["density_g_cm3"] < 10.0, mid
        assert 0.0 < m["poisson_ratio"] < 0.5, mid
        assert m["e_mpa"] > 0 and m["uts_mpa"] > 0 and m["alpha_per_c"] > 0, mid
        if "yield_mpa" in m:
            assert m["yield_mpa"] <= m["uts_mpa"], mid
        assert 0.0 < m["uncertainty_ratio"] <= 0.5, mid
        if mid in METALS:
            assert m["e_mpa"] >= 60_000 and m["uncertainty_ratio"] <= 0.15, mid
            g = m["e_mpa"] / (2 * (1 + m["poisson_ratio"]))
            assert m["g_mpa"] == pytest.approx(g, rel=0.05), mid
        elif mid not in ("plywood",):
            assert m["e_mpa"] < 5_000, mid
        if "fdm" in m:
            f = m["fdm"]
            assert 0 < f["bond_strength_ratio"] <= f["e_z_ratio"] <= 1 and 0 < f["e_across_ratio"] <= 1, mid
            assert 150 <= f["nozzle_degc"] <= 300 and 20 <= f["bed_degc"] <= 120, mid
    steel = load_profile("material:steel_generic")
    assert (steel["e_mpa"], steel["density_g_cm3"]) == (210_000, 7.85)
    s235 = load_profile("material:steel_s235")
    assert (s235["yield_mpa"], s235["uts_mpa"]) == (235, 360)  # EN 10025-2 minimums
    assert load_profile("material:pla")["e_mpa"] == 3500  # the 4.13 example


def test_sheets_follow_din_6935_and_the_design_guide() -> None:
    for sid in SHEETS:
        s = load_profile(f"sheet:{sid}")
        t, r = s["thickness_mm"], s["bend_radius_mm"]
        assert s["k_factor"] == pytest.approx((0.65 + 0.5 * math.log10(r / t)) / 2, abs=1e-12)
        assert s["min_flange_mm"] == pytest.approx(4 * t)
        assert s["min_hole_to_bend_mm"] == pytest.approx(2.5 * t + r)
        assert s["min_hole_to_edge_mm"] == pytest.approx(2 * t)
        assert s["min_hole_d_mm"] == pytest.approx(t)
        assert (s["relief_width_mm"], s["relief_depth_mm"]) == (pytest.approx(t), pytest.approx(r + t))
        assert load_profile(s["material"]).kind == "material"
    assert [load_profile(f"sheet:{s}")["thickness_mm"] for s in SHEETS] == [1.0, 2.0, 1.5, 1.0, 2.0]


def test_nothing_personal_in_the_data_folder() -> None:
    for path in Path(package_data_dir(), "profiles").rglob("*.json"):
        text = path.read_text(encoding="utf-8")
        assert not PERSONAL.search(text), path.name
