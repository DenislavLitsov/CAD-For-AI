"""Compatibility with the 28 original extension contracts, including their executable cases."""

from __future__ import annotations

import importlib
import json
import math
from pathlib import Path

import numpy as np
import pytest

from cad_for_ai.core.op import acceptance
from cad_for_ai.core.registry import active
from cad_for_ai.plugins import contract
from cad_for_ai.testing import approx, fixture_model, polygon

ROOT = Path(__file__).resolve().parents[3]
MODULES = ("cam", "nest", "arch", "asset", "scan", "frame", "route", "mold", "flatten", "opt", "cost", "ecad")
WORK_PACKAGES = ROOT / "docs" / "design" / "work_packages.json"
if not WORK_PACKAGES.is_file():
    pytest.skip("needs docs/design/work_packages.json, which is kept locally", allow_module_level=True)


def _mine() -> list[dict]:
    data = json.loads((ROOT / "docs" / "design" / "work_packages.json").read_text(encoding="utf-8"))
    pkg = next(p for p in data["packages"] if p["id"] == "WP-plugins")
    return list(pkg["reserved"])


RESERVED = [r["name"] for r in _mine()]
IMPLEMENTED = {"arch", "asset", "cam", "cost", "flatten", "mold", "nest", "opt", "scan"}
BUILTIN = [name for name in RESERVED if name.split(".")[0] in IMPLEMENTED]
PENDING = sorted(set(RESERVED) - set(BUILTIN))
for _module in MODULES:
    if _module not in IMPLEMENTED:
        importlib.import_module(f"cad_for_ai.ops.planned.{_module}")
for _name in BUILTIN:
    active().get(_name)


def test_the_28_contracts_of_work_packages_are_declared() -> None:
    """Each contract belongs to its original namespace."""
    assert len(RESERVED) == 28
    for name in RESERVED:
        spec = contract.spec_of(name)
        if name in BUILTIN:
            assert spec.stability == "stable", name
            assert spec.module.startswith(f"cad_for_ai.ops.{name.split('.')[0]}.")
            continue
        assert spec.stability == "planned", name
        assert spec.module == f"cad_for_ai.ops.planned.{name.split('.')[0]}"


@pytest.mark.parametrize("name", RESERVED)
def test_contract_passes_the_kit(name: str) -> None:
    """Spec and schema areas: name, summary, documented and unit-suffixed params, metrics, >= 1 analytic Case whose
    params validate against the signature and whose fixtures exist."""
    spec = contract.spec_of(name)
    problems = contract.check_spec(spec) + contract.check_schema(spec)
    assert [p.line() for p in problems if p.sev == "fail"] == []
    cases = acceptance(name)
    assert cases and all(c.derivation.strip() and c.expect for c in cases)


@pytest.mark.parametrize("name", PENDING)
def test_calling_gives_e_not_implemented_with_the_scaffold_command(name: str) -> None:
    """The first case's params pass validation, and the call ends in E_NOT_IMPLEMENTED (exit 7) whose fix starts
    with `cadforai plugin new x.<you> --implements <name>`."""
    from cad_for_ai.core.errors import exit_for
    from cad_for_ai.core.execute import execute

    env = execute(name, dict(acceptance(name)[0].params))
    assert env.error is not None and env.error.code == "E_NOT_IMPLEMENTED"
    assert exit_for("E_NOT_IMPLEMENTED") == 7
    assert str(env.error.fix).startswith(f"cadforai plugin new x.<you> --implements {name}")


def test_listed_with_planned() -> None:
    """Ordinary search exposes all shipped providers."""

    planned = {e.name for e in active().find("", planned=True, limit=10_000)}
    default = {e.name for e in active().find("", limit=10_000)}
    assert set(RESERVED) <= planned and not set(PENDING) & default
    assert set(BUILTIN) <= default


def test_signatures_follow_the_reserved_list() -> None:
    """Every parameter of work_packages.json's signature exists (with the renames recorded in impl-plugins.md:
    path -> path_mm, outline -> outline_mm, parting -> parting_mm), and every listed metric is returned."""
    renames = {
        "arch.wall": {"path": "path_mm"},
        "frame.member": {"path": "path_mm"},
        "arch.slab": {"outline": "outline_mm"},
        "mold.split": {"parting": "parting_mm"},
    }
    for row in _mine():
        spec = contract.spec_of(row["name"])
        props = set(spec.params_schema["properties"])
        inner = row["sig"][row["sig"].index("(") + 1 : row["sig"].rindex(")")]
        names = [part.split(":")[0].strip() for part in _split_params(inner)]
        rename = renames.get(row["name"], {})
        assert {rename.get(n, n) for n in names} <= props, row["name"]
        listed = [m.strip().split(" ")[0] for m in row["returns"].split(";")[0].split(",")]
        fixed = {"cut_angles": "cut_angles_deg"}
        assert {fixed.get(m, m) for m in listed if m} <= set(spec.returns), row["name"]


