"""A warm agent follows a viewer only when unpinned and always uses one project per request."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from cad_for_ai.core import link
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.execute import session_state
from cad_for_ai.core.paths import data_dir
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


def test_first_answer_says_why_it_is_this_folder(projects):
    """An agent starts with a search, a description or cad_session. Each says that the folder is the viewer's and who can
    change it; the calls after it and a change of the project do not repeat it."""
    a, b, _, _ = projects
    for first in ({"cmd": "find", "query": "hexagon nut"}, {"cmd": "session"}, {}, "description"):
        _active(a)
        link.session_start("jsonl")
        session = AgentSession(transport="jsonl")
        session.start()
        try:
            described = first == "description"
            text = session.describe("meta.units", format="json") if described else json.dumps(_call(session, **first))
            assert text.count("W_FOLDER_ASSUMED") == 1 and a.as_posix() in text
            assert "The user chooses another one there" in text
            assert "warn" not in _call(session)
            _active(b)
            assert [w["code"] for w in _call(session)["warn"]] == ["W_FOLDER_CHANGED"]
            assert "warn" not in _call(session)
        finally:
            session.close()


def test_a_client_that_names_the_viewers_folder_is_not_told_nobody_did(projects):
    a, b, *_ = projects
    _active(a)
    session = AgentSession()
    session.start()
    try:
        answer = _call(session, cmd="session", workspace=str(a))
        assert answer["workspace"] == a.as_posix() and "warn" not in answer
        assert session.following and "warn" not in _call(session)
        _active(b)
        assert [w["code"] for w in _call(session)["warn"]] == ["W_FOLDER_CHANGED"]
    finally:
        session.close()


def test_a_session_does_not_move_silently_to_another_folder_than_the_one_asked_for(projects):
    """The home directory and a drive cannot hold a project: the session goes to the per-user default instead. The
    answer says so, also when the session works there already. The calls after it do not repeat it."""
    a, *_ = projects
    default = (data_dir() / "workspace").as_posix()
    session = AgentSession(workspace=a)
    session.start()
    try:
        assert "warn" not in _call(session)
        for asked in (Path.home(), Path.home().anchor, Path.home()):
            answer = _call(session, cmd="session", workspace=str(asked))
            assert answer["workspace"] == default and answer["default"]
            (note,) = answer["warn"]
            assert note["code"] == "W_FOLDER_ASSUMED"
            assert f"cannot hold a project: working in {default} instead" in note["msg"]
            assert "warn" not in _call(session)
        for asked in (default, a):  # these can be had, the per-user default as well
            answer = _call(session, cmd="session", workspace=str(asked))
            assert answer["workspace"] == Path(asked).as_posix() and "warn" not in answer
            assert "warn" not in _call(session)
    finally:
        session.close()


def test_a_server_that_starts_a_project_says_so(projects, monkeypatch):
    """Started in an unmarked folder, the server makes it a project with the first operation, not with a search."""
    a, *_ = projects
    monkeypatch.setenv("CADFORAI_START_DIR", str(a))
    session = AgentSession()
    session.start()
    try:
        assert _call(session, cmd="find", query="hexagon nut").startswith(f"workspace: {a.as_posix()}\n")
        assert not (a / ".cadforai").exists()
        (note,) = _call(session)["warn"]
        assert note["code"] == "W_FOLDER_ASSUMED" and f"new project in {a.as_posix()}" in note["msg"]
        assert "cad_session(workspace=DIR)" in note["msg"]
        assert "warn" not in _call(session)
    finally:
        session.close()


def test_the_cleanup_needs_a_folder_the_client_named(projects):
    """A server that follows the viewer deletes no old versions there. The client can name the folder and repeat the
    call. That holds for this folder only: the session goes on following the viewer."""
    a, b, *_ = projects
    _active(a)
    link.session_start("jsonl")
    agent = AgentSession(transport="jsonl")
    agent.start()
    try:
        error = _call(agent, op="ws.gc", params={"keep_versions": 1})["error"]
        assert (
            error["code"] == "E_WS_NOT_NAMED" and f'session request with "workspace": "{a.as_posix()}"' in error["fix"]
        )
        agent.configure(workspace=str(a))
        assert agent.following and _call(agent, op="ws.gc", params={"keep_versions": 1})["ok"]
        _active(b)
        moved = _call(agent, op="ws.gc", params={"keep_versions": 1})
        assert moved["error"]["code"] == "E_WS_NOT_NAMED" and b.as_posix() in moved["error"]["msg"]
        link.clear_active(1, "a")
        agent.configure(workspace=str(Path.home()))  # cannot hold a project: the per-user default stands in for it
        default = _call(agent, op="ws.gc", params={"keep_versions": 1})["error"]
        assert default["code"] == "E_WS_NOT_NAMED" and (data_dir() / "workspace").as_posix() in default["fix"]
        agent.configure(workspace=str(data_dir() / "workspace"))
        assert _call(agent, op="ws.gc", params={"keep_versions": 1})["ok"]
    finally:
        agent.close()


def test_a_folder_handed_on_to_a_server_is_not_a_named_one(projects, monkeypatch):
    """A design script can start a server. It gets the folder of the call from the toolkit, not from a user."""
    a, *_ = projects
    monkeypatch.setenv("CADFORAI_WORKSPACE", str(a))
    for handed_on in (True, False):
        if handed_on:
            monkeypatch.setenv("CADFORAI_WORKSPACE_ASSUMED", str(a))
        else:
            monkeypatch.delenv("CADFORAI_WORKSPACE_ASSUMED")
        agent = AgentSession(transport="jsonl")
        agent.start()
        try:
            assert _call(agent, op="ws.gc", params={"keep_versions": 1})["ok"] is not handed_on
        finally:
            agent.close()


def test_naming_a_folder_counts_for_the_client_that_did_it(projects):
    """HTTP clients share a server. A cleanup needs the word of the client that asks for it. A client without a session
    number cannot give it: the next request could come from anybody. It is told what does help."""
    a, *_ = projects
    _active(a)
    server = AgentSession(transport="streamable-http")
    server.start()
    cleanup = {"op": "ws.gc", "params": {"keep_versions": 1}}
    try:
        alice, bob = server.for_client(), server.for_client()
        assert f'cad_session(workspace="{a.as_posix()}")' in _call(alice, **cleanup)["error"]["fix"]
        alice.configure(workspace=str(a))
        assert _call(alice, **cleanup)["ok"] and _call(bob, **cleanup)["error"]["code"] == "E_WS_NOT_NAMED"
        fix = _call(server.for_client(keeps_choices=False), **cleanup)["error"]["fix"]
        assert f'start the server with --ws "{a.as_posix()}"' in fix and "cad_session" not in fix
    finally:
        server.close()


def test_every_http_client_is_told_about_the_folder(projects):
    a, *_ = projects
    _active(a)
    server = AgentSession(transport="streamable-http")
    server.start()
    try:
        for client in (server.for_client(), server.for_client()):
            assert [w["code"] for w in _call(client)["warn"]] == ["W_FOLDER_ASSUMED"]
            assert "warn" not in _call(client)
        guests = [_call(server.for_client(keeps_choices=False)) for _ in range(2)]
        assert all(reply["meta"]["workspace"] == a.as_posix() for reply in guests)
        assert "warn" in guests[0] and "warn" not in guests[1]  # nobody knows whether it is the same client
    finally:
        server.close()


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
