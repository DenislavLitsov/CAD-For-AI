"""Scaffolds (section 7.7): every --kind passes `cadforai plugin test` unchanged, the loader skips the scaffold's
test_*.py, --implements pre-fills the interface's acceptance cases, --package writes a distribution that builds
and installs, and `plugin pack` turns a workspace plugin into one."""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import ModelRef, SolidIn
from cad_for_ai.plugins import loader, scaffold
from cad_for_ai.plugins.contract import run_kit, spec_of
from cad_for_ai.testing import stub_op
from cad_for_ai.testing.contract import plugin_sandbox

PY_KINDS = ("calc", "measure", "check", "build", "format", "tool")


def _cli(capfd: pytest.CaptureFixture[str], *argv: str) -> tuple[int, dict[str, Any]]:
    """Run the cadforai CLI in-process and parse its one JSON line from the captured file descriptor 1."""
    from cad_for_ai.cli.main import main

    capfd.readouterr()
    code = main(list(argv))
    lines = capfd.readouterr().out.strip().splitlines()
    return code, json.loads(lines[-1]) if lines else {}


@pytest.mark.parametrize("kind", PY_KINDS)
def test_each_kind_passes_plugin_test_unchanged(kind: str, tmp_path: Path, capfd: pytest.CaptureFixture[str]) -> None:
    """`cadforai plugin new x.k<kind> --kind <kind>` then `cadforai plugin test`: the contract kit and the
    generated tests (run with pytest in a fresh interpreter) pass without any edit."""
    with plugin_sandbox(tmp_path):
        code, out = _cli(capfd, "plugin", "new", f"x.k{kind}", "--kind", kind, "--dir", str(tmp_path))
        assert code == 0 and out["ok"], out
        plugin = tmp_path / "cadforai_plugins" / f"k{kind}.py"
        assert plugin.is_file() and (tmp_path / "cadforai_plugins" / f"test_k{kind}.py").is_file()
        code, report = _cli(capfd, "plugin", "test", str(plugin), "--max-examples", "5", "--ws", str(tmp_path))
    assert code == 0, report
    assert report["ok"] and report["tests"]["exit"] == 0, report
    if kind != "format":
        assert report["ops"] == [f"x.k{kind}.{scaffold._DEFAULT_OP[kind]}"]


def test_tool_kind_writes_its_data_file(tmp_path: Path) -> None:
    """--kind tool writes the adapter module, its test and the data file of exit codes and quirks."""
    files = scaffold.new_plugin("x.mytool", kind="tool", dest=tmp_path)
    names = sorted(p.name for p in files)
    assert names == ["mytool.py", "mytool_tool.json", "test_mytool.py"]
    data = json.loads((tmp_path / "cadforai_plugins" / "mytool_tool.json").read_text(encoding="utf-8"))
    assert set(data["exit_codes"]) == {"1", "2"} and "source" in data


def test_rules_kind_passes_plugin_test(tmp_path: Path, capfd: pytest.CaptureFixture[str]) -> None:
    """--kind rules writes cadforai_profiles/rules/<name>.json; plugin test checks its shape, its ops (here the
    measure ops are stubbed) and its assertions."""
    files = scaffold.new_plugin("x.shop", kind="rules", dest=tmp_path)
    assert [p.relative_to(tmp_path).as_posix() for p in files] == ["cadforai_profiles/rules/shop.json"]
    with stub_op("measure.bbox", returns={"size_mm": [1, 2, 3]}), stub_op("measure.volume", returns={"volume_mm3": 1}):
        code, report = _cli(capfd, "plugin", "test", str(files[0]), "--ws", str(tmp_path))
    assert code == 0 and report["ok"], report


def _fake_composite_loader(path: Path) -> Any:
    """A minimal composite-op loader standing in for the pipeline package's (sequential steps through ctx.call)."""
    from cad_for_ai.core.op import Metric, build_spec

    data = json.loads(path.read_text(encoding="utf-8"))
    header, steps, returns = data["op"], data["steps"], data["returns"]

    def composite(ctx: Ctx, model: ModelRef) -> dict:
        found = {}
        for sid, step in steps.items():
            params = {k: (model if v == "$inputs.model" else v) for k, v in step["with"].items()}
            found[sid] = ctx.call(step["op"], **params)
        out = {}
        for key, ret in returns.items():
            sid, _, metric = ret["from"][1:].partition(".data.")
            out[key] = found[sid].data[metric]
        return out

    composite.__doc__ = f"{header['summary']}.\n\n    Args:\n        model: the part.\n"
    return build_spec(
        composite,
        header["name"],
        version=header["version"],
        returns={k: Metric(v["unit"], f"{k} of the part") for k, v in returns.items()},
        origin=f"composite:{path.name}#00000000",
        digest="0" * 64,
        module="kit_test_composite",
        examples=[{"params": {"model": "fixture:box:x_mm=10,y_mm=20,z_mm=30"}}],
    )


