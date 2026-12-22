"""The other checks of the contract kit, each with a failing fixture and its repaired version: geometry of
producing ops, accept (interface cases on a provider), schema and describe budgets, expect values, file writes,
threads, namespace ownership, implements, validated_by, rule packs, layering, ownership globs and the helpers
(resolve_path, case_close, normalize_envelope)."""

from __future__ import annotations

import json
import os
import textwrap
from pathlib import Path

import pytest

from cad_for_ai.core.expr import compile_expr
from cad_for_ai.core.types import PosLength
from cad_for_ai.plugins import contract
from cad_for_ai.plugins.contract import KitReport, run_kit
from cad_for_ai.testing import stub_op
from cad_for_ai.testing.contract import plugin_sandbox

HEADER = """\
from __future__ import annotations

import tempfile
import threading
from pathlib import Path

import manifold3d as m3d

from cad_for_ai.plugin import (
    Case, Ctx, MeshModel, Metric, PosLength, Result, interface, op,
)
"""


def _plugin(tmp_path: Path, stem: str, body: str) -> Path:
    path = tmp_path / f"{stem}.py"
    path.write_text(HEADER + "\n" + textwrap.dedent(body), encoding="utf-8")
    return path


def _kit(path: Path, *areas: str) -> KitReport:
    return run_kit(path, areas=areas or None, max_examples=3, workspace=path.parent / "kitws")


def _checks(report: KitReport) -> set[tuple[str, str]]:
    return {(p.area, p.check) for p in report.failures}


@pytest.fixture
def sandbox(tmp_path: Path):
    with plugin_sandbox(tmp_path) as reg:
        yield reg


BUILD = """
@op("x.{stem}.plate", version="0.1.0", produces="mesh",
    returns={{"volume_mm3": Metric("mm3", "volume"), "bodies": Metric("count", "bodies")}},
    examples=[{{"params": {{"x_mm": 10}}}}])
def plate(ctx: Ctx, x_mm: PosLength = 10) -> Result:
    \"\"\"A plate (kit test op).

    Args:
        x_mm: size.
    \"\"\"
    solid = m3d.Manifold.cube((x_mm, x_mm, 2.0)){extra}
    model = {build}
    return Result(data={{"volume_mm3": model.volume_mm3(), "bodies": {bodies}}}, models={{"out": model}})
"""


def test_geometry_unnamed_faces_and_body_count(tmp_path: Path, sandbox: object) -> None:
    """A produced mesh whose faces are unnamed and whose reported body count is wrong fails; the repaired op
    (faces named by normal, the real count) passes. Volume 10 x 10 x 2 = 200 mm3."""
    bad_build = "MeshModel(manifold=solid)"
    bad = _plugin(tmp_path, "badgeo", BUILD.format(stem="badgeo", extra="", build=bad_build, bodies=2))
    checks = _checks(_kit(bad, "geometry"))
    assert ("geometry", "unnamed") in checks and ("geometry", "bodies") in checks
    good_build = "MeshModel.from_manifold(solid, feature=ctx.feature, roles_by_normal=True)"
    good = _plugin(tmp_path, "goodgeo", BUILD.format(stem="goodgeo", extra="", build=good_build, bodies=1))
    assert _kit(good, "geometry", "run").ok


def test_geometry_sliver_bodies(tmp_path: Path, sandbox: object) -> None:
    """A second body of 1e-6 mm3 next to the plate is a sliver body."""
    extra = " + m3d.Manifold.cube((0.01, 0.01, 0.01)).translate((50.0, 0.0, 0.0))"
    good_build = "MeshModel.from_manifold(solid, feature=ctx.feature, roles_by_normal=True)"
    bad = _plugin(tmp_path, "badsliver", BUILD.format(stem="badsliver", extra=extra, build=good_build, bodies=2))
    assert ("geometry", "slivers") in _checks(_kit(bad, "geometry"))


