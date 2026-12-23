"""The helper of the automatic release and the names that PyPI trusts."""

import re
import runpy
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(scope="module")
def tool():
    return runpy.run_path(str(ROOT / "tools/release.py"))


@pytest.mark.parametrize(
    "taken, expected",
    [
        ([], "0.1.0a1"),
        (["0.1.0a1", "0.1.0a9", "0.1.0a10"], "0.1.0a11"),
        (["0.1.0b3", "0.1.0", "10.1.0a7", "0.1.0a2.dev4"], "0.1.0a1"),
    ],
)
def test_next_version_follows_the_highest_number_of_its_series(tool, taken, expected):
    assert tool["next_version"]("0.1.0a", taken) == expected


def test_a_series_without_a_stage_is_refused(tool):
    with pytest.raises(ValueError):
        tool["next_version"]("0.1.0", [])


def test_only_relative_links_are_changed(tool):
    base = "https://github.com/DenislavLitsov/CAD-For-AI/blob/main/"
    text = "[a](docs/x.md#y) [b](./LICENSE) [c](https://example.org/z) [d](#install) `m[1](2)`"
    done = tool["absolute_links"](text)
    assert f"[a]({base}docs/x.md#y) [b]({base}LICENSE)" in done
    assert "[c](https://example.org/z) [d](#install)" in done


def test_the_page_on_pypi_has_no_dead_links_and_names_the_mcp_server(tool):
    readme = (ROOT / "README.md").read_text("utf-8")
    links = re.findall(r"\]\((?!https?://|#)([^)\s#]+)", readme)
    assert links and not [link for link in links if not (ROOT / link).exists()]
    assert not re.search(r"\]\((?!https?://|#)", tool["absolute_links"](readme))
    assert "<!-- mcp-name: com.cadforai/cad-for-ai -->" in readme


def test_names_that_pypi_trusts_and_pinned_actions():
    workflow = (ROOT / ".github/workflows/publish-pypi.yml").read_text("utf-8")
    assert "name: pypi\n" in workflow and "id-token: write" in workflow
    uses = re.findall(r"uses: (\S+)", workflow)
    assert uses and all(re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", name) for name in uses)
