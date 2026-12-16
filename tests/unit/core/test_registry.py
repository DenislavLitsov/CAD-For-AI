"""The registry (section 4.4, acceptance 8.1 "Registry and schema"): BM25 search ranks the fake thickness op first;
a warm manifest lists 200 fake ops in < 0.3 s without importing their modules; in a fresh process a fake reader,
fixture, profile kind and error code are each found by importing only their own module; lookup by name, version,
alias and provider; namespaces and describe. Fake ops live in temporary registries and test-only packages."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Literal

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Metric, op
from cad_for_ai.core.registry import Registry, use_registry
from cad_for_ai.core.render import estimate_tokens
from cad_for_ai.core.types import EntitySel, PosLength, SolidIn


@pytest.fixture
def reg(tmp_path: Path) -> Iterator[Registry]:
    registry = Registry(packages=(), plugins=False, cache_dir=tmp_path / "cache")
    with use_registry(registry):
        yield registry


def _search_ops() -> None:
    @op(
        "measure.fakethick",
        version="1.0.0",
        returns={"min_mm": Metric("mm", "thinnest wall", priority=0)},
        keywords=("wall", "thin"),
        stability="beta",
    )
    def thick(model: SolidIn, limit_mm: PosLength = 0.8, region: EntitySel | None = None) -> dict:
        """Measure local wall thickness and list the thinnest places.

        Args:
            model: solid to measure.
            limit_mm: walls thinner than this are reported.
            region: where to look.
        """
        return {"min_mm": 1.0}

    @op("measure.fakegap", version="1.0.0", returns={"gap_mm": Metric("mm", "gap")}, keywords=("clearance",))
    def gap(model: SolidIn) -> dict:
        """Measure the smallest gap between two parts.

        Args:
            model: the assembly.
        """
        return {"gap_mm": 1.0}

    @op("check.fakefdm", version="1.0.0", returns={"islands": Metric("count", "islands")}, keywords=("printing",))
    def fdm(model: SolidIn) -> dict:
        """Check FDM printability: islands, overhangs and walls.

        Args:
            model: the part.
        """
        return {"islands": 0}

    @op("calc.fakebeam", version="1.0.0", returns={"stress_mpa": Metric("mpa", "stress")}, aliases=("calc.fakegirder",))
    def beam(length_mm: PosLength = 100.0) -> dict:
        """Bending stress of a beam.

        Args:
            length_mm: span.
        """
        return {"stress_mpa": 1.0}


def test_find_ranks_the_thickness_op_first(reg: Registry) -> None:
    _search_ops()
    found = reg.find("wall thickness")
    assert found[0].name == "measure.fakethick"
    assert [e.name for e in reg.find("bending stress")][:1] == ["calc.fakebeam"]
    assert [e.name for e in reg.find("", namespace="measure")] == ["measure.fakegap", "measure.fakethick"]
    assert reg.find("nothing matches this") == []
    entry = found[0]
    assert entry.sig == "measure.fakethick(model, limit_mm=0.8, region=None) -> min_mm [beta]"
    assert estimate_tokens(entry.sig) <= 40


def test_get_by_version_alias_and_unknown(reg: Registry) -> None:
    _search_ops()
    assert reg.get("calc.fakebeam@1").name == "calc.fakebeam"
    assert reg.get("calc.fakegirder").name == "calc.fakebeam"
    with pytest.raises(CadError) as info:
        reg.get("calc.fakebeem")
    assert info.value.code == "E_OP_UNKNOWN"
    assert info.value.did_you_mean[0] == "calc.fakebeam"
    with pytest.raises(CadError) as info:
        reg.get("calc.fakebeam@2")
    assert info.value.code == "E_OP_VERSION"


def test_namespaces_and_describe(reg: Registry) -> None:
    _search_ops()
    rows = {row.namespace: row for row in reg.namespaces()}
    assert rows["measure"].ops == 2
    assert rows["measure"].domain == "Measurement"
    assert rows["cam"].status == "planned"
    text = reg.describe("measure.fakethick").text()
    lines = text.splitlines()
    assert lines[0] == "measure.fakethick@1.0.0 beta - Measure local wall thickness and list the thinnest places."
    assert any(line.split()[:3] == ["limit_mm", "float", "mm"] and "= 0.8" in line for line in lines)
    assert any(line.startswith("returns  min_mm") for line in lines)
    assert estimate_tokens(text) <= 350


def _write_fake_ops(root: Path, package: str, modules: int, per_module: int) -> None:
    pkg = root / package
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    for m in range(modules):
        lines = [
            "from __future__ import annotations",
            "",
            "from cad_for_ai.core.op import Metric, op",
            "from cad_for_ai.core.types import PosLength",
            "",
        ]
        for k in range(per_module):
            lines += [
                "",
                f'@op("calc.fake{m}x{k}", version="1.0.0", returns={{"x_mm": Metric("mm", "x")}}, keywords=("fake",))',
                f"def op_{k}(size_mm: PosLength = 1.0) -> dict:",
                '    """A fake op of the warm-manifest test.',
                "",
                "    Args:",
                "        size_mm: a size.",
                '    """',
                '    return {"x_mm": size_mm}',
                "",
            ]
        (pkg / f"mod{m}.py").write_text("\n".join(lines), encoding="utf-8")