def test_accept_runs_the_interface_cases_on_a_provider(tmp_path: Path, sandbox: object) -> None:
    """A provider of an interface whose case expects area_mm2 = 2 x 3 = 6 passes when it multiplies, and fails
    (accept.case_failed) when it adds (2 + 3 = 5)."""
    source = """
    @interface("x.{stem}.area", version="1.0.0", returns={{"area_mm2": Metric("mm2", "area")}},
               acceptance=[Case(params={{"a_mm": 2, "b_mm": 3}}, expect={{"area_mm2": (6.0, 1e-9)}},
                                derivation="2 x 3")])
    def area(a_mm: PosLength, b_mm: PosLength) -> Result:
        \"\"\"Area of a rectangle.

        Args:
            a_mm: side a.
            b_mm: side b.
        \"\"\"


    @op("x.{stem}.provider", version="0.1.0", implements="x.{stem}.area",
        returns={{"area_mm2": Metric("mm2", "area")}}, examples=[{{"params": {{"a_mm": 2, "b_mm": 3}}}}])
    def provider(a_mm: PosLength, b_mm: PosLength) -> dict:
        \"\"\"Area of a rectangle (provider).

        Args:
            a_mm: side a.
            b_mm: side b.
        \"\"\"
        return {{"area_mm2": a_mm {sign} b_mm}}
    """
    bad = _plugin(tmp_path, "badaccept", source.format(stem="badaccept", sign="+"))
    assert ("accept", "case_failed") in _checks(_kit(bad, "accept"))
    good = _plugin(tmp_path, "goodaccept", source.format(stem="goodaccept", sign="*"))
    report = _kit(good, "accept", "spec")
    assert report.ok, [p.line() for p in report.failures]


def test_provider_examples_find_their_case_files(tmp_path: Path, sandbox: object) -> None:
    """A provider's examples are its interface's cases (`plugin new --implements`). When they name a case input
    file (cam_read_square.nc holds two G1 blocks), the run, errors and accept areas copy that file, and only that
    one, into the run's workspace first, so a provider opening it with ctx.workspace.file_path passes in a fresh
    workspace."""
    source = """
    from cad_for_ai.plugin import FileIn


    @interface("x.{stem}.moves", version="1.0.0", returns={{"moves": Metric("count", "G1 blocks")}},
               acceptance=[Case(params={{"path": "cam_read_square.nc"}}, expect={{"moves": (2, 0.0)}},
                                derivation="two G1 blocks")])
    def moves(path: FileIn) -> Result:
        \"\"\"Count the G1 blocks of a G-code file.

        Args:
            path: the G-code file.
        \"\"\"


    @op("x.{stem}.reader", version="0.1.0", implements="x.{stem}.moves",
        returns={{"moves": Metric("count", "G1 blocks")}},
        examples=[{{"params": {{"path": "cam_read_square.nc"}}, "expect": {{"moves": (2, 0)}}}}])
    def reader(ctx: Ctx, path: FileIn) -> dict:
        \"\"\"Count the G1 blocks of a G-code file (provider).

        Args:
            path: the G-code file.
        \"\"\"
        text = Path(ctx.workspace.file_path(path)).read_text(encoding="utf-8")
        return {{"moves": sum(1 for line in text.splitlines() if line.startswith("G1"))}}
    """
    path = _plugin(tmp_path, "casefiles", source.format(stem="casefiles"))
    workspace = tmp_path / "freshws"
    report = run_kit(path, areas=["run", "errors", "accept"], max_examples=3, workspace=workspace)
    assert report.ok, [p.line() for p in report.failures]
    assert (workspace / "cam_read_square.nc").is_file()
    assert not (workspace / "board_100x80.kicad_pcb").exists()


def test_implements_must_accept_every_interface_parameter(tmp_path: Path, sandbox: object) -> None:
    """A provider that drops an interface parameter or returns another unit is a spec.implements problem."""
    path = _plugin(
        tmp_path,
        "badimpl",
        """
        @interface("x.badimpl.area", version="1.0.0", returns={"area_mm2": Metric("mm2", "area")},
                   acceptance=[Case(params={"a_mm": 2, "b_mm": 3}, expect={"area_mm2": (6.0, 1e-9)}, derivation="2 x 3")])
        def area(a_mm: PosLength, b_mm: PosLength) -> Result:
            \"\"\"Area of a rectangle.

            Args:
                a_mm: side a.
                b_mm: side b.
            \"\"\"


        @op("x.badimpl.provider", version="0.1.0", implements="x.badimpl.area",
            returns={"area_mm3": Metric("mm3", "volume")}, examples=[{"params": {"a_mm": 2}}])
        def provider(a_mm: PosLength) -> dict:
            \"\"\"A wrong provider.

            Args:
                a_mm: side a.
            \"\"\"
            return {"area_mm3": a_mm}
        """,
    )
    msgs = [p.msg for p in _kit(path, "spec").failures if p.check == "implements"]
    assert any("b_mm" in m for m in msgs) and any("area_mm2" in m for m in msgs)


