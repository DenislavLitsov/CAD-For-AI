"""Compare the local CAD CLI to a standalone standard-library calculation on a separate problem set."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import platform
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import cad_for_ai
from cad_for_ai.core.registry import Registry
from cad_for_ai.core.render import estimate_tokens

if __package__:
    from . import bench, bench_compare
else:
    import bench_compare

    import bench

HERE = Path(__file__).resolve()
DATA = HERE.parents[1] / "bench" / "independent"
CASES = DATA / "cases.json"
SOLVER = DATA / "solve.py"


def encode(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def source(path: Path) -> bytes:
    """Make text fingerprints and copies independent of the checkout's LF or CRLF policy."""
    return path.read_text(encoding="utf-8").encode()


def fixture(name: str, inputs: dict) -> dict[str, bytes]:
    """Build identical fixture bytes for each participant before either process runs."""
    if name == "travel":
        return {"travel.gcode": source(DATA / "travel.gcode")}
    if name != "offset_stl":
        return {}
    origin = inputs["origin"]
    points = [origin]
    for i, size in enumerate(inputs["legs"]):
        point = list(origin)
        point[i] += size
        points.append(point)
    content = bytearray(struct.pack("<80sI", b"translated tetrahedron, millimetres", 4))
    for i, j, k in ((0, 2, 1), (0, 1, 3), (0, 3, 2), (1, 2, 3)):
        a, b, c = points[i], points[j], points[k]
        ab = [y - x for x, y in zip(a, b)]
        ac = [z - x for x, z in zip(a, c)]
        normal = [ab[i] * ac[j] - ab[j] * ac[i] for i, j in ((1, 2), (2, 0), (0, 1))]
        unit = [v / math.hypot(*normal) for v in normal]
        content += struct.pack("<12fH", *unit, *a, *b, *c, 0)
    return {"input.stl": bytes(content)}


class Client:
    """Count complete JSON replies, including intermediate model references and diagnostic fields."""

    def __init__(self, path: Path):
        self.path = path
        self.env = {**bench.environment(path.parent), "CADFORAI_WORKSPACE": str(path)}
        self.calls: list[dict] = []

    def request(self, operation: str, cmd: list[str], payload: dict, *, fields: str = "") -> tuple[dict, int]:
        raw = encode(payload)
        # A CAD request also selects its operation and result paths outside stdin.
        # The reference includes its case name in JSON and accepts no field list.
        call = {
            "operation": operation,
            "input_json_bytes": len(raw.encode()),
            "selector_bytes": len(operation.encode()) + len(fields.encode()) if fields else 0,
        }
        if fields:
            call["fields"] = fields.split(",")
        self.calls.append(call)
        proc = subprocess.run(
            cmd, input=raw, cwd=self.path, env=self.env, encoding="utf-8", capture_output=True, timeout=180, check=False
        )
        text = proc.stdout.rstrip("\r\n")
        call.update(exit=proc.returncode, output_bytes=len(text.encode()), output_tokens=estimate_tokens(text))
        try:
            answer = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{operation}: exit {proc.returncode}, no valid JSON response") from exc
        if not isinstance(answer, dict):
            raise TypeError(f"{operation}: expected a JSON object")
        return answer, proc.returncode

    def cad(self, op: str, fields: str, **params) -> dict:
        cmd = [str(bench.COMMAND), op, "--fields", fields, "--json", "-"]
        answer, code = self.request(op, cmd, params, fields=fields)
        if answer.get("ok") is not True or code != int(answer.get("verdict") in ("fail", "incomplete")):
            raise ValueError(f"{op}: exit {code}, {answer.get('error', {}).get('code', 'unexpected response')}")
        return answer

    def independent(self, name: str, inputs: dict) -> dict:
        # The copied script receives neither the answer key nor any CAD package paths.
        path = self.path / "solve.py"
        path.write_bytes(source(SOLVER))
        payload = {"case": name, "inputs": inputs}
        answer, code = self.request("stdlib", [sys.executable, "-I", "-S", path.name], payload)
        if code != 0:
            raise ValueError(f"independent calculation exited {code}")
        return answer