@contextlib.contextmanager
def _composite_loader() -> Iterator[None]:
    """The pipeline package's loader when it is registered, else the stand-in above (removed afterwards)."""
    from cad_for_ai.core.extensions import forget_extension, register_op_loader
    from cad_for_ai.core.registry import active

    if active().extension("op_loader", "*.cadforai.json") is not None:
        yield
        return
    register_op_loader("*.cadforai.json", _fake_composite_loader)
    try:
        yield
    finally:
        forget_extension("op_loader", "*.cadforai.json")


def test_composite_kind_passes_the_kit(tmp_path: Path) -> None:
    """--kind composite writes cadforai_plugins/<name>.cadforai.json and its test; with a composite-op loader
    registered and measure.volume / measure.bbox stubbed, the op registers and passes the kit (10 x 20 x 30 box:
    volume 6000 mm3)."""
    files = scaffold.new_plugin("x.combo", kind="composite", dest=tmp_path)
    assert sorted(p.name for p in files) == ["combo.cadforai.json", "test_combo.py"]
    with (
        plugin_sandbox(tmp_path),
        _composite_loader(),
        stub_op("measure.volume", returns={"volume_mm3": 6000.0}),
        stub_op("measure.bbox", returns={"size_mm": [10.0, 20.0, 30.0]}),
    ):
        report = run_kit(files[0], areas=["spec", "run"], workspace=tmp_path / "ws")
    assert report.ops == ["x.combo.summary"]
    assert report.ok, [p.line() for p in report.problems]


def test_loader_skips_the_scaffold_test_files(tmp_path: Path) -> None:
    """Loading the workspace plugin directory loads belt.py, never test_belt.py."""
    scaffold.new_plugin("x.belt.length", kind="calc", dest=tmp_path)
    with plugin_sandbox(tmp_path):
        records = loader.load_plugins(workspace=tmp_path)
        files = [r.origin for r in records if r.origin.startswith("file:")]
    assert len(files) == 1 and "belt.py" in files[0] and "test_belt" not in files[0]


@contextlib.contextmanager
def _fe_modal() -> Iterator[None]:
    """fe.modal as section 7.4 declares it: the real one once WP-fe's planned.py is merged, else a stand-in in the
    sandbox registry (its acceptance entry is removed afterwards)."""
    from cad_for_ai.core import op as op_module

    try:
        spec_of("fe.modal")
        yield
        return
    except CadError:
        pass
    from cad_for_ai.core.op import Case, Metric, interface

    saved = op_module._ACCEPTANCE.get("fe.modal")

    def modal(ctx: Ctx, model: SolidIn, material: str, fixtures: list[str], n: int = 6) -> Result:
        """Natural frequencies and mode shapes of a fixed solid.

        Args:
            model: solid to analyse.
            material: material profile (e_mpa, poisson_ratio, density_g_cm3).
            fixtures: faces held fixed.
            n: number of modes.
        """
        raise NotImplementedError

    case = Case(
        params={
            "model": "fixture:box:x_mm=100,y_mm=10,z_mm=5",
            "material": "material:steel_generic",
            "fixtures": ["faces(min=x)"],
            "n": 1,
        },
        expect={"freqs_hz[0]": (417.8, 0.03)},
        derivation="1.875^2/(2 pi) sqrt(E I/(rho A L^4)), E 210 GPa, rho 7.85 g/cm3, I = 10*5^3/12",
    )
    interface(
        "fe.modal",
        version="1.0.0",
        returns={"freqs_hz": Metric("hz", "first n natural frequencies", "list"), "mass_g": Metric("g", "model mass")},
        acceptance=[case],
    )(modal)
    try:
        yield
    finally:
        if saved is None:
            op_module._ACCEPTANCE.pop("fe.modal", None)
        else:
            op_module._ACCEPTANCE["fe.modal"] = saved


