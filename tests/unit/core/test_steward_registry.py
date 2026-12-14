"""Core issue fix-pipeline/FP-1: the first lookups of an op from two threads, while the first thread is still
importing the op's module, both find the op (the second waits for the import instead of reading the half-imported
module as "did not register it")."""

from __future__ import annotations

import sys
import textwrap
import threading
import time
from pathlib import Path

import pytest

from cad_for_ai.core import op as op_module
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.registry import Registry, use_registry

SLOW = textwrap.dedent(
    '''
    """An op module that takes a while to import when STEWARD_SLOW is set."""

    from __future__ import annotations

    import os
    import time

    from cad_for_ai.core.op import Metric, op

    if os.environ.get("STEWARD_SLOW"):
        time.sleep(0.6)


    @op("measure.racefake", version="1.0.0", returns={"n": Metric("count", "a count")})
    def racefake() -> dict:
        """A slow-to-import op."""
        return {"n": 1}
    '''
)


def test_parallel_first_lookups_wait_for_the_import(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pkg = tmp_path / "stewardrace"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "slow.py").write_text(SLOW, encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    cache = tmp_path / "cache"
    cold = Registry(packages=("stewardrace",), plugins=False, cache_dir=cache)
    with use_registry(cold):
        assert "measure.racefake" in cold.manifest()  # the cold build writes the manifest
    _forget()  # as in a fresh process: the module is not imported and has registered nothing
    monkeypatch.setenv("STEWARD_SLOW", "1")
    warm = Registry(packages=("stewardrace",), plugins=False, cache_dir=cache)
    found: list[str] = []

    def look() -> None:
        try:
            found.append(warm.get("measure.racefake").name)
        except CadError as err:
            found.append(err.code)

    with use_registry(warm):
        assert "measure.racefake" in warm.manifest()  # warm: read from the file, nothing imported
        assert "stewardrace.slow" not in sys.modules
        first = threading.Thread(target=look)
        second = threading.Thread(target=look)
        first.start()
        time.sleep(0.2)  # the first thread is inside the 0.6 s import
        second.start()
        first.join(30)
        second.join(30)
    _forget()
    assert found == ["measure.racefake", "measure.racefake"]


def _forget() -> None:
    for name in [m for m in sys.modules if m == "stewardrace" or m.startswith("stewardrace.")]:
        del sys.modules[name]
        op_module._BY_MODULE.pop(name, None)