def test_expect_values_and_writes_outside_the_workspace(
    tmp_path: Path, sandbox: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An example whose expect is wrong (2 x 2 = 4, not 5) and an op writing beside the workspace are reported.
    The allowed roots are narrowed to the workspace here, because pytest's tmp_path lies in the (allowed) temp dir."""
    import os

    outside = tmp_path / "outside"
    outside.mkdir()
    target = (outside / "leak.txt").as_posix()
    path = _plugin(
        tmp_path,
        "badrun",
        f"""
        @op("x.badrun.op", version="0.1.0", returns={{"v_mm": Metric("mm", "a length")}},
            examples=[{{"params": {{"x_mm": 2}}, "expect": {{"v_mm": (5.0, 1e-6)}}}}])
        def run_op(x_mm: PosLength = 2) -> dict:
            \"\"\"A kit test op.

            Args:
                x_mm: size.
            \"\"\"
            Path({target!r}).write_text("x", encoding="utf-8")
            return {{"v_mm": x_mm * x_mm}}
        """,
    )
    workspace = tmp_path / "kitws"
    workspace.mkdir()
    monkeypatch.setattr(contract, "_allowed_roots", lambda ws: [os.path.normcase(os.path.realpath(workspace))])
    report = run_kit(path, areas=["run"], max_examples=3, workspace=workspace)
    assert ("run", "expect") in _checks(report)
    assert ("run", "writes") in _checks(report)
    assert contract._outside(target, [os.path.normcase(os.path.realpath(workspace))])
    assert not contract._outside((workspace / "x.txt").as_posix(), [os.path.normcase(os.path.realpath(workspace))])


@pytest.mark.skipif(not Path("/proc/self/fd").is_dir(), reason="requires descriptor paths")
def test_record_writes_resolves_relative_file_descriptors(tmp_path: Path) -> None:
    (tmp_path / "source").touch()
    fd = os.open(tmp_path, os.O_RDONLY)
    try:
        with contract.record_writes() as seen:
            os.rename("source", "dest", src_dir_fd=fd, dst_dir_fd=fd)
            os.unlink("dest", dir_fd=fd)
            os.mkdir("child", dir_fd=fd)
            os.rmdir("child", dir_fd=fd)
        assert seen == [str(tmp_path / name) for name in ("dest", "dest", "child", "child")]
    finally:
        os.close(fd)


def test_record_writes_sees_files_opened_for_writing(tmp_path: Path) -> None:
    """The audit observer records writes (open for write, rename, mkdir) and ignores reads."""
    src = tmp_path / "a.txt"
    src.write_text("x", encoding="utf-8")
    with contract.record_writes() as seen:
        src.read_text(encoding="utf-8")
        (tmp_path / "b.txt").write_text("y", encoding="utf-8")
        (tmp_path / "b.txt").replace(tmp_path / "c.txt")
        (tmp_path / "d").mkdir()
    names = {Path(p).name for p in seen}
    assert {"b.txt", "c.txt", "d"} <= names and "a.txt" not in names


def test_record_writes_suppresses_only_implicit_bytecode(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A first import leaves no bytecode. Explicit writes, even to the same cache paths, are still audited."""
    import importlib.util
    import sys

    monkeypatch.setattr(sys, "dont_write_bytecode", False)
    monkeypatch.setattr(sys, "pycache_prefix", None)
    source = tmp_path / "cold_import.py"
    source.write_text("answer = 42\n", encoding="utf-8")
    spec = importlib.util.spec_from_file_location("cold_import", source)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    cache = Path(importlib.util.cache_from_source(str(source)))
    with contract.record_writes() as seen:
        spec.loader.exec_module(module)
        assert module.answer == 42
        assert not cache.exists() and not seen
        cache.parent.mkdir()
        temporary = cache.with_suffix(".pyc.1234")
        temporary.write_bytes(b"explicit")
        temporary.replace(cache)
    assert {str(temporary), str(cache)} <= set(seen)
    assert not sys.dont_write_bytecode


@pytest.mark.parametrize("initial", [False, True])
def test_record_writes_restores_bytecode_after_last_monitor(initial: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    """Overlapping monitors may finish in either order, even during exception unwinding."""
    import sys
    from contextlib import ExitStack

    monkeypatch.setattr(sys, "dont_write_bytecode", initial)
    with pytest.raises(RuntimeError, match="failed call"), ExitStack() as first:
        first.enter_context(contract.record_writes())
        assert sys.dont_write_bytecode
        with contract.record_writes():
            first.close()
            assert sys.dont_write_bytecode
            raise RuntimeError("failed call")
    assert sys.dont_write_bytecode is initial


THREADS = """
@op("x.{stem}.op", version="0.1.0", cost="{cost}", returns={{"v_mm": Metric("mm", "a length"),
    "cpus": Metric("count", "len(ctx.cpus)")}}, examples=[{{"params": {{}}}}])
def run_op(ctx: Ctx) -> dict:
    \"\"\"A kit test op.\"\"\"
    {body}
    return {{"v_mm": 1.0, "cpus": len(ctx.cpus)}}
"""
SPAWN = (
    "stop = threading.Event()\n"
    "    workers = [threading.Thread(target=stop.wait, args=(0.5,)) for _ in range({count})]\n"
    "    [w.start() for w in workers]\n"
    "    stop.wait(0.2)\n"
    "    stop.set()\n"
    "    [w.join() for w in workers]"
)


def test_threads_beyond_ctx_cpus(tmp_path: Path, sandbox: object) -> None:
    """An op that starts many threads of its own exceeds ctx.cpus; one that uses ctx.map does not."""
    many = contract._cpus() + 6
    bad = _plugin(tmp_path, "badthreads", THREADS.format(stem="badthreads", cost="fast", body=SPAWN.format(count=many)))
    assert ("run", "cpus") in _checks(_kit(bad, "run"))
    body = "ctx.map(abs, [-1, -2, -3])"
    good = _plugin(tmp_path, "goodthreads", THREADS.format(stem="goodthreads", cost="fast", body=body))
    assert _kit(good, "run").ok


@pytest.mark.parametrize("cost", ["fast", "heavy"])
def test_threads_are_compared_with_the_calls_ctx_cpus(tmp_path: Path, sandbox: object, cost: str) -> None:
    """The limit is the call's own len(ctx.cpus) + 1 (a heavy op's leased slot, a fast op running as in a pool
    worker on one slot), not every CPU of the machine: len(ctx.cpus) + 2 threads fail, len(ctx.cpus) threads pass,
    and the problem names the same count the op saw."""
    over = SPAWN.format(count="len(ctx.cpus) + 2")
    stem = f"overthreads{cost}"
    report = _kit(_plugin(tmp_path, stem, THREADS.format(stem=stem, cost=cost, body=over)), "run")
    problems = [p for p in report.failures if (p.area, p.check) == ("run", "cpus")]
    assert problems, [p.line() for p in report.problems]
    seen = contract.spec_of(f"x.{stem}.op")
    record = contract.run_example(seen, {}, workspace=tmp_path / "kitws")
    assert record.env is not None and record.env.ok
    assert record.cpus == record.env.data["cpus"] and f"len(ctx.cpus) = {record.cpus};" in problems[0].msg
    assert record.cpus <= contract._cpus()
    stem = f"fitthreads{cost}"
    fit = SPAWN.format(count="len(ctx.cpus)")
    assert _kit(_plugin(tmp_path, stem, THREADS.format(stem=stem, cost=cost, body=fit)), "run").ok


def test_schema_and_signature_budgets(tmp_path: Path, sandbox: object, monkeypatch: pytest.MonkeyPatch) -> None:
    """Twelve long parameter names (33 characters each with their default) would make a signature line of several
    hundred characters. The core's sig_line elides trailing parameters until the line fits 40 tokens (section 9;
    render.estimate_tokens = ceil(bytes / 3.5), so at most 140 characters), which is also under the 160 characters
    of 7.6: the kit finds no sig_line problem (core issue impl-plugins/CI-2, fixed in the core). The kit's budget
    check still reports a line over 40 tokens from elsewhere as a warn-level problem: 150 characters are
    ceil(150 / 3.5) = 43 tokens. Two short parameters stay within both budgets."""
    from cad_for_ai.core import schema
    from cad_for_ai.core.render import estimate_tokens

    names = [f"a_very_long_parameter_name_{i}_mm" for i in range(12)]

    def source(stem: str, params: list[str]) -> str:
        return "\n".join(
            [
                (
                    f'@op("x.{stem}.op", version="0.1.0", returns={{"v_mm": Metric("mm", "a length")}}, '
                    'examples=[{"params": {}}])'
                ),
                "def run_op(" + ", ".join(f"{n}: PosLength = 1" for n in params) + ") -> dict:",
                '    """A kit test op.',
                "",
                "    Args:",
                *[f"        {n}: a length." for n in params],
                '    """',
                '    return {"v_mm": 1.0}',
            ]
        )

    path = tmp_path / "badsig.py"
    path.write_text(HEADER + "\n" + source("badsig", names) + "\n", encoding="utf-8")
    report = _kit(path, "schema")
    assert not [p for p in report.problems if (p.area, p.check) == ("schema", "sig_line")]
    spec = contract.spec_of("x.badsig.op")
    line = schema.sig_line(spec)
    assert line.startswith("x.badsig.op(") and "..." in line
    assert len(line) < 160 and estimate_tokens(line) <= 40
    monkeypatch.setattr(schema, "sig_line", lambda spec: "x" * 150)  # a line the generator did not shorten
    sig = [p for p in contract.check_schema(spec) if p.check == "sig_line"]
    assert len(sig) == 1 and sig[0].sev == "warn" and "43 tokens" in sig[0].msg
    monkeypatch.undo()
    good = tmp_path / "goodsig.py"
    good.write_text(HEADER + "\n" + source("goodsig", ["a_mm", "b_mm"]) + "\n", encoding="utf-8")
    assert not [p for p in _kit(good, "schema").problems if p.check == "sig_line"]


