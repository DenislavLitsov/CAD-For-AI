"""A warm agent follows a viewer only when unpinned and always uses one project per request."""

from __future__ import annotations

import json
import time

import pytest

from cad_for_ai.core import link
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.execute import session_state
from cad_for_ai.core.registry import Registry, use_registry
from cad_for_ai.serve import jsonl
from cad_for_ai.serve.session import AgentSession


def _active(path):
    assert link.write_active(path, pid=1, inst="a", app="test", version="1", take=True)


@pytest.fixture
def projects(tmp_path, monkeypatch):
    monkeypatch.delenv("CADFORAI_WORKSPACE", raising=False)
    monkeypatch.setenv("CADFORAI_START_DIR", "-")
    for name in "ABCD":
        (tmp_path / name).mkdir()
    yield tuple(tmp_path / name for name in "ABCD")
    link.session_stop()


@pytest.fixture
def agent(projects):
    _active(projects[0])
    link.session_start("jsonl")
    agent = AgentSession(transport="jsonl")
    agent.start()
    yield agent
    agent.close()


def _call(agent, **request):
    return jsonl.handle(agent, {"op": "meta.units", "params": {"value": "1 in"}, **request})["out"]


def test_follows_changes_warns_once_and_isolates_results(agent, projects):
    a, b, _, _ = projects
    first = _call(agent)
    assert first["meta"]["workspace"] == a.as_posix()
    assert session_state()[0] is None
    agent.configure(defaults={"to": "cm"})
    assert session_state() == (None, {"to": "cm"})
    _active(b)
    second = _call(agent)
    assert second["meta"]["workspace"] == b.as_posix()
    assert second["data"]["value"] == 2.54
    assert [w["code"] for w in second["warn"]] == ["W_FOLDER_CHANGED"]
    assert a.as_posix() in second["warn"][0]["msg"]
    third = _call(agent)
    assert "workspace" not in third["meta"] and "warn" not in third
    assert json.loads(json.loads(agent.show("ws", "root"))["text"]) == b.as_posix()
    assert _call(agent, cmd="show", ref=first["id"])["error"]["code"] == "E_REF_NOT_FOUND"
    assert link.sessions()[0]["workspace"] == b.as_posix()
    assert link.sessions()[0]["mode"] == "follow"
    _active(a)
    summary = _call(agent, detail="summary")
    assert summary["warn"] == ["W_FOLDER_CHANGED"] and summary["meta"]["workspace"] == a.as_posix()


@pytest.mark.parametrize("kind", ["argument", "env", "start"])
def test_pin_and_follow(projects, monkeypatch, kind):
    a, b, _, d = projects
    if kind == "env":
        monkeypatch.setenv("CADFORAI_WORKSPACE", str(a))
    if kind == "start":
        monkeypatch.setenv("CADFORAI_START_DIR", str(a))
    _active(b)
    session = AgentSession(workspace=a if kind == "argument" else None)
    session.start()
    try:
        assert _call(session)["meta"]["workspace"] == a.as_posix()
        if kind == "start":
            assert _call(session, cmd="session", workspace=str(b))["workspace"] == b.as_posix()
        _active(d)
        assert session.workspace().root == (d if kind == "start" else a)
        assert _call(session)["ok"]
    finally:
        session.close()


def test_choice_cannot_escape_or_move_before_permission(agent, projects):
    a, b, c, d = projects
    target = c / "do not create"
    error = _call(agent, cmd="session", workspace=str(target))
    assert error["error"]["code"] == "E_PATH_OUTSIDE"
    assert not target.exists() and agent.workspace().root == a
    link.clear_active(1, "a")
    assert _call(agent, cmd="session", workspace=str(c))["workspace"] == c.as_posix()
    _active(b)
    for request in ({}, {"cmd": "find"}, {"cmd": "show", "ref": "ws"}):
        assert _call(agent, **request)["error"]["code"] == "E_PATH_OUTSIDE"
    assert agent.chosen == c
    assert _call(agent, cmd="session", workspace=str(b))["workspace"] == b.as_posix()
    assert agent.following and agent.chosen is None
    _active(d)
    assert _call(agent)["meta"]["workspace"] == d.as_posix()