def cad_answer(client: Client, name: str, p: dict) -> dict:
    run = client.cad
    if name == "offset_stl":
        opened = run("io.read", "models.out", path="input.stl", units="mm")
        row = run(
            "measure.mass",
            "data.volume_mm3,data.mass_g,data.com_mm",
            model=opened["models"]["out"],
            density_g_cm3=p["density_g_cm3"],
        )["data"]
        x, y, z = row["com_mm"]
        return {"volume_mm3": row["volume_mm3"], "mass_g": row["mass_g"], "x_mm": x, "y_mm": y, "z_mm": z}
    if name == "ring":
        ring = "fixture:tube:od_mm={outer_d_mm},id_mm={inner_d_mm},h_mm={height_mm},segments={segments}".format(**p)
        return run("measure.mass", "data.volume_mm3,data.mass_g", model=ring, density_g_cm3=p["density_g_cm3"])["data"]
    if name == "perforated_plate":
        plate = run(
            "part.primitive",
            "models.out",
            shape="box",
            size_mm=[p["width_mm"], p["depth_mm"], p["thickness_mm"]],
            feature="plate",
        )
        pierced = run(
            "part.hole",
            "models.out",
            model=plate["models"]["out"],
            face="plate.top",
            diameter_mm=p["hole_mm"],
            at_mm=[p["center_mm"]],
        )
        row = run("measure.mass", "data.volume_mm3,data.com_mm", model=pierced["models"]["out"], density_g_cm3=1)[
            "data"
        ]
        return {"volume_mm3": row["volume_mm3"], "x_mm": row["com_mm"][0], "y_mm": row["com_mm"][1]}
    if name == "slide":
        pose = [[1, 0, 0, p["axis_spacing_mm"]], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]
        pieces = {k: "fixture:cube:size_mm=" + str(p[k + "_mm"]) for k in ("fixed", "moving")}
        joint = {
            "name": "stroke",
            "kind": "prismatic",
            "parent": "fixed",
            "child": "moving",
            "axis": "-x",
            "range_mm": [0, p["stroke_mm"]],
        }
        rig = run("asm.create", "models.out", parts=pieces, placements={"moving": pose}, joints=[joint])
        row = run(
            "asm.sweep", "data.min_gap_mm,data.at_pose,data.max_overlap_mm3", asm=rig["models"]["out"], joint="stroke"
        )["data"]
        return {"gap_mm": row["min_gap_mm"], "at_mm": row["at_pose"]["stroke"], "overlap_mm3": row["max_overlap_mm3"]}
    if name == "stack":
        terms = [
            {"nominal_mm": abs(x), "dir": -1 if x < 0 else 1, "plus_mm": width, "minus_mm": width}
            for x, width in p["terms_mm"]
        ]
        return run("fit.stackup", "data.nominal_mm,data.min_mm,data.max_mm", chain=terms, method="rss")["data"]
    if name == "offset_fit":
        result = run(
            "fit.check",
            "data.clearance_mm,data.radial_gap_range_mm,data.radial_margin_mm,verdict",
            hole=f"fixture:tube:id_mm={p['hole_mm']}::tube.inner",
            shaft=f"fixture:cylinder:r_mm={p['shaft_mm'] / 2}::cylinder.wall",
            axis_offset_mm=p["offset_mm"],
            min_radial_gap_mm=p["required_mm"],
            nominal_mm=p["nominal_mm"],
            hole_variation_mm=p["hole_variation_mm"],
            shaft_variation_mm=p["shaft_variation_mm"],
        )
        row = result["data"]
        if result["verdict"] not in ("pass", "fail"):
            raise ValueError("the fit check was inconclusive")
        return {
            "diametral_mm": row["clearance_mm"],
            "radial_min_mm": row["radial_gap_range_mm"][0],
            "radial_max_mm": row["radial_gap_range_mm"][1],
            "margin_mm": row["radial_margin_mm"],
            "meets_gap": result["verdict"] == "pass",
        }
    if name == "bend":
        return run("calc.bend_allowance", "data.allowance_mm,data.deduction_mm", **p)["data"]
    if name == "supports":
        length, width, height = p["length_mm"], p["width_mm"], p["height_mm"]
        fixtures = [
            {"at": "box.side[-x]", "dofs": "z"},
            {"at": "box.side[+x]", "dofs": "z"},
            {"at": f"point({-length / 2},{-width / 2},0)", "dofs": "xy"},
            {"at": f"point({length / 2},{-width / 2},0)", "dofs": "y"},
        ]
        loads = [
            {"at": "box.top", "pressure_mpa": p["pressure_mpa"]},
            {"at": f"point({p['from_center_mm']},0,{height})", "force_n": [0, 0, -p["point_n"]]},
        ]
        data = run(
            "fe.voxel_static",
            "data.fixture_reactions.rows.0.force_n.2,data.fixture_reactions.rows.1.force_n.2,"
            "data.converged,data.shared_fixture_dofs",
            model=f"fixture:box:x_mm={length},y_mm={width},z_mm={height}",
            fixtures=fixtures,
            loads=loads,
            voxel_mm=p["voxel_mm"],
            max_snap_mm=0,
        )["data"]
        if not data["converged"] or data["shared_fixture_dofs"]:
            raise ValueError("support forces cannot be evaluated individually")
        rows = data["fixture_reactions"]["rows"]
        return {"left_n": rows["0"]["force_n"]["2"], "right_n": rows["1"]["force_n"]["2"]}
    if name == "spring":
        data = run(
            "calc.spring",
            "data.rate_n_per_mm,data.working_force_n,data.remaining_travel_mm",
            wire_d_mm=p["wire_d_mm"],
            mean_d_mm=p["mean_d_mm"],
            active_coils=p["turns"],
            free_length_mm=p["free_mm"],
            compression_mm=p["compression_mm"],
            g_mpa=p["shear_mpa"],
        )["data"]
        return {
            "rate_n_per_mm": data["rate_n_per_mm"],
            "force_n": data["working_force_n"],
            "remaining_mm": data["remaining_travel_mm"],
        }
    if name == "gears":
        a, b = p["teeth"]
        data = run(
            "calc.gear_pair",
            "data.center_distance_mm,data.coupling_ratio,data.radial_force_n,data.normal_force_n",
            module_mm=p["module_mm"],
            teeth_1=a,
            teeth_2=b,
            pressure_deg=p["pressure_deg"],
            width_mm=p["width_mm"],
            torque_nmm=p["torque_nmm"],
        )["data"]
        return {
            "spacing_mm": data["center_distance_mm"],
            "coupling_ratio": data["coupling_ratio"],
            "radial_n": data["radial_force_n"],
            "normal_n": data["normal_force_n"],
        }
    if name == "blank":
        if (p["speed_mm_s"], p["pierce_s"]) != (10, 0.3):
            raise ValueError("the fixed generic cutting profile has different assumptions")
        drawing = "fixture:part_rect:w_mm={width_mm},h_mm={height_mm}".format(**p)
        row = run(
            "check.laser",
            "data.cut_length_mm,data.pierces,data.est_time_s",
            target=drawing,
            cut2d="cut2d:co2_60w_generic",
        )["data"]
        return {"length_mm": row["cut_length_mm"], "pierces": row["pierces"], "time_s": row["est_time_s"]}
    if name == "travel":
        path = run("gcode.read", "models.out", path="travel.gcode")
        return run("gcode.stats", "data.layers,data.retractions,data.travel_m", toolpath=path["models"]["out"])["data"]
    raise ValueError("unknown case")


