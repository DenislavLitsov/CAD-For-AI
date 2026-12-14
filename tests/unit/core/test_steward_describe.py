"""Core issues fixed by the core steward in rendering and describe: numpy floats in envelopes (fix-sketch/FS1),
`describe --schema` (impl-agent/C4, fix-pipeline/FP-2), example lines that survive a shell paste (fix-pipeline/FP-3,
fix-gcode/FG1), the describe type column and validated line (fix-part/C1, fix-check/C3), signature lines within 40
tokens (impl-plugins/CI-2, fix-pipeline/FP-4, fix-mesh/sig-line-budget) and the plugin index behind
E_NOT_IMPLEMENTED (impl-plugins/CI-1)."""

from __future__ import annotations

import json
import shlex
from collections.abc import Iterator
from pathlib import Path
from typing import Literal

import numpy as np
import pytest

from cad_for_ai.cli.args import parse_kv
from cad_for_ai.core.execute import execute
from cad_for_ai.core.op import Case, Example, Metric, interface, op
from cad_for_ai.core.registry import DESCRIBE_TYPE_WIDTH, Registry, _cli_word, use_registry
from cad_for_ai.core.render import dumps, estimate_tokens, round_value
from cad_for_ai.core.schema import sig_line
from cad_for_ai.core.types import EntitySel, Point2, Point3, PosLength, SolidIn

R = {"n": Metric("count", "a count")}


@pytest.fixture
def reg(tmp_path: Path) -> Iterator[Registry]:
    registry = Registry(packages=(), plugins=False, cache_dir=tmp_path / "cache")
    with use_registry(registry):
        yield registry


def test_numpy_floats_render_as_json_numbers() -> None:
    """repr(np.float64(20.1)) is "np.float64(20.1)" under numpy 2; the envelope must stay JSON (fix-sketch/FS1)."""
    text = dumps({"w_mm": np.float64(20.1), "v": [np.float64(0.5), np.float32(1.5)], "n": np.int64(3)})
    assert json.loads(text) == {"w_mm": 20.1, "v": [0.5, 1.5], "n": 3}
    rounded = round_value("w_mm", np.float64(20.123456789))
    assert type(rounded) is float and rounded == 20.123  # the mm suffix rounds to 0.001 (4.2)


def _describe_op() -> None:
    @op(
        "measure.descfake",
        version="1.0.0",
        returns=R,
        validated_by=("tests/a.py::t1", "tests/a.py::t2", "tests/b.py::t3", "tests/b.py::t4"),
        examples=[
            Example(
                {
                    "model": "fixture:box:x_mm=10,y_mm=5",
                    "region": "faces(type=cyl,r<3)",
                    "at_mm": [[1, 2]],
                    "note": "it's a\nnote $HOME",
                    "mode": "fast",
                    "limit_mm": 2.5,
                }
            )
        ],
    )
    def descfake(
        model: SolidIn,
        at_mm: list[Point2 | Point3],
        region: EntitySel | None = None,
        note: str = "",
        mode: Literal["fast", "exact"] = "fast",
        limit_mm: PosLength = 1.0,
    ) -> dict:
        """A describe fake.

        Args:
            model: the solid.
            at_mm: points.
            region: faces.
            note: a note.
            mode: speed.
            limit_mm: a limit.
        """
        return {"n": 1}


def test_describe_schema_is_json(reg: Registry) -> None:
    """--schema appends the JSON Schema of the parameters; the frozen schema (mappingproxy) is converted first
    (impl-agent/C4, fix-pipeline/FP-2)."""
    _describe_op()
    text = reg.describe("measure.descfake").text(schema=True)
    line = next(row for row in text.splitlines() if row.startswith("schema   "))
    schema = json.loads(line[len("schema   ") :])
    assert schema["properties"]["limit_mm"]["exclusiveMinimum"] == 0
    assert schema["required"] == ["model", "at_mm"]


def test_describe_type_column_and_validated_line(reg: Registry) -> None:
    """Rows pad the type column to at most DESCRIBE_TYPE_WIDTH characters: the long at_mm union overflows its own
    row only (fix-part/C1); the validated line names the first test and the count of the others (fix-check/C3)."""
    _describe_op()
    lines = reg.describe("measure.descfake").text().splitlines()
    rows = {row.split()[0]: row for row in lines if row.startswith("  ")}
    limit_row = rows["limit_mm"]
    type_start = limit_row.index("float")
    doc_start = limit_row.index("= 1")
    assert doc_start - type_start <= DESCRIBE_TYPE_WIDTH + 1
    assert "tuple[float, float, float] mm" in rows["at_mm"]
    assert "validated tests/a.py::t1 (+3 more)" in lines