def test_namespace_must_match_the_plugin_file(tmp_path: Path, sandbox: object) -> None:
    """An op x.other.op in the plugin file wrongns.py is a namespace problem (plugins own x.<file stem>.*)."""
    path = _plugin(
        tmp_path,
        "wrongns",
        """
        @op("x.other.op", version="0.1.0", returns={"v_mm": Metric("mm", "a length")}, examples=[{"params": {}}])
        def run_op() -> dict:
            \"\"\"A kit test op.\"\"\"
            return {"v_mm": 1.0}
        """,
    )
    assert ("spec", "namespace") in _checks(_kit(path, "spec"))


def test_validated_by_ids_must_exist(tmp_path: Path) -> None:
    """In repository mode a validated_by id names an existing test file and function."""
    from cad_for_ai.core.op import Metric, build_spec

    def demo(x_mm: PosLength = 1.0) -> dict:
        """A demo.

        Args:
            x_mm: size.
        """
        return {"v_mm": x_mm}

    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_demo.py").write_text("def test_there() -> None:\n    pass\n", encoding="utf-8")
    spec = build_spec(
        demo,
        "x.kitvb.demo",
        version="0.1.0",
        returns={"v_mm": Metric("mm", "length")},
        validated_by=("tests/test_demo.py::test_there", "tests/test_demo.py::test_missing", "tests/nope.py::t"),
        check_docs=False,
    )
    msgs = [p.msg for p in contract._validated_by_problems(spec, tmp_path)]
    assert len(msgs) == 2 and "test_missing" in msgs[0] and "nope.py" in msgs[1]