def _split_params(text: str) -> list[str]:
    parts, depth, cur = [], 0, ""
    for ch in text:
        depth += ch in "[(" or 0
        depth -= ch in "])" or 0
        if ch == "," and depth == 0:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    return [p for p in [*parts, cur] if p.strip()]


def test_case_values_are_the_closed_forms() -> None:
    """The expected values are the derivations, recomputed: pocket (400 - 36 (1 - pi/4)) 5, contour 160 + 6 pi,
    drill 10 + 2.5 / tan(59 deg), route 160 + 10 pi, board 8000 - 4 pi 1.6^2, cylinder wall 2 pi 10 20, tube
    (400 - 256) 1000 7.85 / 1000, wall 1000 200 2500, slab 10000 8000 200, door 900 2100 200, stair 2800 / 16."""
    expect = {name: acceptance(name)[0].expect for name in RESERVED}
    assert expect["cam.pocket"]["removed_mm3"][0] == approx((400 - 36 * (1 - math.pi / 4)) * 5)
    assert expect["cam.contour"]["path_length_mm"][0] == approx(160 + 6 * math.pi)
    assert expect["cam.drill"]["depth_mm"][0] == approx(10 + 2.5 / math.tan(math.radians(59)))
    assert expect["route.pipe"]["length_mm"][0] == approx(200 - 2 * 20 + math.pi * 20 / 2)
    assert expect["ecad.board_outline"]["area_mm2"][0] == approx(8000 - 4 * math.pi * 1.6**2)
    assert expect["flatten.surface"]["area_mm2"][0] == approx(2 * math.pi * 10 * 20)
    assert expect["frame.member"]["mass_g"][0] == approx((400 - 256) * 1000 * 7.85 / 1000)
    assert expect["arch.wall"]["volume_mm3"][0] == approx(1000 * 200 * 2500)
    assert expect["arch.slab"]["volume_mm3"][0] == approx(10000 * 8000 * 200)
    assert expect["arch.opening"]["removed_mm3"][0] == approx(900 * 2100 * 200)
    assert expect["arch.stair"]["risers"][0] == math.ceil(2800 / 180) == 16
    assert expect["arch.stair"]["riser_mm"][0] == approx(2800 / 16)
    assert expect["cost.fdm"]["cost_money"][0] == approx(0.1 * 25 + 2 * 1)
    assert expect["cost.cnc"]["cost_money"][0] == approx(2 * 60 + 10)
    assert expect["cost.sheet"]["cost_money"][0] == approx(1 * 2 + 1.5 * 1)
    assert expect["nest.true_shape"]["utilisation_ratio"][0] == approx(8 * 50 * 50 / 2 / 10000)


def test_cam_post_checks_the_round_trip_and_costs_flag_estimates() -> None:
    """cam.post's case checks the round trip of section 8.17 within one op: the provider reads its file back and
    readback_max_error_mm = 0 holds within an absolute 0.001 mm (an expected 0 takes the tolerance as absolute).
    The cost contracts tell providers that an estimated mass, time or cut length warns W_ESTIMATE (a trust-critical
    warning, section 4.8), and describe shows it."""
    case = acceptance("cam.post")[0]
    assert case.expect["readback_max_error_mm"] == (0.0, 0.001) and case.expect["moves"] == (3, 0.0)
    assert contract.spec_of("cam.post").returns["readback_max_error_mm"].unit == "mm"
    assert contract.case_close(0.0009, 0.0, 0.001) and not contract.case_close(0.002, 0.0, 0.001)
    for name in ("cost.fdm", "cost.cnc", "cost.sheet"):
        assert "W_ESTIMATE" in contract._describe_text(contract.spec_of(name)), name


