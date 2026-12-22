"""Offline help uses the same public topic inventory through the CLI and MCP."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from cad_for_ai.cli.main import main
from cad_for_ai.mcp import resources

ROOT = Path(__file__).resolve().parents[3]


def run(capfd, *args):
    capfd.readouterr()
    code = main(["docs", *args])
    stdout, _ = capfd.readouterr()
    return code, stdout


def test_topics(capfd) -> None:
    code, text = run(capfd, "--format", "json")
    assert code == 0
    topics = json.loads(text)
    expected = json.loads((ROOT / "docs/reference/topics.json").read_text("utf8"))
    assert topics == sorted(["index", *expected])
    assert {"index", "overview", "viewer", "benchmark", "units-and-accuracy", "measure.mass"} <= set(topics)
    assert "overview" in resources.read_doc("index").splitlines()
    for topic, relative in expected.items():
        assert resources.read_doc(topic) == (ROOT / "docs" / relative).read_text("utf8")
    code, text = run(capfd, "overview")
    assert code == 0 and text.startswith("# CAD_For_AI")
    code, text = run(capfd, "VIEWER.md", "--format", "json")
    assert code == 0
    assert json.loads(text) == {"topic": "viewer", "markdown": resources.read_doc("viewer")}


def test_search(capfd) -> None:
    code, text = run(capfd, "--search", "wall", "thickness", "--limit", "3", "--format", "json")
    hits = json.loads(text)
    assert code == 0 and len(hits) == 3
    assert hits[0]["topic"] == "measure.thickness"
    assert hits[0]["kind"] == "operation"
    assert "wall" in hits[0]["summary"]
    assert resources.search_docs("fit.print_clearance")[0]["topic"] == "fit.print_clearance"
    assert resources.search_docs("print clearance")[0]["topic"] == "fit.print_clearance"
    assert resources.search_docs("arch.wall")[0]["kind"] == "operation"
    assert resources.search_docs("viewer")[0]["topic"] == "viewer"
    assert resources.search_docs("stackup")[0]["kind"] == "recipe"
    assert resources.search_docs("...") == []
    code, text = run(capfd, "--search", "nonesuchXYZ488", "--format", "json")
    assert code == 0 and json.loads(text) == []
    code, text = run(capfd, "--search", "viewer", "--limit", "1")
    assert code == 0 and text.startswith("viewer [guide]")


@pytest.mark.parametrize(
    ("argv", "expected"),
    [
        (["../unknown"], 3),
        (["viewer", "--search", "mass"], 2),
        (["--search", "mass", "--limit", "0"], 2),
    ],
)
def test_errors(capfd, argv: list[str], expected: int) -> None:
    code, text = run(capfd, *argv)
    assert code == expected
    assert json.loads(text)["ok"] is False


def test_unlisted_and_outside_files_are_inaccessible(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "reference").mkdir()
    (tmp_path / "reference/topics.json").write_text(
        json.dumps({"allowed": "allowed.md", "secret": "design/secret.md", "bad": "../bad.md"}), encoding="utf-8"
    )
    (tmp_path / "design").mkdir()
    (tmp_path / "design/secret.md").write_text("private", encoding="utf-8")
    (tmp_path / "unlisted.md").write_text("private", encoding="utf-8")
    (tmp_path / "allowed.md").write_text("# Public", encoding="utf-8")
    monkeypatch.setattr(resources, "_doc_roots", lambda: [tmp_path])
    assert resources.doc_topics() == ["allowed", "index"]
    assert resources.read_doc("allowed") == "# Public"
    for topic in ("bad", "secret", "unlisted", "design/secret"):
        assert "E_REF_NOT_FOUND" in resources.read_doc(topic)
    assert resources.search_docs("private") == []
