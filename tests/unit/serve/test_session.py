"""The AgentSession engine shared by the MCP and jsonl servers (serve/session.py): workspace decision, find and
describe texts, multi-calls, session defaults, script and plugin policy, confinement, server jobs, runner jobs, and
the first-response workspace note."""

from __future__ import annotations

import json
import textwrap
from pathlib import Path
from typing import Any

import pytest

from cad_for_ai.core.render import estimate_tokens
from cad_for_ai.serve.session import AgentSession, decide_workspace
from cad_for_ai.testing import stub_op


@pytest.fixture
def agent(ws: Any) -> Any:
    session = AgentSession(workspace=ws.root)
    session.start()
    yield session
    session.close()


def _call(session: Any, op: str, params: dict | None = None, **kwargs: Any) -> Any:
    record = session.start_call(op, params, **kwargs)
    assert record.wait(60)
    return json.loads(session.result_text(record))


def test_decide_workspace(ws: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """cad_session's choice beats --ws, which beats CADFORAI_WORKSPACE, which beats discovery from the current
    directory; the home directory gives the per-user default."""
    from cad_for_ai.core import paths

    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    assert decide_workspace(a, b).root == b
    assert decide_workspace(a).root == a
    assert decide_workspace().root == Path(ws.root)
    monkeypatch.delenv("CADFORAI_WORKSPACE")
    monkeypatch.chdir(a)
    assert decide_workspace().root == a
    monkeypatch.chdir(Path.home())
    found = decide_workspace()
    assert found.is_default and found.root == paths.data_dir() / "workspace"


def test_find_texts(agent: Any) -> None:
    """The first answer starts with the workspace line; the namespace map lists counts; words give signature lines;
    an unknown word set says so."""
    first = agent.find("")
    assert first.startswith("workspace: ") and "planned:" in first
    assert "meta 3" in first and "ws 3" in first
    assert estimate_tokens(agent.find("")) <= 350  # the namespace map budget of section 9
    lines = agent.find("free disk space").splitlines()
    assert lines[0].startswith("ws.gc(")
    assert agent.find("qwertyuiop") == "no op matches; cad_find('') lists the namespaces"
    planned = agent.find("heatmap thickness picture", include_planned=True)
    assert "view.heatmap(" in planned and "[planned]" not in planned.split("view.heatmap(", 1)[1].splitlines()[0]


@pytest.fixture
def reserved_view(tmp_path):
    """Simulate the previous contract in a registry where no implementation is installed."""
    from dataclasses import replace

    from cad_for_ai.core.registry import active
    from cad_for_ai.testing.contract import plugin_sandbox

    spec = active().get("view.heatmap")
    with plugin_sandbox(tmp_path, include=["view.ascii"]) as registry:
        registry.register(replace(spec, stability="planned", examples=(), validated_by=()))
        yield registry


@pytest.mark.usefixtures("reserved_view")
def test_find_points_at_planned_ops(agent: Any) -> None:
    """A query that matches only a reserved op says so (with the include_planned call) instead of "no op matches";
    the map's hint for reserved ops is a call that answers differently: with include_planned and no query, the map
    gains a "reserved:" list naming them (view.heatmap among them)."""
    agent.announced = True
    only_planned = agent.find("heatmap")
    assert only_planned.startswith("no shipped op matches; planned: view.heatmap")
    plain = agent.find("")
    assert "cad_find('', include_planned=true)" in plain and "reserved:" not in plain
    assert "[planned]" in agent.find("heatmap", include_planned=True)
    listed = agent.find("", include_planned=True)
    assert "reserved:" in listed
    assert "view.heatmap" in listed.split("reserved:", 1)[1].split()


PACKAGE_OPS = (
    "view.ascii",
    "view.render",
    "view.heatmap",
    "meta.doctor",
    "meta.units",
    "meta.validation",
    "ws.info",
    "ws.models",
    "ws.gc",
)


@pytest.mark.parametrize("name", PACKAGE_OPS)
def test_describe_and_signature_budgets(agent: Any, name: str) -> None:
    """Section 9 budgets for this package's ops: describe <= 350 tokens, signature line <= 40 (estimate_tokens)."""
    from cad_for_ai.core.registry import active

    agent.announced = True
    assert estimate_tokens(agent.describe(name)) <= 350
    entry = next(e for e in active().find(name, planned=True, limit=50) if e.name == name)
    assert estimate_tokens(entry.sig) <= 40


def test_describe_with_schema(agent: Any) -> None:
    """schema=true appends the JSON Schema of the parameters (meta.units: value required, to optional), also while
    the core's own schema rendering fails (core issue impl-agent/C4)."""
    agent.announced = True
    text = agent.describe("meta.units", schema=True)
    line = next(row for row in text.splitlines() if row.startswith("schema   "))
    schema = json.loads(line[len("schema   ") :])
    assert schema["required"] == ["value"] and set(schema["properties"]) == {"value", "to"}


def test_describe_all_examples_preserves_json_and_workspace_context(agent: Any) -> None:
    doc = json.loads(agent.describe("model.info", format="json", examples=True, schema=True))
    assert doc["meta"]["workspace"] == agent.workspace().root.as_posix()
    assert doc["available"] is True and doc["reason"] is None
    assert "model" in doc["parameters"]["required"]
    first, prepared, assembly = doc["examples"]
    assert "setup" not in first and "setup" not in assembly
    assert prepared["setup"][0]["op"] == "model.tag"
    assert prepared["params"]["model"] == "reviewed@v1"
    assert prepared["expect"]["version"] == [1, 0]
    brief = json.loads(agent.describe("model.info", format="json"))
    assert brief["examples"] == [first] and "parameters" not in brief and "meta" not in brief
    text = agent.describe("model.info", examples=True)
    assert text.index("setup    cadforai model.tag") < text.index("example  cadforai model.info model=reviewed@v1")
    assert json.loads(agent.describe("model.info", format="unknown"))["error"]["code"] == "E_PARAM_RANGE"


def test_known_providers_from_the_plugin_index() -> None:
    """A planned op's providers come from the plugin index (section 7.4): install command and kit status; plugins
    implementing other contracts are not listed; the shipped snapshot is read without error."""
    from cad_for_ai.serve.session import known_providers

    index = {
        "plugins": [
            {"name": "femodal", "pypi": "cadforai-femodal", "implements": ["fe.modal"], "kit": "pass"},
            {"name": "other", "pypi": "cadforai-other", "implements": ["cam.face"]},
        ]
    }
    assert known_providers("fe.modal", index) == ["pip install cadforai-femodal (kit pass)"]
    assert known_providers("cam.face", index) == ["pip install cadforai-other"]
    assert known_providers("view.heatmap", index) == []
    assert isinstance(known_providers("view.heatmap"), list)


def test_describe_unknown_op_is_a_small_error(agent: Any) -> None:
    """An unknown op answers an E_OP_UNKNOWN envelope with did_you_mean, within 120 tokens."""
    agent.announced = True
    text = agent.describe("meta.unit")
    env = json.loads(text)
    assert env["error"]["code"] == "E_OP_UNKNOWN" and "meta.units" in env["error"]["did_you_mean"]
    assert estimate_tokens(text) <= 120


def test_multicall_and_defaults(agent: Any) -> None:
    """'meta.units,ws.info' answers a JSON array of two envelopes (value goes to meta.units only); a session default
    to=cm makes 1 in read as 2.54 cm until it is removed again (null)."""
    record = agent.start_call("meta.units,ws.info", {"value": "1 in"})
    assert record.wait(60)
    envs = json.loads(agent.result_text(record))
    assert [e["op"].split("@")[0] for e in envs] == ["meta.units", "ws.info"]
    agent.configure(defaults={"to": "cm"})
    assert _call(agent, "meta.units", {"value": "1 in"})["data"]["value"] == 2.54
    agent.configure(defaults={"to": None})
    assert _call(agent, "meta.units", {"value": "1 in"})["data"]["value"] == 25.4


def test_policies_by_transport(ws: Any) -> None:
    """streamable-http: scripts and workspace plugins off unless allowed; stdio and jsonl: on (settings default)."""
    http = AgentSession(workspace=ws.root, transport="streamable-http")
    assert not http.scripts_allowed() and not http.plugins_allowed()
    allowed = AgentSession(workspace=ws.root, transport="streamable-http", allow_scripts=True, allow_plugins=True)
    assert allowed.scripts_allowed() and allowed.plugins_allowed()
    stdio = AgentSession(workspace=ws.root)
    assert stdio.scripts_allowed() and stdio.plugins_allowed()


def test_http_does_not_load_workspace_plugins(ws: Any) -> None:
    """A workspace plugin file is not loaded by an HTTP session, and is by a stdio session of the same workspace."""
    plugins = Path(ws.root) / "cadforai_plugins"
    plugins.mkdir()
    (plugins / "sessionprobe.py").write_text(
        textwrap.dedent(
            '''
            from cad_for_ai.plugin import Metric, op


            @op("x.sessionprobe.one", version="0.1.0", returns={"one": Metric("count", "one")})
            def one() -> dict:
                """Return one (test plugin)."""
                return {"one": 1}
            '''
        ),
        encoding="utf-8",
    )
    http = AgentSession(workspace=ws.root, transport="streamable-http")
    http.start()
    assert _call(http, "x.sessionprobe.one")["error"]["code"] == "E_OP_UNKNOWN"
    http.close()
    stdio = AgentSession(workspace=ws.root)
    stdio.start()
    assert _call(stdio, "x.sessionprobe.one")["data"]["one"] == 1
    stdio.close()


BUILD = """
from pathlib import Path

Path(__file__).with_name("imported.txt").write_text("plugin code ran", encoding="utf-8")
"""


def _refused(session: Any, op: str, params: dict) -> str | None:
    """The error code start_call raises for a call, or None when it starts."""
    from cad_for_ai.core.errors import CadError

    try:
        record = session.start_call(op, params)
    except CadError as err:
        return err.code
    assert record.wait(60)
    return None


def test_pipeline_plugins_follow_the_plugin_policy(ws: Any) -> None:
    """A pipeline's plugins: list makes design.run import Python files (section 6: over HTTP workspace plugins are
    off unless --allow-plugins; call arguments cannot add plugin paths). Over HTTP without --allow-plugins every
    route is refused with E_SCRIPTS_DISABLED before design.run starts: inline pipeline text (cad_run and a direct
    design.run), a workspace pipeline file, the file named by a nested design.run step, a nested pipeline given by a
    $ reference, design.search; a pipeline without plugins: still runs. Over stdio (plugins allowed) the file and the
    nested routes run, while inline text with plugins: is still refused. design.run is stubbed (WP-pipeline)."""
    root = Path(ws.root)
    (root / "build.py").write_text(BUILD, encoding="utf-8")
    with_plugins = {"cadforai": 1, "name": "p", "plugins": ["build.py"], "steps": {"a": {"op": "meta.units"}}}
    (root / "p.cadforai.json").write_text(json.dumps(with_plugins), encoding="utf-8")
    inline = json.dumps(with_plugins)
    nested = {"n": {"op": "design.run", "with": {"pipeline": "p.cadforai.json"}}}
    dynamic = {"n": {"op": "design.run", "with": {"pipeline": "$vars.file"}}}
    plain = json.dumps({"cadforai": 1, "name": "q", "steps": {"a": {"op": "meta.units"}}})
    with stub_op("design.run", returns={"run": "r:00000005"}), stub_op("design.search", returns={"best": 1}):
        http = AgentSession(workspace=ws.root, transport="streamable-http")
        http.start()
        try:
            from cad_for_ai.core.errors import CadError

            with pytest.raises(CadError) as info:
                http.start_run(inline)
            assert info.value.code == "E_SCRIPTS_DISABLED" and info.value.param == "pipeline"
            assert _refused(http, "design.run", {"pipeline": inline}) == "E_SCRIPTS_DISABLED"
            assert _refused(http, "design.run", {"pipeline": "p.cadforai.json"}) == "E_SCRIPTS_DISABLED"
            assert _refused(http, "design.run", {"steps": nested}) == "E_SCRIPTS_DISABLED"
            assert _refused(http, "design.run", {"steps": dynamic}) == "E_SCRIPTS_DISABLED"
            assert _refused(http, "design.search", {"pipeline": "p.cadforai.json", "var": "x"}) == "E_SCRIPTS_DISABLED"
            assert _refused(http, "design.run", {"pipeline": plain}) is None
        finally:
            http.close()
        stdio = AgentSession(workspace=ws.root)
        stdio.start()
        try:
            assert _refused(stdio, "design.run", {"pipeline": "p.cadforai.json"}) is None
            assert _refused(stdio, "design.run", {"steps": nested}) is None
            assert _refused(stdio, "design.run", {"steps": dynamic}) is None
            assert _refused(stdio, "design.run", {"pipeline": inline}) == "E_SCRIPTS_DISABLED"
        finally:
            stdio.close()
    assert not (root / "imported.txt").exists()


def test_session_workspace_must_be_usable(agent: Any, tmp_path: Path) -> None:
    """cad_session(workspace=...) creates a missing directory and moves there; a path below a file cannot be a
    workspace: an E_PARAM_RANGE envelope on workspace, and the session keeps its previous workspace."""
    before = Path(agent.workspace().root)
    fresh = tmp_path / "new" / "ws"
    text, _ = agent.configure(workspace=str(fresh))
    assert json.loads(text)["workspace"] == fresh.as_posix() and fresh.is_dir()
    blocker = tmp_path / "file.txt"
    blocker.write_text("x", encoding="utf-8")
    text, _ = agent.configure(workspace=str(blocker / "ws"))
    env = json.loads(text)
    assert env["error"]["code"] == "E_PARAM_RANGE" and env["error"]["param"] == "workspace"
    assert Path(agent.workspace().root) == fresh
    agent.configure(workspace=str(before))
    assert Path(agent.workspace().root) == before


def test_http_session_stays_in_its_workspace(ws: Any, tmp_path: Path) -> None:
    """Over HTTP, cad_session may move only inside the start workspace or its settings.allow_roots (file refs are
    confined to them, section 6): another directory is E_PATH_OUTSIDE and the workspace stays; a subdirectory and an
    allow_roots entry are accepted. The answer states whether plugins load."""
    root = Path(ws.root)
    other = tmp_path / "other"
    other.mkdir()
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    config = {"cadforai": 1, "settings": {"allow_roots": [allowed.as_posix()]}}
    (root / "cadforai.json").write_text(json.dumps(config), encoding="utf-8")
    http = AgentSession(workspace=ws.root, transport="streamable-http")
    http.start()
    try:
        env = json.loads(http.configure(workspace=str(other))[0])
        assert env["error"]["code"] == "E_PATH_OUTSIDE" and env["error"]["param"] == "workspace"
        assert Path(http.workspace().root) == root
        answer = json.loads(http.configure(workspace="sub")[0])
        assert answer["workspace"] == (root / "sub").as_posix() and answer["plugins"] is False
        assert json.loads(http.configure(workspace=str(allowed))[0])["workspace"] == allowed.as_posix()
        env = json.loads(http.configure(workspace=str(other))[0])
        assert env["error"]["code"] == "E_PATH_OUTSIDE"
    finally:
        http.close()


@pytest.fixture
def server(ws: Any) -> Any:
    """An HTTP server that several clients use."""
    session = AgentSession(workspace=ws.root, transport="streamable-http")
    session.start()
    yield session
    session.close()


def test_clients_of_one_server_have_their_own_defaults(server: Any) -> None:
    """A 10 mm cube of the default material PLA weighs 1.24 g. After Alice chose steel (7.85 g/cm3) hers weighs
    7.85 g and Bob's still 1.24 g, also when both calls run at the same time. Her choice does not reach the
    process-wide session either."""
    from cad_for_ai.core.execute import session_state

    alice, bob = server.for_client(), server.for_client()
    cube = {"model": "fixture:cube"}
    assert _call(bob, "measure.mass", cube)["data"]["mass_g"] == 1.24
    answer = json.loads(alice.configure(defaults={"material": "material:steel_generic"})[0])
    assert answer["defaults"] == {"material": "material:steel_generic"}
    records = [client.start_call("measure.mass", cube) for client in (alice, bob, alice, bob)]
    assert all(record.wait(60) for record in records)
    masses = [json.loads(record.render(record.future.result(), None))["data"]["mass_g"] for record in records]
    assert masses == [7.85, 1.24, 7.85, 1.24]
    assert json.loads(bob.configure()[0])["defaults"] == {}
    assert "material" not in session_state()[1]


def test_clients_of_one_server_have_their_own_folder(server: Any) -> None:
    """Alice moves to a subfolder. Bob's parts stay where they were, his replies speak of no move, and each client's
    first reply names its own folder. Call threads, jobs and added tools belong to the server."""
    root = Path(server.workspace().root)
    alice, bob = server.for_client(), server.for_client()
    box = {"shape": "box", "size_mm": [1, 2, 3]}
    assert _call(bob, "mesh.primitive", {**box, "save_as": "early"})["meta"]["workspace"] == root.as_posix()
    assert json.loads(alice.configure(workspace="sub")[0])["workspace"] == (root / "sub").as_posix()
    assert _call(alice, "mesh.primitive", {**box, "save_as": "hers"})["ok"]
    later = _call(bob, "measure.volume", {"model": "early"})
    assert later["ok"] and later["data"]["volume_mm3"] == 6 and "warn" not in later
    assert _call(alice, "measure.volume", {"model": "early"})["error"]["code"] == "E_REF_NOT_FOUND"
    assert json.loads(bob.show("hers"))["error"]["code"] == "E_REF_NOT_FOUND"
    names = {c: {row[0] for row in _call(c, "ws.models")["data"]["rows"]["rows"]} for c in (alice, bob)}
    assert names == {alice: {"hers"}, bob: {"early"}}
    alice.configure(expose=["measure.mass"])
    assert bob.exposed == ["measure.mass"] and bob.jobs is alice.jobs and bob.runner is server.runner


def test_a_client_without_a_session_number_cannot_leave_choices_behind(server: Any) -> None:
    """Requests that carry no session number cannot be told apart. A folder or a default from one of them would reach
    the others, so it is refused with a way out; reading the state and adding tools still work."""
    root = Path(server.workspace().root)
    guest = server.for_client(keeps_choices=False)
    for arguments in ({"defaults": {"material": "material:steel_generic"}}, {"workspace": "sub"}):
        error = json.loads(guest.configure(**arguments)[0])["error"]
        assert error["code"] == "E_PARAM_CONFLICT" and error["param"] in arguments and "each call" in error["fix"]
    assert not (root / "sub").exists() and guest.defaults == {}
    state = json.loads(guest.configure(workspace=str(root), defaults={}, expose=["measure.mass"])[0])
    assert state["workspace"] == root.as_posix() and state["exposed"] == ["measure.mass"]


def test_clients_share_the_folder_when_the_server_loads_plugin_files(ws: Any) -> None:
    """Plugin files are loaded for the whole process. A client that moved to another folder would swap the
    operations under the calls of the others."""
    server = AgentSession(workspace=ws.root, transport="streamable-http", allow_plugins=True)
    server.start()
    try:
        error = json.loads(server.for_client().configure(workspace="sub")[0])["error"]
        assert error["code"] == "E_PATH_OUTSIDE" and "--ws" in error["fix"]
        assert not (Path(ws.root) / "sub").exists()
    finally:
        server.close()


def test_a_move_the_agent_asked_for_is_not_blamed_on_the_viewer(agent: Any, tmp_path: Path) -> None:
    """cad_session names the new folder in its own answer. The next reply says nothing about the viewer."""
    assert _call(agent, "meta.units", {"value": "1 in"})["ok"]
    agent.configure(workspace=str(tmp_path / "other"))
    reply = _call(agent, "meta.units", {"value": "2 in"})
    assert reply["ok"] and "warn" not in reply and "workspace" not in reply["meta"]


def test_file_refs_are_confined(ws: Any, tmp_path: Path) -> None:
    """A file outside the workspace is E_PATH_OUTSIDE for a confined session (the MCP and jsonl default) and readable
    for an unconfined one."""
    outside = tmp_path / "outside"
    outside.mkdir()
    stl = outside / "tri.stl"
    stl.write_text(
        "solid t\nfacet normal 0 0 1\nouter loop\nvertex 0 0 0\nvertex 10 0 0\nvertex 0 10 0\nendloop\nendfacet\n"
        "endsolid t\n",
        encoding="utf-8",
    )
    confined = AgentSession(workspace=ws.root)
    confined.start()
    env = _call(confined, "view.ascii", {"model": stl.as_posix()})
    confined.close()
    assert env["error"]["code"] == "E_PATH_OUTSIDE"
    free = AgentSession(workspace=ws.root, confine=False)
    free.start()
    env = _call(free, "view.ascii", {"model": stl.as_posix()})
    free.close()
    assert env["ok"], env


def test_a_server_reads_the_projects_file_when_the_start_folder_has_one_too(
    ws: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The server runs in another folder that holds a 30 mm part.stl. The 10 mm part.stl of the project is read by its
    name, without an error about a file the agent never asked for."""
    start = tmp_path / "start"
    start.mkdir()
    monkeypatch.chdir(start)
    session = AgentSession(workspace=ws.root)
    session.start()
    try:
        for size, folder in ((30, start), (10, Path(ws.root))):
            assert _call(session, "mesh.primitive", {"shape": "box", "size_mm": [size] * 3, "save_as": "cube"})["ok"]
            assert _call(session, "io.write", {"model": "cube", "path": "part.stl"})["ok"]
            if folder != Path(ws.root):
                (Path(ws.root) / "part.stl").rename(folder / "part.stl")
        for params in ({"path": "part.stl", "units": "mm"}, {"path": "./part.stl", "units": "mm"}):
            reply = _call(session, "io.read", params)
            assert reply["ok"], reply
            assert reply["data"]["volume_mm3"] == 1000 and "W_FILE_SHADOWED" not in json.dumps(reply)
        (Path(ws.root) / "part.stl").unlink()
        assert _call(session, "io.read", {"path": "part.stl"})["error"]["code"] == "E_PATH_OUTSIDE"
    finally:
        session.close()


def test_server_jobs(agent: Any) -> None:
    """A call still running is a job: status running, then cancel stops it (E_CANCELLED inside the op), and the
    list names it."""
    import time

    record = agent.start_call("x.servetest.slow", {"steps": 400})
    time.sleep(0.2)
    handle = json.loads(agent.job_handle(record))
    jid = handle["job"]
    assert handle["state"] == "running" and jid.startswith("j:")
    assert json.loads(agent.job(jid, "status"))["state"] in ("running", "cancelling")
    cancelled = json.loads(agent.job(jid, "cancel", 10))
    assert cancelled["state"] in ("cancelled", "cancelling")
    assert record.wait(10)
    final = json.loads(agent.job(jid, "result"))
    assert final["error"]["code"] == "E_CANCELLED"
    listing = json.loads(agent.job("", "list"))
    assert [jid, "x.servetest.slow"] == listing["rows"][0][:2]
    assert json.loads(agent.job("j:ffffffff"))["error"]["code"] == "E_REF_NOT_FOUND"


def test_first_response_states_the_workspace(agent: Any) -> None:
    """meta.workspace appears in the first envelope only; cad_session always states the path."""
    first = _call(agent, "meta.units", {"value": "1 in"})
    second = _call(agent, "meta.units", {"value": "2 in"})
    root = Path(agent.workspace().root).as_posix()
    assert first["meta"]["workspace"] == root and "workspace" not in second["meta"]
    text, added = agent.configure()
    assert json.loads(text)["workspace"] == root and added == []


def test_runner_jobs_through_the_session(agent: Any) -> None:
    """A detached runner job (cadforai --job) of the workspace is waited for by its id like a server job."""
    import cad_for_ai as cad

    env = cad.call("meta.units", value="3 in", job=True, workspace=str(agent.workspace().root))
    jid = env.id
    assert jid.startswith("j:")
    final = json.loads(agent.job(jid, "wait", 120))
    assert final["ok"] and final["data"]["canonical_value"] == 76.2
