"""tools/ocp_marker.py (decision D2): wheel tags of cadquery-ocp-novtk -> the build123d environment marker, the
--check of pyproject.toml and the marker evaluation of the install smoke jobs. Offline: the wheel lists are
written here."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

import pytest
from packaging.requirements import Requirement

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(scope="module")
def tool() -> ModuleType:
    spec = importlib.util.spec_from_file_location("ocp_marker_under_test", ROOT / "tools" / "ocp_marker.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _wheels(platforms: list[str], minors: list[int], version: str = "8.0.1") -> list[str]:
    return [f"cadquery_ocp_novtk-{version}-cp3{m}-cp3{m}-{p}.whl" for p in platforms for m in minors]


THREE = ["win_amd64", "manylinux_2_31_x86_64", "macosx_11_0_arm64"]
CURRENT = [*THREE, "manylinux_2_28_aarch64", "macosx_11_0_x86_64"]


def test_default_and_explicit_brep_install_use_the_ocp_binding(tool: ModuleType) -> None:
    """Both routes need build123d with the OCP imports used by our kernel."""
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    default = [dep.partition(";")[0] for dep in project["dependencies"] if dep.startswith("build123d")]
    extra = project["optional-dependencies"]["brep"]
    assert default == extra == [tool.REQUIREMENT] == ["build123d>=0.14,<0.15"]


@pytest.mark.parametrize(
    "platform,machine,python,expected",
    [
        ("linux", "aarch64", "3.10", set()),
        ("linux", "aarch64", "3.14", {"usd"}),
        ("linux", "x86_64", "3.10", {"tetra", "usd"}),
        ("win32", "AMD64", "3.14", {"tetra", "usd"}),
        ("darwin", "arm64", "3.14", {"tetra", "usd"}),
    ],
)
def test_optional_native_wheels_in_all_and_dev(platform, machine, python, expected):
    extras = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["optional-dependencies"]
    environment = {"sys_platform": platform, "platform_machine": machine, "python_version": python}
    assert any("all" in Requirement(item).extras for item in extras["dev"])
    selected = set()
    for requirement in map(Requirement, extras["all"]):
        if requirement.marker is None or requirement.marker.evaluate(environment):
            selected.update(requirement.extras)
    assert selected == {"mcp", "affinity", "render", "yaml", "ifc"} | expected


def test_original_three_platforms_share_one_version_range(tool: ModuleType) -> None:
    """Keep the original three-platform case as an offline generator check."""
    files = [*_wheels(THREE, [10, 11, 12, 13, 14]), "cadquery_ocp_novtk-8.0.1.tar.gz"]
    line = tool.requirement(files)
    assert line == (
        "build123d>=0.14,<0.15; python_version >= '3.11' and python_version < '3.15' and "
        "((sys_platform == 'win32' and platform_machine == 'AMD64') or "
        "(sys_platform == 'linux' and platform_machine == 'x86_64') or "
        "(sys_platform == 'darwin' and platform_machine == 'arm64'))"
    )


def test_current_wheel_set_selects_all_and_only_supported_platforms(tool: ModuleType) -> None:
    files = _wheels(CURRENT, [11, 12, 13, 14], version="8.0.1.1.0")
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    marker = tool.pyproject_marker(text)
    assert tool._norm(marker) == tool._norm(tool.marker(files))
    for platform, machine in tool.PLATFORMS:
        for minor in (10, 11, 12, 13, 14, 15):
            env = {"python_version": f"3.{minor}", "sys_platform": platform, "platform_machine": machine}
            assert tool.evaluate(marker, env) == (11 <= minor <= 14 and machine != "ARM64")


def test_uneven_platforms_group_by_python_versions(tool: ModuleType) -> None:
    files = _wheels(["win_amd64", "manylinux_2_28_aarch64"], [11, 12, 13, 14]) + _wheels(
        ["macosx_10_15_x86_64"], [11, 12]
    )
    text = tool.marker(files)
    assert text == (
        "(python_version >= '3.11' and python_version < '3.15' and "
        "((sys_platform == 'win32' and platform_machine == 'AMD64') or "
        "(sys_platform == 'linux' and platform_machine == 'aarch64'))) or "
        "(python_version >= '3.11' and python_version < '3.13' and "
        "((sys_platform == 'darwin' and platform_machine == 'x86_64')))"
    )
    env = {"python_version": "3.12", "sys_platform": "darwin", "platform_machine": "x86_64"}
    assert tool.evaluate(text, env) is True
    assert tool.evaluate(text, {**env, "python_version": "3.13"}) is False
    assert tool.evaluate(text, {**env, "sys_platform": "linux", "platform_machine": "aarch64"}) is True
    assert tool.support(["cadquery_ocp_novtk-8.0.1-cp311-abi3-musllinux_1_2_x86_64.whl"]) == {}
    with pytest.raises(ValueError):
        tool.marker(["cadquery_ocp_novtk-8.0.1-cp39-cp39-win_amd64.whl"])


def test_check_and_expect_brep_from_the_command_line(
    tool: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    files = tmp_path / "wheels.json"
    files.write_text(
        json.dumps(
            {"releases": {"8.0.0": [], "8.0.1.1.0": [{"filename": f} for f in _wheels(CURRENT, [11, 12, 13, 14])]}}
        )
    )
    assert tool.main(["--files", str(files), "--check"]) == 0
    other = tmp_path / "other.json"
    other.write_text(json.dumps(_wheels(["win_amd64"], [11, 12, 13, 14])))
    assert tool.main(["--files", str(other), "--check"]) == 1
    assert tool.main(["--expect-brep"]) == 0
    expected = tool.evaluate(
        tool.pyproject_marker((ROOT / "pyproject.toml").read_text(encoding="utf-8")), tool.this_environment()
    )
    assert capsys.readouterr().out.strip().splitlines()[-1] == ("true" if expected else "false")
    env = {"python_version": "3.10", "sys_platform": "win32", "platform_machine": "AMD64"}
    marker = tool.pyproject_marker((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert tool.evaluate(marker, env) is False
    assert tool.evaluate(marker, {**env, "python_version": "3.14"}) is True