def compare(expected: dict, left: dict, right: dict) -> dict:
    if not expected or any(set(values) != set(expected) for values in (left, right)):
        raise ValueError("both solvers must return exactly the requested measurements")
    items = {}
    for key, target in expected.items():
        a, b = left[key], right[key]
        match_b = [b, target[1]] if isinstance(target, list) and type(b) in (float, int) else b
        items[key] = {
            "cli": a,
            "independent": b,
            "expected": target,
            "ok": bench.matches(a, target) and bench.matches(b, target) and bench.matches(a, match_b),
        }
    return items


def run_cases(names: list[str]) -> dict:
    cases = json.loads(CASES.read_text(encoding="utf-8"))
    order = names or list(cases)
    if not order or len(order) != len(set(order)) or set(order) - cases.keys():
        raise ValueError("choose distinct case IDs from bench/independent/cases.json")
    results = []
    with tempfile.TemporaryDirectory(prefix="cad-bench-") as root:
        for index, name in enumerate(order):
            case = cases[name]
            inputs = case["inputs"]
            files = fixture(name, inputs)
            # Only the file carries the tetrahedron coordinates.
            supplied = {"density_g_cm3": inputs["density_g_cm3"]} if name == "offset_stl" else inputs
            item = {
                "id": name,
                "input_sha256": sha(
                    encode(
                        {"case": name, "inputs": supplied, "files": {f: sha(raw) for f, raw in files.items()}}
                    ).encode()
                ),
            }
            results.append(item)
            answers = {}
            for lane in ("cli", "independent") if index % 2 == 0 else ("independent", "cli"):
                path = Path(root) / lane / name
                path.mkdir(parents=True)
                for file, raw in files.items():
                    (path / file).write_bytes(raw)
                client = Client(path)
                start = time.perf_counter_ns()
                try:
                    answers[lane] = (
                        cad_answer(client, name, supplied) if lane == "cli" else client.independent(name, supplied)
                    )
                except (KeyError, ValueError, TypeError, IndexError, OSError, subprocess.TimeoutExpired) as exc:
                    item[f"{lane}_error"] = str(exc)[:240]
                item[lane] = {"calls": client.calls, "elapsed_ms": round((time.perf_counter_ns() - start) / 1e6, 3)}
            try:
                item["fields"] = compare(case["expect"], answers["cli"], answers["independent"])
                item["ok"] = all(field["ok"] for field in item["fields"].values())
            except (KeyError, ValueError) as exc:
                item["ok"] = False
                item["comparison_error"] = str(exc)
            print(name, "OK" if item["ok"] else "failed", file=sys.stderr, flush=True)
    report = {
        "format": 1,
        "engine": cad_for_ai.__version__,
        "python": platform.python_version(),
        "system": platform.system(),
        "cases_sha256": sha(source(CASES)),
        "reference_sha256": sha(source(SOLVER)),
        "runner_sha256": sha(
            b"\0".join(source(path) for path in (HERE, Path(bench.__file__), Path(bench_compare.__file__)))
        ),
        "reference_bytes": len(source(SOLVER)),
        "tasks": results,
        "passed": sum(x["ok"] for x in results),
        "measurements": sum(len(x.get("fields", {})) for x in results),
        "ok": all(x["ok"] for x in results),
    }
    # Failed or absent answers must not look like token savings.
    if report["ok"]:
        # Rank the plain descriptions separately. Neither search is part of the measured process time.
        with tempfile.TemporaryDirectory(prefix="cad-bench-search-") as index:
            registry = Registry(plugins=False, cache_dir=Path(index))
            catalog = {e.name: e for e in registry.find(limit=10000)}
            report["catalog_sha256"] = bench_compare.digest(
                {name: [e.version, e.summary, e.keywords, e.available] for name, e in catalog.items()}
            )
            for item in results:
                ops = [call["operation"] for call in item["cli"]["calls"]]
                item["search"] = bench_compare.rank_workflow(
                    cases[item["id"]]["request"], registry, catalog, list(dict.fromkeys(ops)), ops[-1]
                )
        report["search_at_3"] = {key: bench_compare.retrieval(results, key) for key in ("registry", "word_overlap")}
        for lane in ("cli", "independent"):
            calls = [call for item in results for call in item[lane]["calls"]]
            report[lane] = {
                "round_trips": len(calls),
                "retries": 0,
                "elapsed_ms": round(sum(row[lane]["elapsed_ms"] for row in results), 3),
                **{
                    k: sum(call[k] for call in calls)
                    for k in ("input_json_bytes", "selector_bytes", "output_bytes", "output_tokens")
                },
            }
    report["report_sha256"] = sha(encode(report).encode())
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("names", nargs="*", help="IDs from bench/independent/cases.json")
    parser.add_argument("--output", type=Path, help="also create a new report file")
    args = parser.parse_args()
    if args.output and args.output.exists():
        parser.error("output already exists")
    try:
        report = run_cases(args.names)
    except ValueError as exc:
        parser.error(str(exc))
    raw = encode(report)
    if args.output:
        try:
            with args.output.open("x", encoding="utf-8") as stream:
                stream.write(raw + "\n")
        except FileExistsError:
            parser.error("output already exists")
    print(raw)
    return int(not report["ok"])


if __name__ == "__main__":
    raise SystemExit(main())