def test_rules_pack(tmp_path: Path) -> None:
    """A rule pack with an unknown op, a duplicate id and an assertion that does not compile is reported; the
    repaired pack (measure.volume stubbed as a registered op) passes."""
    bad = {
        "rules": "shop",
        "version": "1.0.0",
        "checks": [
            {"id": "a", "op": "kit.no_such_op", "assert": "x <= 1"},
            {"id": "a", "op": "measure.volume", "assert": "volume_mm3 <= (", "sev": "fail"},
        ],
    }
    path = tmp_path / "shop.json"
    path.write_text(json.dumps(bad), encoding="utf-8")
    with stub_op("measure.volume", returns={"volume_mm3": 1.0}):
        msgs = [p.msg for p in contract.check_rules_pack(path)]
        assert any("kit.no_such_op" in m for m in msgs)
        assert any("unique" in m for m in msgs)
        assert any("does not compile" in m for m in msgs)
        good = {
            "rules": "shop",
            "version": "1.0.0",
            "checks": [{"id": "vol", "op": "measure.volume", "assert": "volume_mm3 <= 1e6", "sev": "warn"}],
        }
        path.write_text(json.dumps(good), encoding="utf-8")
        assert contract.check_rules_pack(path) == []


def test_rules_pack_reports_everything_at_once(tmp_path: Path) -> None:
    """One pass finds the shape problem (sev "fatal"), the version, the duplicate id, the unknown op, the assertion
    that does not compile and a misspelled metric (volum_mm3: measure.volume returns volume_mm3); each check's
    problems name it as `<file>#<id>`, and data.<name> paths are checked like bare names."""
    pack = {
        "rules": "shop",
        "version": "0.1",
        "checks": [
            {"id": "big", "op": "measure.volume", "assert": "volum_mm3 <= 1000000", "sev": "fatal"},
            {"id": "big", "op": "kit.no_such_op", "assert": "x <= 1"},
            {"id": "bad", "op": "measure.volume", "assert": "volume_mm3 <= ("},
            {"id": "path", "op": "measure.volume", "assert": ["data.volume_mm3 <= 1", "data.bodys == 1"]},
            {"id": "ok", "op": "measure.volume", "assert": "ok and volume_mm3 <= 1e6 and abs(bodies) == 1"},
        ],
    }
    path = tmp_path / "shop.json"
    path.write_text(json.dumps(pack), encoding="utf-8")
    with stub_op("measure.volume", returns={"volume_mm3": 1.0, "bodies": 1}):
        found = contract.check_rules_pack(path)
    lines = [f"{p.target}: {p.msg}" for p in found]
    assert any("sev" in line for line in lines), lines
    assert any("semver" in line for line in lines)
    assert any(line.startswith("shop.json#big: id 'big' must be unique") for line in lines)
    assert any(line.startswith("shop.json#big: op 'kit.no_such_op'") for line in lines)
    assert any(line.startswith("shop.json#bad: assert does not compile") for line in lines)
    assert (
        "shop.json#big: assert reads volum_mm3, which measure.volume does not return; did you mean volume_mm3?" in lines
    )
    assert any(line.startswith("shop.json#path: assert reads bodys") for line in lines)
    assert not [line for line in lines if line.startswith("shop.json#ok")]
    assert contract.assert_names(compile_expr("ok and steps.a.data.x > 1 and data.v_mm < max(w_mm, pi)")) == {
        "v_mm",
        "w_mm",
    }


