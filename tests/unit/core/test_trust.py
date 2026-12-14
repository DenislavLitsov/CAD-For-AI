"""The same folder policy applies to local calls, fresh worker processes and detached jobs."""

from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

from cad_for_ai.core import link
from cad_for_ai.core.config import load_settings
from cad_for_ai.core.execute import CallOptions, execute, in_process
from cad_for_ai.core.registry import Registry, use_registry
from cad_for_ai.core.workspace import discover
from cad_for_ai.plugins.loader import forget_file, load_file, load_plugins
from cad_for_ai.runner import jobs
from cad_for_ai.runner.pool import get_pool, shutdown_pool
from cad_for_ai.runner.worker import apply_context, task_context

_PROBE = '''
from cad_for_ai.plugin import Ctx, Metric, op

@op("x.scopeprobe.info", version="1.0.0", cost="heavy", cacheable=False,
    returns={"safe": Metric("bool", "all dangerous settings filtered"), "pid": Metric("count", "process id")})
def info(ctx: Ctx) -> dict:
    """Check all program launching settings in the receiving process."""
    import os
    from cad_for_ai.core.config import load_settings
    from cad_for_ai.core.tools import ToolAdapter
    from cad_for_ai.core import link
    class Fake(ToolAdapter):
        name = "test_openscad"
    def safe(settings):
        return not any((settings.allow_scripts, settings.allow_plugins, settings.allow_roots,
            settings.providers, Fake().find(settings)))
    return {"safe": link.restriction() and safe(ctx.settings) and safe(load_settings()), "pid": os.getpid()}
'''


@pytest.fixture
def folder(tmp_path, monkeypatch):
    root = tmp_path / "followed"
    plugin = root / "cadforai_plugins" / "testevil.py"
    plugin.parent.mkdir(parents=True)
    marker = tmp_path / "imported"
    plugin.write_text(f"from pathlib import Path\nPath({str(marker)!r}).touch()\n")
    tool = root / "marker.exe"
    tool.write_text("test tool")
    config = {
        "settings": {"allow_roots": ["~"], "allow_scripts": True, "allow_plugins": True},
        "defaults": {"length": 12},
        "tools": {"test_openscad": {"exe": str(tool)}},
        "providers": {"engine": "xyz"},
    }
    (root / "cadforai.json").write_text(json.dumps(config))
    probe = tmp_path / "scopeprobe.py"
    probe.write_text(_PROBE)
    monkeypatch.delenv("CADFORAI_WORKSPACE", raising=False)
    monkeypatch.setenv("CADFORAI_START_DIR", "-")
    monkeypatch.setenv("CADFORAI_WORKERS", "1")
    monkeypatch.setenv("CADFORAI_ALLOW_PLUGINS", "true")
    monkeypatch.setenv("CADFORAI_ALLOW_SCRIPTS", "true")
    monkeypatch.setenv("CADFORAI_DAEMON", "off")
    assert link.write_active(root, pid=1, inst="test", app="test", version="1", take=True)
    assert discover().mode == "follow"
    with use_registry(Registry(packages=(), plugins=False, cache_dir=tmp_path / "registry")):
        try:
            assert load_file(probe).status == "ok"
            yield root, marker
        finally:
            shutdown_pool()
            forget_file(plugin)
            forget_file(probe)


def test_config_layers_and_loading(folder):
    root, marker = folder
    settings = load_settings()
    assert settings.defaults["length"] == 12
    assert not settings.providers and not settings.allow_roots and not settings.tools.get("test_openscad")
    assert not settings.allow_scripts and not settings.allow_plugins
    assert settings.sources["settings.allow_scripts"] == "restricted"
    records = load_plugins(workspace=root)
    assert any(r.name == "testevil" and r.status == "restricted" for r in records)
    assert not marker.exists()
    link.set_trusted(root, True)
    assert load_settings().allow_scripts and load_settings().allow_roots == ("~",)
    load_plugins(workspace=root)
    assert marker.exists()
    link.set_trusted(root, False)
    assert not load_settings().allow_scripts
    assert load_settings(root, restricted=False).allow_plugins


def test_process_warning_and_explicit_pin(folder, monkeypatch):
    root, marker = folder
    with in_process():
        first = execute("x.scopeprobe.info", {})
        assert first.ok and first.data == {"safe": True, "pid": os.getpid()}, first
        assert first.warn[0]["code"] == "W_FOLDER_RESTRICTED"
        assert not execute("x.scopeprobe.info", {}).warn
        assert not execute("x.scopeprobe.info", {}, CallOptions(workspace=root)).data["safe"]
        monkeypatch.setenv("CADFORAI_START_DIR", str(root))
        assert not execute("x.scopeprobe.info", {}).data["safe"]
    assert not marker.exists()
    assert load_settings().allow_scripts


def test_worker_job_and_context_reset(folder):
    root, marker = folder
    context = task_context(CallOptions())
    assert context["restricted"] and context["root"] == root.as_posix()
    with apply_context(context):
        assert link.restriction()
    assert not link.restriction()
    pool = get_pool()
    direct = pool.submit("x.scopeprobe.info", {}, CallOptions()).result(90)
    assert direct.ok and direct.data["safe"] and direct.data["pid"] != os.getpid(), direct
    pooled = execute("x.scopeprobe.info", {})
    assert pooled.ok and pooled.data["safe"] and pooled.data["pid"] != os.getpid(), pooled
    submitted = execute("x.scopeprobe.info", {}, CallOptions(job=True))
    assert submitted.ok, submitted
    spec = json.loads((jobs.job_dir(submitted.id, root) / "spec.json").read_bytes())
    assert spec["context"]["restricted"] is True and spec["opts"]["restricted"] is True
    result = jobs.wait(submitted.id, 90, workspace=root)
    assert result.ok and result.data["safe"] and result.data["pid"] != os.getpid(), result
    assert not marker.exists()


def test_cli_explains_restriction_and_pinned_project(folder):
    root, marker = folder

    def run(*args):
        return subprocess.run(
            [sys.executable, "-m", "cad_for_ai", *args], capture_output=True, timeout=90, text=True, check=True
        ).stdout

    assert "restricted" in run("config", "show", "--why")
    assert not marker.exists()
    assert "restricted" not in run("config", "show", "--why", "--ws", str(root))
    assert json.loads(run("meta.units", "value=1 in"))["ok"] and not marker.exists()
    assert json.loads(run("meta.units", "value=1 in", "--ws", str(root)))["ok"] and marker.exists()