def test_implements_fe_modal_prefills_its_acceptance_case(tmp_path: Path) -> None:
    """`plugin new x.myfe --implements fe.modal` writes x.myfe.modal with implements="fe.modal", the interface's
    signature and metrics, and a test holding the case: freqs_hz[0] = 417.8 Hz +- 3 % for a 100 x 10 x 5 steel
    cantilever (1.875^2 / (2 pi) sqrt(E I / (rho A L^4)))."""
    with plugin_sandbox(tmp_path), _fe_modal():
        files = scaffold.new_plugin("x.myfe", implements="fe.modal", dest=tmp_path)
        module = (tmp_path / "cadforai_plugins" / "myfe.py").read_text(encoding="utf-8")
        test = (tmp_path / "cadforai_plugins" / "test_myfe.py").read_text(encoding="utf-8")
        assert sorted(p.name for p in files) == ["myfe.py", "test_myfe.py"]
        assert '"x.myfe.modal"' in module and 'implements="fe.modal"' in module
        assert '"freqs_hz": Metric("hz"' in module and "fixtures: list[str]" in module and "n: int = 6" in module
        assert '"freqs_hz[0]"), 417.8, 0.03)' in test and "fixture:box:x_mm=100,y_mm=10,z_mm=5" in test
        assert "1.875^2/(2 pi)" in test
        record = loader.load_file(tmp_path / "cadforai_plugins" / "myfe.py")
        assert record.status == "ok", record.error
        provider = spec_of("x.myfe.modal")
        assert provider.implements == "fe.modal"
        assert set(spec_of("fe.modal").params_schema["properties"]) <= set(provider.params_schema["properties"])


@pytest.mark.usefixtures("reserved_cam")
def test_the_scaffold_command_of_e_not_implemented_works(tmp_path: Path, capfd: pytest.CaptureFixture[str]) -> None:
    """The fix of a planned op's E_NOT_IMPLEMENTED is a command that runs once <you> is replaced: cam.contour."""
    from cad_for_ai.core.execute import execute

    env = execute("cam.contour", {"model": "fixture:cube", "tool": "tool:endmill_6", "depth_mm": 1})
    assert env.error is not None and env.error.code == "E_NOT_IMPLEMENTED"
    command = env.error.fix.split(";")[0]
    assert command == "cadforai plugin new x.<you> --implements cam.contour"
    argv = command.replace("<you>", "myshop").split()[1:]
    with plugin_sandbox(tmp_path, include=["cam.contour"]):
        code, out = _cli(capfd, *argv, "--dir", str(tmp_path))
    assert code == 0 and "cadforai_plugins/myshop.py" in out["files"]
    source = (tmp_path / "cadforai_plugins" / "myshop.py").read_text(encoding="utf-8")
    assert '"x.myshop.contour"' in source and 'implements="cam.contour"' in source


@pytest.mark.parametrize(
    ("name", "kind", "implements", "expected"),
    [
        ("x.belt.length", "calc", None, ("belt", "length")),
        ("x.belt", "calc", None, ("belt", "calc")),
        ("belt", "tool", None, ("belt", "run")),
        ("x.shop", "rules", None, ("shop", "")),
        ("x.myfe", "calc", "fe.modal", ("myfe", "modal")),
        ("belt.width", "measure", None, ("belt", "width")),
    ],
)
def test_parse_name(name: str, kind: str, implements: str | None, expected: tuple[str, str]) -> None:
    """NAME forms: x.<plugin>.<op>, x.<plugin>, <plugin>.<op> and <plugin>; the op defaults to the interface's
    op name or the kind's default."""
    pn = scaffold.parse_name(name, kind=kind, implements=implements)
    assert (pn.plugin, pn.op) == expected


@pytest.mark.parametrize("name", ["x.<you>", "x.Belt.length", "x.a.b.c", "x.class.op", "x.coretest.op", ""])
def test_bad_names(name: str) -> None:
    """Placeholders, capitals, too many segments, Python keywords and the core's reserved plugin name fail."""
    with pytest.raises(CadError) as info:
        scaffold.parse_name(name)
    assert info.value.code == "E_PARAM_TYPE" and info.value.param == "name"


