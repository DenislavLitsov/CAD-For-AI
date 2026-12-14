"""Safe mode and untrusted followed projects cannot enable program steps through slicer settings."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from cad_for_ai.core import link
from cad_for_ai.core.config import Settings
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.extensions import SliceJob, SlicerAdapter
from cad_for_ai.core.profiles import load_profile
from cad_for_ai.core.tools import run_tool
from cad_for_ai.lib.slicers.base import adapter_for
from cad_for_ai.lib.slicers.prusa import ini_text
from cad_for_ai.testing import envelope


def _preset(root: Path, slicer: str) -> Path:
    path = root / "cadforai_profiles" / "slicer" / "program_step.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "kind": "slicer",
        "id": "program_step",
        "slicer": slicer,
        "inherits": f"{slicer}_base",
        "source": "test",
        "settings": {"process": {"post_process": "marker"}},
    }
    path.write_text(json.dumps(data))
    return path


@pytest.mark.parametrize("slicer", ["orca", "prusa"])
@pytest.mark.parametrize("input_name", ["overrides", "process"])
@pytest.mark.parametrize("restricted", [False, True])
def test_program_key_policy_applies_before_cli_or_probe(ws, monkeypatch, slicer, input_name, restricted):
    marker = ws.root / "probe-attempted"
    script = ws.root / "fake_slicer.py"
    script.write_text(f"from pathlib import Path\nPath({str(marker)!r}).touch()\n")
    (ws.root / "cadforai.json").write_text(
        json.dumps({"tools": {slicer: {"exe": sys.executable, "args": [str(script)]}}})
    )
    if input_name == "process":
        path = _preset(ws.root, slicer)
        assert path.relative_to(ws.root).as_posix() in link.restricted_content(ws.root)
        options = {"process": "slicer:program_step"}
    else:
        options = {"overrides": {"post_process": "marker"}}
    monkeypatch.setenv("CADFORAI_ALLOW_SCRIPTS", "1")
    allowed = envelope("slice.config", slicer=slicer, **options)
    assert allowed["ok"], allowed
    if restricted:
        monkeypatch.delenv("CADFORAI_WORKSPACE")
        monkeypatch.setenv("CADFORAI_START_DIR", "-")
        assert link.write_active(ws.root, pid=1, inst="a", app="test", version="1", take=True)
    else:
        monkeypatch.setenv("CADFORAI_ALLOW_SCRIPTS", "0")
    for op, args in [("slice.config", {}), ("slice.run", {"model": "fixture:cube"})]:
        refused = envelope(op, slicer=slicer, **args, **options)
        assert not refused["ok"] and refused["error"]["code"] == "E_SCRIPTS_DISABLED", refused
        assert refused["error"]["param"] == input_name
    assert not marker.exists()


def test_extension_with_custom_program_key(ws):
    class Fake(SlicerAdapter):
        name = "fake"
        program_keys = ("launch_after",)

        def find(self, settings):
            pytest.fail("the adapter must not probe or launch a tool")

    job = SliceJob(
        models=(),
        printer=load_profile("printer:fdm_generic_0.4"),
        material=load_profile("material:pla"),
        overrides={"launch_after": "marker"},
    )
    adapter = Fake()
    adapter.check_programs(job, Settings(allow_scripts=True))
    for disabled, restricted in ((True, False), (False, True)):
        with link.policy(restricted), pytest.raises(CadError) as err:
            run_tool(adapter, job, ctx=SimpleNamespace(settings=Settings(allow_scripts=not disabled)), timeout_s=1)
        assert err.value.code == "E_SCRIPTS_DISABLED" and err.value.param == "overrides"


def test_invalid_ini_setting_name(ws):
    job = SliceJob(
        models=(),
        printer=load_profile("printer:fdm_generic_0.4"),
        material=load_profile("material:pla"),
        overrides={"two\nlines": "x"},
    )
    with pytest.raises(CadError) as err:
        ini_text(adapter_for("prusa").config(job))
    assert err.value.code == "E_PARAM_RANGE"


def test_cli_refusal_has_actionable_error(ws):
    _preset(ws.root, "orca")
    result = subprocess.run(
        [sys.executable, "-m", "cad_for_ai", "slice.config", "process=slicer:program_step"],
        cwd=ws.root,
        check=False,
        capture_output=True,
        timeout=90,
        env={**os.environ, "CADFORAI_ALLOW_SCRIPTS": "0", "CADFORAI_DAEMON": "off"},
    )
    assert result.returncode
    err = json.loads(result.stdout)["error"]
    assert err["code"] == "E_SCRIPTS_DISABLED" and err["param"] == "process" and "post_process" in err["fix"]