def test_snapshot_including_delayed_response(agent, projects, monkeypatch):
    a, b, _, _ = projects
    old = agent.options

    def move(*args, **kwargs):
        options = old(*args, **kwargs)
        _active(b)
        return options

    monkeypatch.setattr(agent, "options", move)
    record = agent.start_call("meta.units", {"value": "1 in"})
    assert record.wait(60)
    assert json.loads(agent.result_text(record))["meta"]["workspace"] == a.as_posix()
    assert (a / ".cadforai").is_dir() and not (b / ".cadforai").exists()
    assert _call(agent)["meta"]["workspace"] == b.as_posix()


def test_guard_retains_last_if_project_deleted(agent, projects):
    a, b, _, _ = projects
    link.clear_active(1, "a")
    a.rmdir()
    link.publish_viewer({"folder": str(b), "inst": "live"})
    assert _call(agent)["error"]["code"] == "E_WS_GONE"
    assert not a.exists()
    _active(b)
    assert _call(agent)["ok"]


def test_last_ai_once(projects):
    a, _, _, _ = projects
    _active(a)
    link.clear_active(1, "a")
    link.session_start("stdio")
    session = AgentSession()
    session.start()
    try:
        assert _call(session)["warn"][0]["code"] == "W_VIEWER_CLOSED"
        assert "warn" not in _call(session)
    finally:
        session.close()


def test_signed_hint_and_safe_mode(agent, projects, monkeypatch):
    a, _, _, _ = projects
    link.publish_viewer({"inst": "a", "folder": str(a)})
    data = a / ".cadforai" / "viewer"
    data.mkdir(parents=True)
    sel = {"rev": 1, "active": True, "t": time.time() - 3, "items": [{"kind": "face"}]}
    (data / "selection.json").write_text(json.dumps({**sel, "sig": link.sign(sel)}))
    assert "1 face selected" in _call(agent)["meta"]["viewer"]
    assert "viewer" not in _call(agent)["meta"]
    monkeypatch.setenv("CADFORAI_ALLOW_SCRIPTS", "0")
    with pytest.raises(CadError) as err:
        agent.start_call("model.script", {"source": ""})
    assert err.value.code == "E_SCRIPTS_DISABLED" and "Connect your AI" in err.value.fix


def test_trust_change_and_plugin_removal(projects, noisy_plugin_text):
    # This case deliberately reloads the operation registry. Preserve in-memory ops installed
    # by the test runner and by other embedders in the same interpreter.
    with use_registry(Registry(packages=(), plugins=False)):
        _probe_plugin_switch(projects, noisy_plugin_text)


def _probe_plugin_switch(projects, noisy_plugin_text):
    a, b, _, _ = projects
    plugin = a / "cadforai_plugins" / "loud.py"
    plugin.parent.mkdir()
    plugin.write_text(noisy_plugin_text)
    _active(a)
    session = AgentSession()
    session.start()
    request = {"op": "x.loud.speak", "params": {"lines": 0}}
    try:
        first = _call(session, **request)
        assert first["error"]["code"] == "E_OP_UNKNOWN"
        assert first["warn"][0]["code"] == "W_FOLDER_RESTRICTED"
        link.set_trusted(a, True)
        assert _call(session, **request)["ok"]
        link.set_trusted(a, False)
        assert _call(session, **request)["error"]["code"] == "E_OP_UNKNOWN"
        link.set_trusted(a, True)
        assert _call(session, **request)["ok"]
        _active(b)
        assert _call(session, **request)["error"]["code"] == "E_OP_UNKNOWN"
    finally:
        session.close()
