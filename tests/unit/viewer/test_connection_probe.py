"""An engine check uses a fresh stdio workspace and never reports project or client details."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from cad_for_ai.viewer import connection_probe as check


class Client:
    def __init__(self, change=""):
        self.change = change
        self.polls = 0

    async def initialize(self):
        return None

    async def list_tools(self):
        expected = check._REQUIRED - ({"cad_job"} if self.change == "listing" else set())
        return SimpleNamespace(tools=[SimpleNamespace(name=name) for name in sorted(expected)])

    async def call_tool(self, name, args):
        def answer(data):
            value = data if isinstance(data, str) else json.dumps(data)
            return SimpleNamespace(is_error=self.change == "error", content=[SimpleNamespace(text=value)])

        if name == "cad_show" and args["ref"] == "ws":
            assert args["path"] == "root"
            return answer({"text": json.dumps("/elsewhere" if self.change == "folder" else "/temporary")})
        if name == "cad_session":
            assert args == {}
            return answer({"workspace": "/other" if self.change == "session" else "/temporary"})
        if name == "cad_find":
            assert args["limit"] == 3
            return answer("other()" if self.change == "search" else "measure.summary(model)")
        if name == "cad_describe":
            assert args["schema"] and args["format"] == "json"
            return answer(
                {
                    "name": "measure.summary",
                    "available": self.change != "availability",
                    "parameters": {"properties": {}},
                }
            )
        if name == "cad_show":
            assert args == {"ref": "r:01234567", "path": "data.volume_mm3"}
            return answer({**args, "pages": 1, "text": "1001" if self.change == "stored" else "1000"})
        if name == "cad_run":
            assert args["steps"]["cube"]["assert"] == ["volume_mm3 == 1000"]
            if self.change == "delayed_pipeline":
                return answer({"job": "j:bacabaca"})
            return answer({"ok": True, "verdict": "fail" if self.change == "pipeline" else "pass"})
        if name == "cad_job" and args["action"] == "list":
            return answer({"cols": ["job", "op", "state"], "rows": {} if self.change == "jobs" else []})
        if name == "cad_job" and self.change == "delayed_pipeline":
            assert args["action"] == "wait" and args["job"] == "j:bacabaca"
            self.polls += 1
            return answer({"ok": True, "verdict": "pass"})
        if name == "cad_call":
            assert args["op"] == "measure.summary" and args["params"] == {"model": "fixture:cube"}
            if self.change == "delayed":
                return answer({"job": "j:12345678"})
        else:
            assert name == "cad_job" and args["action"] == "wait" and args["job"] == "j:12345678"
            self.polls += 1
        data = {"units": "mm", "size_mm": [10, 10, 10], "volume_mm3": 1000, "watertight": True, "bodies": 1}
        if self.change == "units":
            data["units"] = "inch"
        if self.change == "mass":
            data["volume_mm3"] = 0
        if self.change == "valid":
            data["watertight"] = 1
        if self.change == "body":
            data["bodies"] = True
        if self.change == "length":
            data["size_mm"][2] = 9
        return answer({"id": "bad" if self.change == "id" else "r:01234567", "ok": True, "data": data})


@pytest.mark.parametrize(
    "change,step",
    [
        ("listing", "tools"),
        ("folder", "workspace"),
        ("session", "workspace"),
        ("error", "workspace"),
        ("availability", "discovery"),
        ("search", "discovery"),
        ("units", "measurement"),
        ("mass", "measurement"),
        ("length", "measurement"),
        ("valid", "measurement"),
        ("body", "measurement"),
        ("id", "measurement"),
        ("stored", "stored_result"),
        ("pipeline", "pipeline"),
        ("jobs", "jobs"),
    ],
)
def test_bad_proof_stops_at_its_stage(change, step):
    report = {}
    with pytest.raises(ValueError):
        asyncio.run(check._exercise(Client(change), Path("/temporary"), report))
    assert report["step"] == step and "stored" not in report


@pytest.mark.parametrize("change", ["delayed", "delayed_pipeline"])
def test_a_deferred_result_is_polled_once(change):
    client = Client(change)
    report = {}
    asyncio.run(check._exercise(client, Path("/temporary"), report))
    assert client.polls == 1 and report["volume_mm3"] == 1000 and report["tools"] == 7
    assert report["stored"] and "r:01234567" not in str(report)
    assert report["verified_tools"] == 7 and report["pipeline"] == "pass"


def test_temporary_environment_does_not_inherit_the_project_or_executable_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("CADFORAI_WORKSPACE", "private project")
    monkeypatch.setenv("CADFORAI_ALLOW_PLUGINS", "1")
    monkeypatch.setenv("CADFORAI_ALLOW_SCRIPTS", "1")
    monkeypatch.setenv("UNRELATED_SECRET", "private value")
    env = check._environment(tmp_path, {"env": {"CADFORAI_CLIENT": "generic"}})
    for key in ["CADFORAI_WORKSPACE", "HOME", "APPDATA", "LOCALAPPDATA", "USERPROFILE", "XDG_CONFIG_HOME", "TMP"]:
        assert Path(env[key]).parent == tmp_path
    assert env["CADFORAI_ALLOW_PLUGINS"] == env["CADFORAI_ALLOW_SCRIPTS"] == "0"
    assert "private value" not in str(env) and "private project" not in str(env)


@pytest.mark.parametrize(
    "phase,exception,code",
    [
        ("dependencies", ImportError, "E_DEP_MISSING"),
        ("tools", ValueError, "E_TOOL_FAILED"),
        ("initialize", TimeoutError, "E_TIMEOUT"),
    ],
)
def test_failed_checks_do_not_echo_subprocess_output_or_paths(monkeypatch, phase, exception, code):
    pytest.importorskip("anyio")

    async def failed(report, timeout, errors):
        report["step"] = phase
        raise exception("file name and confidential settings")

    monkeypatch.setattr(check, "_session", failed)
    proof = check.run_check()
    assert not proof["ok"] and proof["step"] == phase
    assert proof["error"]["code"] == code and proof["error"]["fix"]
    assert "confidential" not in str(proof)


@pytest.mark.parametrize("present", [False, True])
def test_unavailable_sdk_distinguishes_missing_from_broken(present, monkeypatch):
    from cad_for_ai.mcp import dependency

    async def failed(*args):
        raise ImportError("private path and client details")

    monkeypatch.setattr(check, "_session", failed)
    monkeypatch.setattr(dependency, "installed", lambda: present)
    monkeypatch.setattr(dependency, "version", lambda _: "1.21.0" if present else "1.21.0+private")
    proof = check.run_check()
    assert not proof["ok"] and proof["step"] == "dependencies"
    assert proof["error"]["code"] == "E_DEP_MISSING"
    assert proof["dependency"] == ("import_failed" if present else "missing")
    assert proof.get("sdk") == ("1.21.0" if present else None)
    assert ("Repair" in proof["error"]["fix"]) == present
    assert "private" not in str(proof)