def test_layering_flags_a_cross_area_lib_import(tmp_path: Path) -> None:
    """lib/alpha importing cad_for_ai.lib.beta (or cad_for_ai.ops) breaks the layering rule; core, kernel, types,
    its own area and relative imports within it do not."""
    lib = tmp_path / "lib"
    (lib / "alpha").mkdir(parents=True)
    (lib / "beta").mkdir()
    (lib / "alpha" / "__init__.py").write_text("", encoding="utf-8")
    (lib / "alpha" / "ok.py").write_text(
        "from cad_for_ai.core.errors import CadError\nfrom cad_for_ai.kernel import guards\n"
        "from cad_for_ai.types import Length\nfrom cad_for_ai.lib.alpha import util\nfrom . import util as u2\n",
        encoding="utf-8",
    )
    (lib / "alpha" / "bad.py").write_text(
        "def f():\n    from cad_for_ai.lib.beta import thing\n    import cad_for_ai.ops.measure.mass\n"
        "from ..beta import other\n",
        encoding="utf-8",
    )
    found = contract.check_layering(lib)
    targets = sorted(p.target for p in found)
    assert targets == ["lib/alpha/bad.py:2", "lib/alpha/bad.py:3", "lib/alpha/bad.py:4"]
    assert all(p.check == "cross_area_import" for p in found)


def test_package_of_matches_owns_globs() -> None:
    """Ownership globs of work_packages.json: exact files, * within one directory, ** across directories."""
    packages = [
        {"id": "WP-a", "owns": ["src/x/a.py", "src/x/planned/*.py", "tests/unit/a/**"]},
        {"id": "WP-b", "owns": ["src/x/b/**", "docs/*.md"]},
    ]
    assert contract.package_of("src/x/a.py", packages) == "WP-a"
    assert contract.package_of("src/x/planned/cam.py", packages) == "WP-a"
    assert contract.package_of("src/x/planned/deep/cam.py", packages) is None
    assert contract.package_of("tests/unit/a/sub/test_z.py", packages) == "WP-a"
    assert contract.package_of("src/x/b/c/d.py", packages) == "WP-b"
    assert contract.package_of("docs/b.md", packages) == "WP-b"
    assert contract.package_of("src/x/c.py", packages) is None