def test_existing_files_are_kept_without_force(tmp_path: Path) -> None:
    """A second scaffold of the same plugin raises E_SCAFFOLD_EXISTS (exit 2) and changes nothing; --force
    overwrites."""
    first = scaffold.new_plugin("x.belt.length", dest=tmp_path)
    first[0].write_text("# edited\n", encoding="utf-8")
    with pytest.raises(CadError) as info:
        scaffold.new_plugin("x.belt.length", dest=tmp_path)
    assert info.value.code == "E_SCAFFOLD_EXISTS"
    from cad_for_ai.core.errors import exit_for

    assert exit_for("E_SCAFFOLD_EXISTS") == 2
    assert first[0].read_text(encoding="utf-8") == "# edited\n"
    scaffold.new_plugin("x.belt.length", dest=tmp_path, force=True)
    assert "x.belt.length" in first[0].read_text(encoding="utf-8")


def test_package_layout(tmp_path: Path) -> None:
    """--package writes pyproject (entry point, MIT licence, cad-for-ai>=0.1,<2, the [test] extra of
    cad-for-ai[plugin-dev], SEO keywords), the Plugin object, the op module, its test, a three-OS CI workflow,
    AGENTS.md, README.md and LICENSE."""
    files = scaffold.new_plugin("x.belt.length", kind="calc", package=True, dest=tmp_path)
    root = tmp_path / "cadforai-belt"
    rel = sorted(p.relative_to(root).as_posix() for p in files)
    assert rel == [
        ".github/workflows/ci.yml",
        "AGENTS.md",
        "LICENSE",
        "README.md",
        "pyproject.toml",
        "src/cadforai_belt/__init__.py",
        "src/cadforai_belt/belt.py",
        "tests/test_belt.py",
    ]
    pyproject = (root / "pyproject.toml").read_text(encoding="utf-8")
    assert '[project.entry-points."cad_for_ai.plugins"]' in pyproject and 'belt = "cadforai_belt:plugin"' in pyproject
    assert 'license = "MIT"' in pyproject and '"cad-for-ai>=0.1,<2"' in pyproject
    assert 'test = ["cad-for-ai[plugin-dev]"]' in pyproject and '"cadforai-plugin"' in pyproject
    init = (root / "src" / "cadforai_belt" / "__init__.py").read_text(encoding="utf-8")
    assert 'modules=("cadforai_belt.belt",)' in init and 'domains=("Analytic calculators",)' in init
    ci = (root / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "ubuntu-latest, windows-latest, macos-latest" in ci and "${{ matrix.os }}" in ci
    assert (root / "LICENSE").read_text(encoding="utf-8").startswith("MIT License")
    for text in (pyproject, init, ci, (root / "AGENTS.md").read_text(encoding="utf-8")):
        assert text.isascii()


def test_pack_turns_a_workspace_plugin_into_a_package(tmp_path: Path) -> None:
    """`plugin pack cadforai_plugins/belt.py` copies the module and its test unchanged into cadforai-belt/."""
    scaffold.new_plugin("x.belt.length", kind="calc", dest=tmp_path / "ws")
    src = tmp_path / "ws" / "cadforai_plugins" / "belt.py"
    files = scaffold.pack(src, dest=tmp_path / "out")
    root = tmp_path / "out" / "cadforai-belt"
    assert (root / "src" / "cadforai_belt" / "belt.py").read_text(encoding="utf-8") == src.read_text(encoding="utf-8")
    assert (root / "tests" / "test_belt.py").is_file() and root / "pyproject.toml" in files
    with pytest.raises(CadError):
        scaffold.pack(tmp_path / "ws" / "nope.py", dest=tmp_path / "out")
    readme = (root / "README.md").read_text(encoding="utf-8")
    assert "Ops: `x.belt.length`." in readme and "cadforai describe x.belt.length" in readme
    assert "cadforai x.belt.length k=v" in readme and 'cad.call("x.belt.length", ...)' in readme
    assert "x.belt k=v" not in readme and "describe x.belt\n" not in readme
    pyproject = (root / "pyproject.toml").read_text(encoding="utf-8")
    assert '"pack"' not in pyproject and '"analytic calculators"' in pyproject
    init = (root / "src" / "cadforai_belt" / "__init__.py").read_text(encoding="utf-8")
    assert "Generated by `cadforai plugin pack`" in init


@pytest.mark.usefixtures("reserved_cam")
def test_package_of_a_provider_names_its_contract(tmp_path: Path) -> None:
    """`plugin new x.facer --implements cam.face --package`: the keywords and description name the reserved
    contract, and README and AGENTS.md show the provider op x.facer.face."""
    with plugin_sandbox(tmp_path, include=["cam.face"]):
        scaffold.new_plugin("x.facer", implements="cam.face", package=True, dest=tmp_path)
    root = tmp_path / "cadforai-facer"
    pyproject = (root / "pyproject.toml").read_text(encoding="utf-8")
    assert '"cam.face"' in pyproject and "A provider of the reserved contract cam.face." in pyproject
    assert '"implements"' not in pyproject
    readme = (root / "README.md").read_text(encoding="utf-8")
    assert "cadforai describe x.facer.face" in readme
    agents = (root / "AGENTS.md").read_text(encoding="utf-8")
    assert "`x.facer.face` implements the reserved contract `cam.face`" in agents


@pytest.mark.usefixtures("reserved_cam")
def test_provider_stubs_say_how_to_open_and_write_files(tmp_path: Path) -> None:
    """A provider of a contract with a FileIn parameter (cam.read) is told to open it with
    ctx.workspace.file_path (pytest runs the plugin's tests from cadforai_plugins/, so Path(path) would miss the
    case file in the workspace root); one with a FileOut (cam.post) to write at ctx.workspace.path_in."""
    with plugin_sandbox(tmp_path, include=["cam.read", "cam.post"]):
        scaffold.new_plugin("x.myread", implements="cam.read", dest=tmp_path)
        scaffold.new_plugin("x.mypost", implements="cam.post", dest=tmp_path)
    reader = (tmp_path / "cadforai_plugins" / "myread.py").read_text(encoding="utf-8")
    assert "open it with ctx.workspace.file_path(path)" in reader
    poster = (tmp_path / "cadforai_plugins" / "mypost.py").read_text(encoding="utf-8")
    assert "write it at ctx.workspace.path_in(path)" in poster
    hints = [line for line in (reader + poster).splitlines() if line.lstrip().startswith("# ")]
    assert len(hints) == 3 and all(len(line) <= 120 for line in hints)


def _user_uv_cache() -> Path | None:
    """The user's uv cache (tests/conftest.py redirects LOCALAPPDATA and XDG_CACHE_HOME per test)."""
    if os.environ.get("UV_CACHE_DIR"):
        return Path(os.environ["UV_CACHE_DIR"])
    if sys.platform == "win32" and os.environ.get("USERPROFILE"):
        candidate = Path(os.environ["USERPROFILE"]) / "AppData" / "Local" / "uv" / "cache"
    elif sys.platform == "darwin":
        candidate = Path(os.path.expanduser("~")) / "Library" / "Caches" / "uv"
    else:
        candidate = Path(os.path.expanduser("~")) / ".cache" / "uv"
    return candidate if candidate.is_dir() else None


def _temp_venv(root: Path) -> Path:
    """A fresh virtual environment (stdlib venv, no pip) that sees this environment's packages through a .pth file
    running site.addsitedir, so cad-for-ai and its dependencies need no download; returns its interpreter."""
    import sysconfig
    import venv

    venv.EnvBuilder(with_pip=False).create(root)
    python = root / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    found = subprocess.run(
        [str(python), "-c", "import sysconfig; print(sysconfig.get_paths()['purelib'])"],
        capture_output=True,
        timeout=120,
        check=True,
    )
    purelib = Path(found.stdout.decode("utf-8").strip())
    here = sysconfig.get_paths()["purelib"]
    (purelib / "cadforai_host_env.pth").write_text(f"import site; site.addsitedir({here!r})\n", encoding="utf-8")
    return python


@pytest.mark.slow
def test_package_builds_and_installs(tmp_path: Path) -> None:
    """--package builds into a wheel and installs into a temporary venv (uv pip install --python): the entry point
    is found there, x.belt.length is callable (hypotenuse of 3 and 4 = 5 mm) and plugin test passes."""
    uv = shutil.which("uv")
    if uv is None:
        pytest.skip("uv is not installed")
    scaffold.new_plugin("x.belt.length", kind="calc", package=True, dest=tmp_path)
    python = _temp_venv(tmp_path / "venv")
    args = [uv, "pip", "install", "--python", str(python), "--no-deps", str(tmp_path / "cadforai-belt")]
    uv_env = dict(os.environ)
    if not os.environ.get("CI"):  # local runs build offline from the user's uv cache; CI may download hatchling
        args.insert(3, "--offline")
        cache = _user_uv_cache()
        if cache is not None:
            uv_env["UV_CACHE_DIR"] = str(cache)
    done = subprocess.run(args, capture_output=True, timeout=600, check=False, stdin=subprocess.DEVNULL, env=uv_env)
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")[-400:]
    env = dict(os.environ, CADFORAI_WORKSPACE=str(tmp_path / "ws"))
    env.pop("PYTHONPATH", None)
    exe = [str(python), "-m", "cad_for_ai"]
    listed = subprocess.run([*exe, "plugin", "ls"], capture_output=True, env=env, timeout=300, check=False)
    plugins = json.loads(listed.stdout.decode("utf-8").strip().splitlines()[-1])["plugins"]
    assert ("belt", "dist:cadforai-belt==0.1.0", "ok") in [(p["name"], p["origin"], p["status"]) for p in plugins]
    call = subprocess.run(
        [*exe, "x.belt.length", "a_mm=3", "b_mm=4"], capture_output=True, env=env, timeout=300, check=False
    )
    out = json.loads(call.stdout.decode("utf-8").strip().splitlines()[-1])
    assert out["ok"] and out["data"]["hypotenuse_mm"] == 5
    test = subprocess.run(
        [*exe, "plugin", "test", "belt", "--no-tests", "--max-examples", "3"],
        capture_output=True,
        env=env,
        timeout=600,
        check=False,
    )
    assert json.loads(test.stdout.decode("utf-8").strip().splitlines()[-1])["ok"], test.stdout[-500:]


@contextlib.contextmanager
def _lazy_registry(cache: Path, files: list[Path]) -> Iterator[Any]:
    """A registry that imports an op's module only on lookup, as a fresh CLI process does (a warm manifest of
    sample_contracts), with the plugin files `files` loaded into it; the files are forgotten afterwards."""
    from cad_for_ai.core.registry import Registry, use_registry

    Registry(packages=("sample_contracts",), plugins=False, cache_dir=cache).manifest()  # writes the cache
    warm = Registry(packages=("sample_contracts",), plugins=False, cache_dir=cache)
    try:
        with use_registry(warm):
            for path in files:
                status = loader.load_file(path)
                assert status.status == "ok", status.error
            yield warm
    finally:
        for path in files:
            loader.forget_file(path)


def test_two_providers_of_one_interface(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """With two providers of sample.register loaded, calling the interface is E_OP_CONFLICT until config picks one
    (section 7.3), yet the interface itself is still found: a third provider can be scaffolded and a provider's
    spec area passes (spec.implements), also when the interface's module is imported only on lookup."""
    from cad_for_ai.plugins.contract import _implements_problems

    ws = tmp_path / "ws"
    package = tmp_path / "sample_contracts"
    package.mkdir()
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "alignment.py").write_text(
        '''from cad_for_ai.plugin import interface, Case, Metric, PosLength, Result

@interface("sample.register", version="1.0.0", returns={"shift_mm":Metric("mm","alignment displacement")},
           acceptance=[Case({"dx_mm":2.},{"shift_mm":(2.,0.)},"offset without rotation")])
def register(dx_mm:PosLength) -> Result:
    """Report a known offset.

    Args:
        dx_mm: shift along the first axis.
    """
''',
        encoding="utf-8",
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    with _lazy_registry(tmp_path / "cache", []):
        for name in ("x.pone", "x.ptwo"):
            scaffold.new_plugin(name, implements="sample.register", dest=ws)
    files = [ws / "cadforai_plugins" / "pone.py", ws / "cadforai_plugins" / "ptwo.py"]
    with _lazy_registry(tmp_path / "cache", files) as reg:
        assert "sample.register" not in {s.name for s in reg.specs()}
        written = scaffold.new_plugin("x.pthree", implements="sample.register", dest=ws)
        assert [p.name for p in written] == ["pthree.py", "test_pthree.py"]
        with pytest.raises(CadError) as info:
            reg.get("sample.register")
        assert info.value.code == "E_OP_CONFLICT"
    with _lazy_registry(tmp_path / "cache", files) as reg:
        assert "sample.register" not in {s.name for s in reg.specs()}
        assert spec_of("sample.register").stability == "planned"
        assert _implements_problems(spec_of("x.ptwo.register")) == []
