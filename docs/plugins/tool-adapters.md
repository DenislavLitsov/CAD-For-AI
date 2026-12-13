# Tool adapters

Every external program (slicers, OpenSCAD, FreeCAD, gmsh, CalculiX, Blender, KiCad, CAM post-processors) runs through
one `ToolAdapter` contract: lookup, version probe, an isolated workdir, an argument list (never a shell string), a
timeout that kills the process tree, exit codes as data, success judged from output files.

```python
from pathlib import Path
from cad_for_ai.plugin import Ctx, Result, ToolAdapter, ToolRun, op, register_tool, run_tool


@register_tool
class GmshTool(ToolAdapter):
    name = "gmsh"  # config tools.gmsh.exe; requirement "tool:gmsh"
    data_file = "gmsh_tool.json"  # exit codes and quirks, next to this module

    def argv(self, job, workdir: Path) -> list[str]:
        (workdir / "in.geo").write_text(job["geo"], encoding="utf-8")
        return ["-3", "in.geo", "-o", "out.msh"]

    def collect(self, run: ToolRun, job) -> dict:
        out = run.workdir / "out.msh"
        if not out.is_file():
            self.fail(run, "out.msh was not written", code="E_TOOL_NO_OUTPUT")
        return {"bytes": out.stat().st_size}


# in an op declared with requires=("tool:gmsh",):
found, run = run_tool(ctx.tool("gmsh"), {"geo": geo}, ctx=ctx, timeout_s=300)
```

- `find(settings)`: config `tools.<name>.exe`, else `executables` on PATH, else `install_paths`. `version(exe)`
  probes once (`version_args`, `version_pattern`).
- `argv` writes the inputs into `workdir` and returns the arguments after the program.
- `collect` judges success from the files; `self.fail(run, msg, code=)` raises E_TOOL_FAILED or E_TOOL_NO_OUTPUT
  with the decoded exit code and the log path.
- Data file: `{"tool", "source", "exit_codes": {"-24": {"code", "msg", "fix"}}, "quirks": {}}`; Windows exit codes
  also match their signed form. Change the data, not the code, when the program changes.
- `private_datadir = True` isolates the program's config directory (slicers); `normalize(name, data)` strips
  volatile bytes before `repeat=2` determinism hashing (W_NONDETERMINISTIC).
- The workdir is temporary: keep outputs with `ctx.out_path(stem, ext)`.
- Without the program a call fails first with E_TOOL_MISSING and its fix; `cadforai doctor` lists every tool. Mark
  tests that run the real program `@pytest.mark.tool`.

Scaffold: `cadforai plugin new x.<plugin>.<op> --kind tool` (an adapter running Python, its data file, a test).
