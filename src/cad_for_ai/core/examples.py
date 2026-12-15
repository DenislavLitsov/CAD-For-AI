"""Prepare stateful operation examples without touching the caller's project."""

from __future__ import annotations

import tempfile
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from cad_for_ai.core.errors import CadError


@contextmanager
def prepared_workspace(setup: Sequence[Mapping[str, Any]]) -> Iterator[Path]:
    """Run registered setup calls once per replay. Never reuse names or baselines from another example."""
    from cad_for_ai.core.execute import CallOptions, execute, in_process

    with tempfile.TemporaryDirectory(prefix="cad-example-") as directory, in_process():
        root = Path(directory)
        options = CallOptions(workspace=root, cache=False, restricted=True)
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
        yield root
