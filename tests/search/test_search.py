"""Search recall (section 8.16): data/synonyms.json and the task phrases of tests/search/phrases.json.

- The phrase set: >= 100 hand-written task phrases over every domain of the taxonomy (2.1), in US and UK spellings.
- Recall on the design's op names: every op the design declares (work_packages.json: 178 ops and 88 reserved
  contracts) indexed the way Registry.find indexes it (name parts three times), phrases ranked with the synonyms:
  an expected op in the top 3 for >= 90 % of the phrases. Op names are fixed by the design, so this holds whatever
  summaries the packages write.
- Recall on the live registry: the same phrases over the registered ops (phrases whose ops are not registered in
  this tree are left out), and one phrase generated per registered op from its keywords and aliases.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from cad_for_ai.core import search
from cad_for_ai.core.registry import active
from cad_for_ai.core.taxonomy import TAXONOMY

ROOT = Path(__file__).resolve().parents[2]
PHRASES = json.loads((Path(__file__).with_name("phrases.json")).read_text(encoding="utf-8"))["phrases"]
SYNONYMS_FILE = ROOT / "src" / "cad_for_ai" / "data" / "synonyms.json"
DESIGN = ROOT / "docs" / "design" / "work_packages.json"
RECALL = 0.90
TOP = 3


def _design_ops() -> tuple[list[str], list[str]]:
    if not DESIGN.is_file():
        pytest.skip("the design's work_packages.json is not in this tree")
    packages = json.loads(DESIGN.read_text(encoding="utf-8"))["packages"]
    shipped = [op for p in packages for op in p.get("ops", [])]
    planned = [r["name"] for p in packages for r in p.get("reserved", [])]
    return shipped, planned


def _name_doc(name: str, keywords: tuple[str, ...] = (), summary: str = "") -> str:
    """The text Registry.find ranks: name parts three times, keywords twice, the summary once."""
    parts = name.split(".")[1:] if name.startswith("x.") else name.split(".")
    return " ".join([" ".join(parts)] * 3 + [" ".join(keywords)] * 2 + [summary])


def _recall(hits: list[bool]) -> float:
    return sum(hits) / len(hits) if hits else 1.0


def test_phrase_set() -> None:
    """At least 100 phrases; every domain of the taxonomy has one; US and UK spelling pairs are present; every
    expected op lies in a taxonomy namespace."""
    assert len(PHRASES) >= 100
    domains = {row.domain for row in TAXONOMY}
    covered = {p["domain"] for p in PHRASES}
    assert domains <= covered, sorted(domains - covered)
    uk = [p for p in PHRASES if p["spelling"] == "uk"]
    us = [p for p in PHRASES if p["spelling"] == "us"]
    assert len(uk) >= 8 and len(us) >= 8
    namespaces = {row.namespace for row in TAXONOMY}
    for p in PHRASES:
        assert p["ops"] and all(op.split(".")[0] in namespaces for op in p["ops"]), p
        assert p["q"].isascii()


def test_synonyms_file() -> None:
    """The synonyms are lowercase ASCII words with non-empty expansions, and hold the examples of section 8.16 in
    US and UK spellings."""
    raw = json.loads(SYNONYMS_FILE.read_text(encoding="utf-8"))
    table: dict[str, list[str]] = raw["synonyms"]
    assert all(word == word.lower() and word.isascii() and exp for word, exp in table.items())
    loaded = search.load_synonyms()
    examples = {
        "gap": "clearance",
        "wall": "thickness",
        "weight": "mass",
        "centre": "mass",
        "center": "mass",
        "inertia": "mass",
        "collision": "interference",
        "flat": "unfold",
        "drawing": "draw",
        "tolerance": "fit",
        "scan": "deviation",
        "step": "io",
        "gltf": "io",
        "moulding": "molding",
        "molding": "molding",
        "print": "fdm",
        "machining": "cnc",
    }
    for word, expected in examples.items():
        assert expected in loaded[word], (word, loaded.get(word))
    for uk, us in (("centre", "center"), ("moulding", "molding"), ("optimise", "optimize"), ("visualise", "visualize")):
        assert loaded[uk] == loaded[us]


def test_recall_on_the_design_op_names() -> None:
    """Every hand-written phrase ranked over the design's op names (reserved contracts only for phrases about
    planned ops): an expected op in the top 3 for >= 90 % of the phrases."""
    shipped, planned = _design_ops()
    docs = {name: _name_doc(name) for name in shipped}
    with_planned = {**docs, **{name: _name_doc(name) for name in planned}}
    synonyms = search.load_synonyms()
    hits = []
    for p in PHRASES:
        ranked = search.rank(p["q"], with_planned if p.get("planned") else docs, synonyms=synonyms, limit=TOP)
        hits.append(any(op in {k for k, _ in ranked} for op in p["ops"]))
    misses = [p["q"] for p, hit in zip(PHRASES, hits) if not hit]
    assert _recall(hits) >= RECALL, misses


def test_recall_on_the_registry() -> None:
    """The phrases whose ops are registered here, ranked by Registry.find itself (summaries and keywords included):
    top-3 recall >= 90 %. Before the packages merge only some ops are registered; after it, every phrase counts."""
    reg = active()
    names = {e.name for e in reg.find("", planned=True, limit=100_000)}
    usable = [p for p in PHRASES if any(op in names for op in p["ops"])]
    if not usable:
        pytest.skip("none of the phrases' ops is registered in this tree")
    hits = []
    for p in usable:
        found = [e.name for e in reg.find(p["q"], planned=bool(p.get("planned")), limit=TOP)]
        hits.append(any(op in found for op in p["ops"]))
    misses = [p["q"] for p, hit in zip(usable, hits) if not hit]
    assert _recall(hits) >= RECALL, misses


def test_one_generated_phrase_per_op() -> None:
    """For every registered built-in op with keywords or aliases, the phrase made of them (aliases by their last
    name part) finds the op in the top 3 for >= 90 % of the ops."""
    reg = active()
    entries = [e for e in reg.find("", limit=100_000) if e.origin == "builtin" and e.stability != "planned"]
    hits: list[bool] = []
    missed: list[Any] = []
    for e in entries:
        spec = reg.get(e.name)
        words = list(spec.keywords) + [a.split(".")[-1].replace("_", " ") for a in spec.aliases]
        if not words:
            continue
        phrase = " ".join(words)
        found = [x.name for x in reg.find(phrase, limit=TOP)]
        hits.append(e.name in found)
        if e.name not in found:
            missed.append((e.name, phrase, found))
    if not hits:
        pytest.skip("no registered op declares keywords or aliases")
    assert _recall(hits) >= RECALL, missed
