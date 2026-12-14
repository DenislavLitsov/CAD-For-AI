# Build, measure and reopen a CAD model

Run a complete local inspection without uploading a file or configuring an AI provider.

## Install from a checkout

This is a development build. From the repository directory, use Python 3.14 with uv.

```sh
uv venv --python 3.14
uv pip install -e ".[mcp]"
```

Activate the environment with `.\.venv\Scripts\Activate.ps1` in PowerShell or
`source .venv/bin/activate` in Bash. Alternatively, prefix commands with `uv run --no-sync` from the
checkout. If your system lacks a compatible B-rep kernel, the mesh example still works.

## Ten commands in an empty project directory

Use an empty folder for this example. The last three commands create and verify a file named `block.stl`.

```sh
cadforai ws init
cadforai ops "wall thickness" --limit 3
cadforai describe mesh.primitive
cadforai mesh.primitive shape=box "size_mm=[10,20,30]" save_as=block
cadforai measure.summary model=block
cadforai measure.mass model=block material=material:pla --fields mass_g
cadforai check.fdm model=block --detail summary
cadforai io.write model=block path=block.stl
cadforai io.read path=block.stl units=mm save_as=roundtrip
cadforai measure.summary model=roundtrip
```

The original and reimported models should each have one closed body, size `[10,20,30]` mm, volume
6,000 mm³ and area 2,200 mm². The PLA profile gives 7.44 g at full density. A real sliced print
can weigh less. The FDM check uses the configured profile. Inspect the result's `verdict`.

## Python equivalent

```python
from math import isclose

from cad_for_ai import call

block = call("mesh.primitive", shape="box", size_mm=[10, 20, 30]).unwrap().models["out"]
mass = call("measure.mass", model=block, material="material:pla").unwrap()
assert isclose(mass.data["mass_g"], 7.44)
print(mass.data["mass_g"], mass.data["com_mm"])
```

## Bring an agent

Use `cadforai init --agents` to add a managed section to `AGENTS.md` and `CLAUDE.md` in a project.
Add `--skill` for a local `.claude/skills/cad-for-ai/SKILL.md`. These commands are optional.
For a connected client see [MCP configuration](domains/agent-interfaces.md).
For the next task see [how to choose a tool](agent-guide.md).
