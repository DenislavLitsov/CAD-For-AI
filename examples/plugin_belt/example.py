"""Test a custom calculation, supply a reserved interface and load a local rule pack."""

import json
import os
import shutil
import subprocess
import sysconfig
import tempfile
from pathlib import Path


def main():
    source = Path(__file__).resolve().parent
    workspace = Path(tempfile.mkdtemp(prefix="belt-demo-", dir=Path.cwd()))
    plugins = workspace / "cadforai_plugins"
    rules = workspace / "cadforai_profiles" / "rules"
    plugins.mkdir()
    rules.mkdir(parents=True)
    for file in ("belt.py", "drives.py"):
        shutil.copyfile(source / file, plugins / file)
    shutil.copyfile(source / "drive.basic.json", rules / "drive.basic.json")
    cli = Path(sysconfig.get_path("scripts")) / ("cadforai.exe" if os.name == "nt" else "cadforai")

    def run(*args):
        process = subprocess.run(
            [str(cli), *args],
            cwd=workspace,
            encoding="utf-8",
            capture_output=True,
            timeout=120,
            check=False,
            env={**os.environ, "CADFORAI_WORKSPACE": str(workspace)},
        )
        if process.returncode:
            raise RuntimeError(f"{args} failed: {process.stdout} {process.stderr}")
        return json.loads(process.stdout)

    for target in (
        "cadforai_plugins/belt.py",
        "cadforai_plugins/drives.py",
        "cadforai_profiles/rules/drive.basic.json",
    ):
        run("plugin", "test", target)
    belt = run("x.belt.length", "d_small_mm=20", "d_large_mm=40", "center_mm=100")
    args = ("starts=1", "module_mm=2", "d_mm=20", "wheel_teeth=30")
    gear = run("x.drives.reduction", *args)
    builtin = run("std.worm", *args)
    assert gear["data"]["ratio"] == builtin["data"]["ratio"]
    review = run("check.rules", "pack=drive.basic", "model=fixture:cube")
    assert review["verdict"] == "pass"
    return {
        "length_mm": belt["data"]["length_mm"],
        "ratio": gear["data"]["ratio"],
        "provider": gear["op"],
        "rule_verdict": review["verdict"],
        "workspace": workspace.name,
    }


if __name__ == "__main__":
    result = {"ok": True, "recipe": "plugin_belt", "data": main(), "files": []}
    print(json.dumps(result, sort_keys=True, allow_nan=False))