def test_example_line_survives_a_posix_shell(reg: Registry) -> None:
    """The example line split by a POSIX shell (shlex) and parsed by the CLI's k=v rules gives back every example
    value: selectors with commas and parentheses, a list, a string with a quote, a newline and a dollar sign
    (fix-pipeline/FP-3, fix-gcode/FG1)."""
    _describe_op()
    line = next(row for row in reg.describe("measure.descfake").text().splitlines() if row.startswith("example"))
    words = shlex.split(line[len("example  ") :])
    assert words[:2] == ["cadforai", "measure.descfake"]
    assert parse_kv(words[2:]) == {
        "model": "fixture:box:x_mm=10,y_mm=5",
        "region": "faces(type=cyl,r<3)",
        "at_mm": [[1, 2]],
        "note": "it's a\nnote $HOME",
        "mode": "fast",
        "limit_mm": 2.5,
    }
    assert line.isascii() and "\n" not in line


@pytest.mark.parametrize(
    ("value", "word"),
    [
        ("fixture:tube:kernel=brep", "model=fixture:tube:kernel=brep"),
        (2.5, "model=2.5"),
        ("+z", "model=+z"),
        ("0.25 in", "'model=0.25 in'"),
        ("12", "'model=\"12\"'"),
        (["bodies()"], "'model=[\"bodies()\"]'"),
        ("it's", "'model=\"it\\u0027s\"'"),
    ],
)
def test_cli_words_are_single_quoted_when_needed(value: object, word: str) -> None:
    """Bare when every character is safe in bash and PowerShell; else the whole k=v single-quoted. A string that
    would parse as JSON (12) is written as a JSON string, and a quote of the value as the JSON escape."""
    assert _cli_word("model", value) == word
    assert parse_kv(shlex.split(word)) == {"model": value}


def test_sig_line_stays_within_forty_tokens(reg: Registry) -> None:
    """Section 9: a signature line is at most 40 tokens (140 characters); trailing parameters become "..."
    (impl-plugins/CI-2, fix-pipeline/FP-4)."""

    @op("measure.longfake", version="1.0.0", returns=R)
    def longfake(
        model: SolidIn,
        first_long_parameter_mm: PosLength = 1.0,
        second_long_parameter_mm: PosLength = 1.0,
        third_long_parameter_mm: PosLength = 1.0,
        fourth_long_parameter_mm: PosLength = 1.0,
        fifth_long_parameter_mm: PosLength = 1.0,
    ) -> dict:
        """Many parameters.

        Args:
            model: the solid.
            first_long_parameter_mm: a length.
            second_long_parameter_mm: a length.
            third_long_parameter_mm: a length.
            fourth_long_parameter_mm: a length.
            fifth_long_parameter_mm: a length.
        """
        return {"n": 1}

    line = sig_line(reg.get("measure.longfake"))
    assert estimate_tokens(line) <= 40 and len(line) <= 140
    assert line.startswith("measure.longfake(model, first_long_parameter_mm=1") and ", ...)" in line


def test_not_implemented_lists_providers_of_the_index_in_use(
    reg: Registry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """E_NOT_IMPLEMENTED's fix lists the providers of the plugin index in its load order (section 7.4):
    CADFORAI_PLUGIN_INDEX here, not only the shipped snapshot (impl-plugins/CI-1)."""

    @interface("measure.planfake", version="1.0.0", returns=R, acceptance=[Case({}, {"n": (1, 0)}, "one")])
    def planfake(model: SolidIn) -> dict:
        """A reserved contract.

        Args:
            model: the solid.
        """
        raise NotImplementedError

    index = {
        "cadforai": 1,
        "updated": "2026-12-14",
        "plugins": [
            {
                "name": "planner",
                "pypi": "cadforai-planner",
                "namespace": "x.planner",
                "ops": ["x.planner.plan"],
                "implements": ["measure.planfake"],
                "kit": "pass",
            }
        ],
    }
    path = tmp_path / "index.json"
    path.write_text(json.dumps(index), encoding="utf-8")
    monkeypatch.setenv("CADFORAI_PLUGIN_INDEX", str(path))
    env = execute("measure.planfake", {"model": "fixture:cube"})
    assert env.error is not None and env.error.code == "E_NOT_IMPLEMENTED"
    assert "pip install cadforai-planner (kit pass)" in str(env.error.fix)