def test_resolve_path_and_case_close() -> None:
    """Metric paths with indexes, dotted keys and table rows; relative case tolerances, absolute for zero."""
    data = {
        "freqs_hz": [417.8, 2600.0],
        "best": {"x": 3.0},
        "levels": {"cols": ["ratio", "tris"], "rows": [[1, 20], [0.5, 10]]},
    }
    assert contract.resolve_path(data, "freqs_hz[1]") == 2600.0
    assert contract.resolve_path(data, "data.best.x") == 3.0
    assert contract.resolve_path(data, "levels[1]") == {"ratio": 0.5, "tris": 10}
    assert contract.resolve_path(data, "levels[1].tris") == 10
    assert contract.resolve_path(data, "data.levels[1][1]") == 10
    assert contract.resolve_path(data, "levels[0][0]") == 1
    for path in ("levels[2][0]", "levels[0][2]", "levels[0][-1]", "levels[0][0]extra", "levels[0].[0]"):
        with pytest.raises(KeyError):
            contract.resolve_path(data, path)
    with pytest.raises(KeyError):
        contract.resolve_path(data, "freqs_hz[5]")
    assert contract.case_close(10.0, 10, 0.0)
    assert contract.case_close(1.0, 0.95, 0.05 / 0.95)
    assert contract.case_close(0.90, 0.95, 0.05 / 0.95)
    assert not contract.case_close(1.000001, 0.95, 0.05 / 0.95)
    assert contract.case_close(5100.0, 5120, 0.01) and not contract.case_close(5000.0, 5120, 0.01)
    assert contract.case_close(5e-7, 0.0, 1e-6) and not contract.case_close(2e-6, 0.0, 1e-6)
    assert contract.case_close("grbl", "grbl", 0.0) and not contract.case_close(float("nan"), 1.0, 0.5)


def test_normalize_envelope_drops_ids_meta_and_volatile_metrics() -> None:
    """Result ids (also inside paths), meta and volatile metrics do not take part in comparisons."""
    env = {
        "ok": True,
        "id": "r:91ab03c4",
        "data": {"a_mm": 1, "stamp": "x"},
        "files": {"out": ".cadforai/out/r-91ab03c4-areas.json"},
        "more": ["data.stamp", "data.a_mm"],
        "meta": {"v": 1},
    }
    out = contract.normalize_envelope(env, volatile=["stamp"])
    assert out == {
        "ok": True,
        "data": {"a_mm": 1},
        "files": {"out": ".cadforai/out/r-<id>-areas.json"},
        "more": ["data.a_mm"],
    }


def test_bad_inputs_cover_the_classes_of_section_7_6() -> None:
    """Numbers get wrong type, zero, negative, NaN and wrong units; outlines empty, clockwise, degenerate and NaN
    points; model refs unknown names, unknown fixtures and a non-manifold surface."""
    number = dict(contract.bad_inputs("height_mm", {"type": "number", "x-unit": "mm"}))
    assert {"wrong type", "zero", "negative", "nan", "wrong unit"} <= set(number)
    outline = {"type": "array", "items": {"type": "array", "prefixItems": [{"type": "number"}, {"type": "number"}]}}
    labels = dict(contract.bad_inputs("points_mm", outline))
    assert {"empty", "clockwise outline", "degenerate outline", "nan point"} <= set(labels)
    ref = {"type": "string", "x-ref": {"kinds": ["mesh", "brep"], "entity": False, "many": True}}
    refs = dict(contract.bad_inputs("model", ref))
    assert refs["non-manifold mesh"] == contract.BAD_SURFACE and "unknown model" in refs


def test_repository_areas_are_named_as_skipped(tmp_path: Path, sandbox: object) -> None:
    """carry, golden and layering check the repository, not one target: asked for on a plugin they are listed as
    skipped with where they run, and an unknown area is a ValueError."""
    path = _plugin(
        tmp_path,
        "areas",
        """
        @op("x.areas.op", version="0.1.0", returns={"v_mm": Metric("mm", "a length")}, examples=[{"params": {}}])
        def run_op() -> dict:
            \"\"\"A kit test op.\"\"\"
            return {"v_mm": 1.0}
        """,
    )
    report = _kit(path, "spec", "golden", "carry", "layering")
    assert report.ok
    assert sorted(line.split(":")[0] for line in report.skipped) == ["carry", "golden", "layering"]
    with pytest.raises(ValueError):
        _kit(path, "nonsense")