def test_drill_plate_fixture_is_polygon_exact() -> None:
    """drill_plate n=4 d=5 t=10: V = 80 x 20 x 10 - 4 P t with P the 36-gon area of r 2.5 (sagitta 0.01 mm);
    genus 4; the hole walls hole.wall[0..3] are cylinders."""
    from cad_for_ai.kernel.fixtures import sagitta_segments

    model, exact = fixture_model("drill_plate", n=4, d_mm=5, t_mm=10)
    seg = sagitta_segments(2.5)
    assert exact["volume_mm3"] == approx(80 * 20 * 10 - 4 * polygon(seg).area_mm2(2.5) * 10)
    assert model.volume_mm3() == approx(exact["volume_mm3"], rel=1e-9)
    assert model.genus() == 4
    walls = [n for n in model.names.names() if n.startswith("hole.wall")]
    assert walls == [f"hole.wall[{k}]" for k in range(4)]
    assert all(model.face_props(model.names.ids(n)[0]).type == "cyl" for n in walls)


def test_other_fixtures() -> None:
    """right_wedge V = a b t / 2 = 3750; icosphere k=5: 20 x 4^5 = 20480 triangles on the sphere r 10; uv_cube
    V = s^3 = 1000 with u, v channels; cnc_square: 3 moves, 30 mm; box_cloud: points on the box surface moved by
    (1, 2, 3) and 5 deg about z, so undoing the motion puts every point on a face."""
    wedge, ex = fixture_model("right_wedge", a_mm=50, b_mm=50, t_mm=3)
    assert wedge.volume_mm3() == approx(50 * 50 * 3 / 2) == approx(ex["volume_mm3"])
    ico, ex = fixture_model("icosphere", k=5, r_mm=10)
    verts, _tris, _ = ico.arrays()
    assert ico.tris() == 20480 == ex["tris"]
    assert np.linalg.norm(verts, axis=1) == approx(np.full(len(verts), 10.0), rel=1e-12)
    cube, ex = fixture_model("uv_cube", size_mm=10)
    assert cube.volume_mm3() == approx(1000.0) and cube.prop_arrays()[0].shape[1] == 5
    path, ex = fixture_model("cnc_square", side_mm=10, feed_mm_s=10)
    lengths = np.hypot(path.cols["x1_mm"] - path.cols["x0_mm"], path.cols["y1_mm"] - path.cols["y0_mm"])
    assert len(path) == 3 and float(lengths.sum()) == approx(30.0) == approx(ex["cut_length_mm"])
    cloud, ex = fixture_model("box_cloud", dx_mm=1, dy_mm=2, dz_mm=3, rz_deg=5)
    a = math.radians(5)
    rot = np.array([[math.cos(a), -math.sin(a), 0], [math.sin(a), math.cos(a), 0], [0, 0, 1]])
    back = (cloud.points - [1, 2, 3]) @ rot
    on_face = (
        np.isclose(np.abs(back[:, 0]), 10)
        | np.isclose(np.abs(back[:, 1]), 5)
        | np.isclose(back[:, 2], 0)
        | np.isclose(back[:, 2], 5)
    )
    assert on_face.all() and len(back) == ex["points"]


def test_case_files_exist_and_hold_the_case_inputs() -> None:
    """templates/case_files: the G-code of cam.read (2 moves, F600), the KiCad board of ecad.board_outline
    (100 x 80 with 4 circles of r 1.6 on Edge.Cuts) and the pipeline of opt.parameters."""
    files = {p.name: p for p in contract.case_files_dir().iterdir()}
    gcode = files["cam_read_square.nc"].read_text(encoding="utf-8")
    assert "G1 X10 Y0 F600" in gcode and "G1 X10 Y10" in gcode
    board = files["board_100x80.kicad_pcb"].read_text(encoding="utf-8")
    assert "(gr_rect (start 0 0) (end 100 80)" in board and board.count("gr_circle") == 4
    pipeline = json.loads(files["opt_quadratic.cadforai.json"].read_text(encoding="utf-8"))
    assert pipeline["steps"]["f"]["op"] == "calc.expr"
    for name in RESERVED:
        for value in contract._fixture_names(acceptance(name)[0].params):
            assert contract._fixture_known(value), (name, value)


@pytest.mark.integration
def test_every_reserved_contract_of_section_2_1_has_a_case() -> None:
    """On the merged tree all 88 reserved contracts of work_packages.json are registered as planned (or have a
    provider) and each has >= 1 acceptance case."""

    data = json.loads((ROOT / "docs" / "design" / "work_packages.json").read_text(encoding="utf-8"))
    names = [r["name"] for p in data["packages"] for r in p.get("reserved") or ()]
    assert len(names) == 88
    for name in names:
        active().get(name)
    missing = [n for n in names if not acceptance(n)]
    assert missing == []
