"""Prepare isolated operation examples and read their expected measurements."""

from __future__ import annotations

import dataclasses
import re
import tempfile
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from cad_for_ai.core.errors import CadError

_METRIC = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)((?:\[[0-9]{1,10}\])*)")


def resolve_metric(data: Any, path: str) -> Any:
    """Resolve an expectation path. A table row can use a column name or a zero-based column index."""
    node = data
    for part in path.removeprefix("data.").split("."):
        match = _METRIC.fullmatch(part)
        if match is None:
            raise KeyError(path)
        key, suffix = match.groups()
        if isinstance(node, Mapping) and key in node:
            node = node[key]
        elif dataclasses.is_dataclass(node) and not isinstance(node, type) and hasattr(node, key):
            node = getattr(node, key)
        else:
            raise KeyError(path)
        indexes = re.findall(r"\[([0-9]+)\]", suffix)
        for offset, raw in enumerate(indexes):
            index = int(raw)
            table = isinstance(node, Mapping) and set(node) == {"cols", "rows"}
            values = node["rows"] if table else node
            if hasattr(values, "tolist"):
                values = values.tolist()
            if not isinstance(values, (list, tuple)) or index >= len(values):
                raise KeyError(path)
            item = values[index]
            if table:
                # Preserve the row sequence until a following [column] can
                # select its cell, including a cell containing another vector.
                if not isinstance(item, (list, tuple)) or not isinstance(node["cols"], (list, tuple)):
                    raise KeyError(path)
                if offset == len(indexes) - 1:
                    item = dict(zip(node["cols"], item))
            node = item
    return node


def prepare_inputs(name: str, params: Mapping[str, Any], workspace: Path) -> str:
    """Create a documented input in a fresh example workspace."""
    sample = {
        "cam.read": (
            "cam_read_square.nc",
            "Save G21, G90, G1 X10 Y0 F600 and G1 X10 Y10 as successive lines in cam_read_square.nc.",
        ),
        "io.usd": ("usd_cube.usda", "Use the bundled 1 cm USD Cube from templates/case_files/usd_cube.usda."),
        "io.ifc": ("ifc_wall.ifc", "Use the bundled IFC4 wall from templates/case_files/ifc_wall.ifc."),
        "ecad.board_outline": (
            "board_100x80.kicad_pcb",
            "Use templates/case_files/board_100x80.kicad_pcb with four 3.2 mm mounting holes.",
        ),
    }.get(name)
    if sample and params.get("path") == sample[0]:
        from importlib.resources import files

        filename, note = sample
        payload = files("cad_for_ai").joinpath("templates", "case_files", filename).read_bytes()
        with (workspace / filename).open("xb") as stream:
            stream.write(payload)
        return note
    if name != "sketch.from_image" or params.get("path") != "drawing.png":
        return ""
    from PIL import Image

    image = Image.new("L", (220, 120), 255)
    image.paste(0, (10, 10, 210, 110))
    with (workspace / "drawing.png").open("xb") as stream:
        image.save(stream, format="PNG")
    return "Use a 220 by 120 pixel white drawing.png with a black 200 by 100 pixel rectangle centered in it."


@contextmanager
def prepared_workspace(
    setup: Sequence[Mapping[str, Any]], params: Mapping[str, Any], result_from: Mapping[str, int] | None = None
) -> Iterator[tuple[Path, dict[str, Any]]]:
    """Run setup in order. Bind actual result IDs to a fresh copy of the documented parameters."""
    from cad_for_ai.core.execute import CallOptions, execute, in_process

    with tempfile.TemporaryDirectory(prefix="cad-example-") as directory, in_process():
        root = Path(directory)
        resolved = dict(params)
        options = CallOptions(workspace=root, cache=False, restricted=True)
        for key, number in (result_from or {}).items():
            if key not in resolved or type(number) is not int or not 1 <= number <= len(setup):
                raise CadError("E_PARAM_RANGE", "invalid example result_from", "use a one-based setup call number")
        for i, step in enumerate(setup, 1):
            name = step["op"]
            env = execute(name, dict(step["params"]), options)
            if not env.ok:
                err = env.error
                raise CadError(
                    err.code if err else "E_INTERNAL",
                    f"example setup {i} ({name}): {err.msg if err else 'missing result'}",
                    err.fix if err and err.fix else "check the example setup",
                )
            if env.verdict in ("fail", "incomplete"):
                raise CadError(
                    "E_PARAM_CONFLICT",
                    f"example setup {i} ({name}) returned {env.verdict}",
                    "check that the setup completed before testing its result",
                )
            for key, number in (result_from or {}).items():
                if number == i:
                    if not env.id or not env.id.startswith("r:"):
                        raise CadError(
                            "E_PARAM_CONFLICT", f"setup call {i} has no stored result", "choose a call with a result id"
                        )
                    resolved[key] = env.id
        yield root, resolved