def _python(code: str, root: Path) -> dict[str, Any]:
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([str(root), env.get("PYTHONPATH", "")]).rstrip(os.pathsep)
    proc = subprocess.run(
        [sys.executable, "-c", textwrap.dedent(code)],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr[-3000:]
    return json.loads(proc.stdout.strip().splitlines()[-1])


def test_warm_manifest_lists_200_fake_ops_quickly_without_importing_them(tmp_path: Path) -> None:
    package = f"fakeops_{uuid.uuid4().hex[:8]}"
    _write_fake_ops(tmp_path, package, modules=20, per_module=10)
    cache = (tmp_path / "cache").as_posix()
    cold = _python(
        f"""
        import json
        from cad_for_ai.core.registry import Registry
        reg = Registry(packages=({package!r},), cache_dir={cache!r})
        print(json.dumps({{"n": len(reg.manifest()), "path": reg.cache_path().as_posix()}}))
        """,
        tmp_path,
    )
    assert cold["n"] == 200
    assert Path(cold["path"]).is_file()
    timings = []
    for _ in range(3):  # best of 3 (shared CI machines)
        warm = _python(
            f"""
            import json, sys, time
            from cad_for_ai.core.registry import Registry
            t0 = time.perf_counter()
            reg = Registry(packages=({package!r},), cache_dir={cache!r})
            entries = reg.manifest()
            dt = time.perf_counter() - t0
            loaded = sorted(m for m in sys.modules if m.startswith({package!r} + "."))
            names = sorted(e.name for e in entries.values())
            print(json.dumps({{"n": len(entries), "s": dt, "loaded": loaded, "first": names[0]}}))
            """,
            tmp_path,
        )
        assert warm["n"] == 200
        assert warm["loaded"] == []
        assert warm["first"] == "calc.fake0x0"
        timings.append(warm["s"])
    assert min(timings) < 0.3, timings


def test_geometry_descriptions_stay_light_and_fixtures_are_still_discoverable(tmp_path: Path) -> None:
    """Every built-in description, including reserved signatures, works before loading geometry."""
    setup = """
        import json, sys
        from pathlib import Path
        from cad_for_ai.core.registry import Registry, use_registry

        reg = Registry(plugins=False, cache_dir=Path("cache"))
    """
    cold = _python(
        setup
        + """
        with use_registry(reg):
            manifest = reg.manifest()
            print(json.dumps({"ops": sorted(manifest), "fixtures": reg.extension_keys("fixture"), "broken": reg.broken}))
        """,
        tmp_path,
    )
    assert cold["broken"] == {}
    warm = _python(
        setup
        + """
        with use_registry(reg):
            manifest = reg.manifest()
            loaded = [reg.describe(name).name for name in sorted(manifest)]
            libraries = sorted(set(sys.modules) & {"numpy", "manifold3d", "cad_for_ai.kernel"})
            fixtures = reg.extension_keys("fixture")
            owners = {name: reg.extension("fixture", name).module for name in
                      ["part_plate", "part_sheet_l", "sketch_rect", "gcode_box", "draft_box", "neck", "mesh_profile"]}
            print(json.dumps({"loaded": loaded, "libraries": libraries, "fixtures": fixtures, "owners": owners}))
        """,
        tmp_path,
    )
    assert {
        "part.fillet",
        "sheet.flange",
        "sheet.unfold",
        "sketch.create",
        "sketch.from_image",
        "asm.interference",
        "measure.summary",
        "io.read",
        "io.write",
        "check.fdm",
        "print.orient",
        "gcode.fill",
        "mesh.repair",
        "fe.voxel_static",
        "view.render",
        "asm.solve",
    } <= set(warm["loaded"])
    assert warm["loaded"] == cold["ops"]
    assert warm["libraries"] == []
    assert warm["fixtures"] == cold["fixtures"]
    assert warm["owners"] == {
        "part_plate": "cad_for_ai.lib.part.features",
        "part_sheet_l": "cad_for_ai.lib.sheet.ops",
        "sketch_rect": "cad_for_ai.lib.sketch.entities",
        "gcode_box": "cad_for_ai.lib.gcode.synth",
        "draft_box": "cad_for_ai.lib.heightmap.molding",
        "neck": "cad_for_ai.lib.printcheck.sparse",
        "mesh_profile": "cad_for_ai.ops.mesh.extrude",
    }


def test_fixture_metadata_is_shared_with_the_kernel_and_plugin_api(tmp_path: Path) -> None:
    """A factory can register before the kernel loads. Both APIs still use one store."""
    result = _python(
        """
        import json, sys
        from cad_for_ai.core.extensions import FIXTURES, FixtureSpec, fixture, lookup_extension
        import cad_for_ai.ops.mesh.extrude
        spec = FIXTURES["mesh_profile"]
        assert spec is lookup_extension("fixture", "mesh_profile")
        assert "cad_for_ai.kernel" not in sys.modules and "numpy" not in sys.modules
        from cad_for_ai.kernel import fixtures
        from cad_for_ai.plugin import fixture as plugin_fixture
        assert fixture is plugin_fixture is fixtures.fixture
        assert FixtureSpec is fixtures.FixtureSpec and FIXTURES is fixtures.FIXTURES
        model, _ = fixtures.get_fixture("mesh_profile")
        print(json.dumps({"kind": model.kind, "owner": spec.module}))
        """,
        tmp_path,
    )
    assert result == {"kind": "sketch", "owner": "cad_for_ai.ops.mesh.extrude"}


def test_single_io_operation_discovers_file_handlers_with_a_fresh_cache_reader(tmp_path: Path) -> None:
    code = """
        import json
        from pathlib import Path
        from cad_for_ai.core.registry import Registry, use_registry
        reg = Registry(packages=("cad_for_ai.ops.io.read",), plugins=False, cache_dir=Path("cache"))
        with use_registry(reg):
            reg.manifest()
            reader = reg.extension("reader", ".3mf")
            writer = reg.extension("writer", "step")
            print(json.dumps({"read": reader.fmt, "write": writer.fmt, "broken": reg.broken}))
    """
    for _ in range(2):
        assert _python(code, tmp_path) == {"read": "3mf", "write": "step", "broken": {}}


def test_gcode_codes_and_reader_resolve_from_their_actual_owners(tmp_path: Path) -> None:
    code = """
        import json
        from pathlib import Path
        from cad_for_ai.core.registry import Registry, use_registry
        reg = Registry(packages=("cad_for_ai.ops.gcode.fill",), plugins=False, cache_dir=Path("cache"))
        with use_registry(reg):
            reg.manifest()
            keys = ("GCODE_LOW_FILL", "GCODE_SEAM_MOVED", "GCODE_BARE_SPOT", "GCODE_UNSUPPORTED")
            assert all(reg.extension("code", name) is not None for name in keys)
            assert callable(reg.extension("reader", ".gcode").func)
            print(json.dumps({"broken": reg.broken, "fixture": reg.extension("fixture", "gcode_joint").module}))
    """
    for _ in range(2):
        assert _python(code, tmp_path) == {"broken": {}, "fixture": "cad_for_ai.lib.gcode.synth"}


@pytest.mark.parametrize(
    ("module", "operation", "fixtures"),
    [
        ("sheet.unfold", "sheet.unfold", {"part_sheet_flat", "part_sheet_l"}),
        ("part.fillet", "part.fillet", {"part_plate", "part_face"}),
        ("sketch.image", "sketch.from_image", {"sketch_rect", "sketch_circle"}),
        ("check.fdm", "check.fdm", {"draft_box", "t_slot", "neck", "t_bar"}),
        ("gcode.fill", "gcode.fill", {"gcode_box", "gcode_joint"}),
    ],
)
def test_one_geometry_module_retains_its_package_fixtures(tmp_path: Path, module, operation, fixtures) -> None:
    """Explicit module discovery must include the same fixture owner as a package scan."""
    code = f"""
        import json
        from pathlib import Path
        from cad_for_ai.core.registry import Registry, use_registry
        reg = Registry(packages=("cad_for_ai.ops.{module}",), plugins=False, cache_dir=Path("cache"))
        with use_registry(reg):
            spec = reg.get("{operation}")
            owners = reg.extension_keys("fixture")
            print(json.dumps(dict(name=spec.name, fixtures=owners, broken=reg.broken)))
    """
    for _ in range(2):
        result = _python(code, tmp_path)
        assert result["name"] == operation
        assert result["broken"] == {}
        assert fixtures <= set(result["fixtures"])


def test_fresh_process_finds_extensions_by_importing_only_their_module(tmp_path: Path) -> None:
    package = f"fakeext_{uuid.uuid4().hex[:8]}"
    pkg = tmp_path / package
    pkg.mkdir()
    files = {
        "__init__.py": "",
        "ops_mod.py": '''
            from __future__ import annotations
            from cad_for_ai.core.op import Metric, op

            @op("calc.fakeextop", version="1.0.0", returns={"n": Metric("count", "n")})
            def fakeextop() -> dict:
                """An op beside the extensions.

                Args:
                """
                return {"n": 1}
            ''',
        "reader_mod.py": """
            from __future__ import annotations
            from cad_for_ai.core.extensions import reader

            @reader("fakefmt", exts=[".fakefmt"], produces=["mesh"], units="none")
            def read_fake(path, *, units, ctx, **opts):
                raise NotImplementedError("a fake reader")
            """,
        "fixture_mod.py": """
            from __future__ import annotations
            from cad_for_ai.kernel.fixtures import fixture

            @fixture("fake_fixture", kernels=("mesh",))
            def make(kernel, **params):
                raise NotImplementedError("a fake fixture")
            """,
        "profile_mod.py": """
            from __future__ import annotations
            from cad_for_ai.core.extensions import record_extension
            from cad_for_ai.core.profiles import ProfileKind, register_profile_kind

            try:
                register_profile_kind("fakekind", required={"size_mm": "mm"}, doc="a fake profile kind")
            except NotImplementedError:  # register_profile_kind lands with the runtime stage (WP-core M2)
                KIND = ProfileKind("fakekind", {"size_mm": "mm"}, {}, "a fake profile kind", __name__)
                record_extension("profile_kind", "fakekind", KIND)
            """,
        "code_mod.py": """
            from __future__ import annotations
            from cad_for_ai.core.errors import register_error

            register_error("E_X_FAKEEXT_BROKEN", exit=3, fix="repair the fake", doc="a fake error code")
            """,
    }
    for name, text in files.items():
        (pkg / name).write_text(textwrap.dedent(text), encoding="utf-8")
    cache = (tmp_path / "cache").as_posix()
    cold = _python(
        f"""
        import json
        from cad_for_ai.core.registry import Registry
        reg = Registry(packages=({package!r},), plugins=False, cache_dir={cache!r})
        print(json.dumps({{"n": len(reg.manifest()), "broken": reg.broken}}))
        """,
        tmp_path,
    )
    assert cold == {"n": 1, "broken": {}}
    warm = _python(
        f"""
        import json, sys
        from cad_for_ai.core.registry import Registry
        reg = Registry(packages=({package!r},), plugins=False, cache_dir={cache!r})
        def loaded():
            return sorted(m.rsplit(".", 1)[1] for m in sys.modules if m.startswith({package!r} + "."))
        out = {{"keys": reg.extension_keys("reader"), "before": loaded()}}
        r = reg.extension("reader", ".fakefmt")
        out["reader"] = [type(r).__name__, r.fmt, loaded()]
        f = reg.extension("fixture", "fake_fixture")
        out["fixture"] = [type(f).__name__, f.name, loaded()]
        p = reg.extension("profile_kind", "fakekind")
        out["profile"] = [type(p).__name__, p.kind, loaded()]
        c = reg.extension("code", "E_X_FAKEEXT_BROKEN")
        out["code"] = [type(c).__name__, c.exit, loaded()]
        out["missing"] = reg.extension("reader", ".nothing")
        print(json.dumps(out))
        """,
        tmp_path,
    )
    assert ".fakefmt" in warm["keys"] and "fakefmt" in warm["keys"]
    assert warm["before"] == []
    assert warm["reader"] == ["ReaderSpec", "fakefmt", ["reader_mod"]]
    assert warm["fixture"] == ["FixtureSpec", "fake_fixture", ["fixture_mod", "reader_mod"]]
    assert warm["profile"] == ["ProfileKind", "fakekind", ["fixture_mod", "profile_mod", "reader_mod"]]
    assert warm["code"] == ["CodeInfo", 3, ["code_mod", "fixture_mod", "profile_mod", "reader_mod"]]
    assert warm["missing"] is None


def test_builtin_wins_over_a_shadowing_plugin_op(reg: Registry) -> None:
    from cad_for_ai.core.op import build_spec

    def thing(size_mm: PosLength = 1.0) -> dict:
        """A thing.

        Args:
            size_mm: size.
        """
        return {"x_mm": size_mm}

    returns = {"x_mm": Metric("mm", "x")}
    builtin = build_spec(thing, "x.shadow.thing", version="1.0.0", returns=returns, origin="builtin")
    plugin = build_spec(thing, "x.shadow.thing", version="1.0.0", returns=returns, origin="dist:other==1.0")
    plugin = plugin.__class__(**{**plugin.__dict__, "module": "other_plugin.mod"})
    reg.register(builtin)
    reg.register(plugin)
    assert reg.get("x.shadow.thing").origin == "builtin"
    assert [w["code"] for w in reg.warnings] == ["W_PLUGIN_SHADOWED"]


def test_plugin_ops_stay_in_their_namespace(reg: Registry) -> None:
    from cad_for_ai.core.op import OpSpecError, build_spec

    def thing(mode: Literal["a", "b"] = "a") -> dict:
        """A thing.

        Args:
            mode: mode.
        """
        return {}

    spec = build_spec(thing, "measure.intruder", version="1.0.0", returns={}, origin="dist:plug==1.0")
    with pytest.raises(OpSpecError):
        reg.register(spec)


def _write_package(root: Path, package: str, files: dict[str, str]) -> None:
    pkg = root / package
    pkg.mkdir(parents=True)
    for name, text in {"__init__.py": "", **files}.items():
        (pkg / name).write_text(textwrap.dedent(text), encoding="utf-8")


_TWO_OPS = '''
    from __future__ import annotations
    import os
    from cad_for_ai.core.op import Metric, op
    from cad_for_ai.core.registry import active

    @op("calc.fakefirst", version="1.0.0", returns={"safety_factor": Metric("factor", "a dimensionless factor")})
    def first() -> dict:
        """A first op with a dimensionless metric.

        Args:
        """
        return {"safety_factor": 2.0}

    # A lookup through the manifest while this module is still being imported (the cold build runs now).
    active().extension("unit", "fakeunknownunit")

    if os.environ.get("FAKE_SKIP_SECOND") != "1":

        @op("calc.fakesecond", version="1.0.0", returns={"x_mm": Metric("mm", "x")})
        def second() -> dict:
            """A second op of the same module.

            Args:
            """
            return {"x_mm": 1.0}
    '''


def test_a_build_during_an_op_module_import_never_reaches_the_shared_manifest(tmp_path: Path) -> None:
    """Regression (review F01): a cold build triggered while an op module is half imported is kept in memory and
    redone after the import, so the file and every later process list both ops of the module."""
    package = f"fakepartial_{uuid.uuid4().hex[:8]}"
    _write_package(tmp_path, package, {"mod.py": _TWO_OPS})
    cache = (tmp_path / "cache").as_posix()
    first = _python(
        f"""
        import json
        from cad_for_ai.core.registry import Registry, use_registry
        reg = Registry(packages=({package!r},), plugins=False, cache_dir={cache!r})
        with use_registry(reg):
            import {package}.mod  # an op module imported directly (tests call op functions with a Ctx)
        names = sorted(e.name for e in reg.manifest().values())
        data = json.load(open(reg.cache_path(), encoding="utf-8"))
        print(json.dumps({{"names": names, "file": sorted(o["name"] for o in data["ops"])}}))
        """,
        tmp_path,
    )
    assert first == {"names": ["calc.fakefirst", "calc.fakesecond"], "file": ["calc.fakefirst", "calc.fakesecond"]}
    fresh = _python(
        f"""
        import json
        from cad_for_ai.core.registry import Registry
        reg = Registry(packages=({package!r},), plugins=False, cache_dir={cache!r})
        names = sorted(e.name for e in reg.manifest().values())
        print(json.dumps({{"names": names, "got": [reg.get(n).name for n in names]}}))
        """,
        tmp_path,
    )
    assert fresh == {"names": first["names"], "got": first["names"]}


def test_metric_units_are_symbols_or_the_declared_vocabulary(reg: Registry) -> None:
    from cad_for_ai.core.op import NON_UNIT_METRICS, OpSpecError

    assert {"count", "bool", "str", "enum", "ref", "table", "path", "factor"} == NON_UNIT_METRICS

    @op("calc.fakefactor", version="1.0.0", returns={"safety_factor": Metric("factor", "dimensionless")})
    def ok() -> dict:
        """A dimensionless factor.

        Args:
        """
        return {"safety_factor": 2.0}

    with pytest.raises(OpSpecError) as info:

        @op("calc.fakefurlong", version="1.0.0", returns={"reach": Metric("furlong", "an unregistered unit")})
        def bad() -> dict:
            """An unregistered unit.

            Args:
            """
            return {"reach": 1.0}

    assert "neither a registered unit symbol" in str(info.value)


def test_process_local_ops_and_stubs_never_reach_the_shared_manifest(tmp_path: Path) -> None:
    """Regression (review F04): ops of scripts and tests (origin local) and testing overrides (fake_ops) registered
    before the cold build stay in their process; a manifest entry whose module does not register the op gives
    E_OP_UNKNOWN, not E_OP_VERSION."""
    package = f"fakeleak_{uuid.uuid4().hex[:8]}"
    _write_package(tmp_path, package, {"mod.py": _TWO_OPS})
    cache = (tmp_path / "cache").as_posix()
    first = _python(
        f'''
        import json
        from cad_for_ai.core.op import Metric, op
        from cad_for_ai.core.registry import Registry, use_registry
        from cad_for_ai.testing import fake_ops
        reg = Registry(packages=({package!r},), plugins=False, cache_dir={cache!r})
        from cad_for_ai.core.extensions import reader
        with use_registry(reg), fake_ops():
            @op("calc.fakescript", version="1.0.0", returns={{"n": Metric("count", "n")}})
            def script() -> dict:
                """An op of a script.

                Args:
                """
                return {{"n": 1}}

            @reader("fakescriptfmt", exts=[".fakescriptfmt"], produces=["mesh"], units="none")
            def read_script(path, *, units, ctx, **opts):
                raise NotImplementedError("a reader of a script")

            names = sorted(e.name for e in reg.manifest().values())
        data = json.load(open(reg.cache_path(), encoding="utf-8"))
        readers = sorted(data["extensions"].get("reader", {{}}))
        print(json.dumps({{"names": names, "file": sorted(o["name"] for o in data["ops"]), "readers": readers}}))
        ''',
        tmp_path,
    )
    assert "calc.fakescript" in first["names"] and "x.coretest.echo" in first["names"]  # this process sees them
    assert first["file"] == ["calc.fakefirst", "calc.fakesecond"]  # the shared file does not
    assert ".fakescriptfmt" not in first["readers"]  # nor a script's extension (another process cannot import it)
    stale = _python(
        f"""
        import json, os
        os.environ["FAKE_SKIP_SECOND"] = "1"  # the module no longer registers calc.fakesecond
        from cad_for_ai.core.errors import CadError
        from cad_for_ai.core.registry import Registry
        reg = Registry(packages=({package!r},), plugins=False, cache_dir={cache!r})
        out = {{}}
        for name in ("calc.fakesecond", "calc.fakescript"):
            try:
                reg.get(name)
                out[name] = "found"
            except CadError as err:
                out[name] = err.code
        print(json.dumps(out))
        """,
        tmp_path,
    )
    assert stale == {"calc.fakesecond": "E_OP_UNKNOWN", "calc.fakescript": "E_OP_UNKNOWN"}


def test_editing_an_installed_plugin_gives_a_new_manifest(tmp_path: Path) -> None:
    """Regression (review F05): the manifest key covers the sources of each plugin's package (an editable install
    keeps its version), so an op added to an installed plugin is listed by the next process."""
    site = tmp_path / "site"
    plugin = f"fakeplug{uuid.uuid4().hex[:8]}"
    dist = site / f"{plugin}-0.1.0.dist-info"
    dist.mkdir(parents=True)
    (dist / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {plugin}\nVersion: 0.1.0\n", encoding="utf-8")
    (dist / "entry_points.txt").write_text(f"[cad_for_ai.plugins]\n{plugin} = {plugin}:PLUGIN\n", encoding="utf-8")
    op_text = '''
        @op("x.{plugin}.{name}", version="0.1.0", returns={{"n": Metric("count", "n")}})
        def {name}() -> dict:
            """Op {name}.

            Args:
            """
            return {{"n": 1}}
        '''
    ops_module = f"{plugin}.ops"
    files = {
        "__init__.py": f"""
            from cad_for_ai.plugin import Plugin
            PLUGIN = Plugin(name={plugin!r}, version="0.1.0", modules=({ops_module!r},))
            """,
        "ops.py": "from __future__ import annotations\nfrom cad_for_ai.plugin import Metric, op\n"
        + textwrap.dedent(op_text.format(plugin=plugin, name="a")),
    }
    _write_package(site, plugin, files)
    cache = (tmp_path / "cache").as_posix()
    code = f"""
        import json
        from cad_for_ai.core.registry import Registry
        reg = Registry(packages=(), plugins=True, cache_dir={cache!r})
        names = sorted(k for k in reg.manifest() if k.startswith("x.{plugin}."))
        print(json.dumps({{"names": names, "path": reg.cache_path().name}}))
        """
    before = _python(code, site)
    assert before["names"] == [f"x.{plugin}.a"]
    ops_file = site / plugin / "ops.py"
    ops_file.write_text(
        ops_file.read_text(encoding="utf-8") + textwrap.dedent(op_text.format(plugin=plugin, name="b")),
        encoding="utf-8",
    )
    after = _python(code, site)
    assert after["names"] == [f"x.{plugin}.a", f"x.{plugin}.b"]
    assert after["path"] != before["path"]
