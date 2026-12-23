# Build, measure and reopen a CAD model

Run a complete local inspection without uploading a file or configuring an AI provider.

## Install the package

With [uv](https://docs.astral.sh/uv/) installed, run these two commands in any folder.

```sh
uv tool install --python 3.14 "cad-for-ai[mcp]"
cadforai connect self-test
```

This includes the browser viewer. If the terminal does not find `cadforai`, run
`uv tool update-shell` and open a new terminal. `uv tool upgrade cad-for-ai` brings the
newest version. This is an alpha version, so check important numbers in a second way.

## Install from a checkout

To change the toolkit itself, use Python 3.14 with uv in the repository directory.

```sh
uv venv --python 3.14
uv pip install -e ".[mcp]"
```

Activate the environment with `.\.venv\Scripts\Activate.ps1` in PowerShell or
`source .venv/bin/activate` in Bash. Alternatively, prefix commands with `uv run --no-sync` from the
checkout. If your system lacks a compatible B-rep kernel, the mesh example still works.

The base package selects the B-rep dependency on Python 3.11 through 3.14 for Windows x64,
Linux x86-64 or ARM64 with compatible manylinux support, and macOS on Intel or Apple Silicon.
This selection follows the [published OCP wheels](https://pypi.org/project/cadquery-ocp-novtk/#files).
The kernel imports OCP directly and currently needs `build123d` 0.14.x. If you have an older
checkout with a different binding installed, rerun the install command above and then run
`cadforai view --self-test` to verify the solid modeling and viewer dependencies.
Python 3.10 uses the mesh workflow by default.

For the optional geometry readers, renderer and general tetrahedral mesher, install
`uv pip install -e ".[all]"`. Use `cadforai ops --all --format json` to check availability
before choosing a workflow. You can also install individual extras such as `.[mcp,usd]`.

- On Linux the B-rep kernel uses system libraries that a server without a desktop may lack.
  On Debian and Ubuntu install `libgl1`, `libx11-6` and `libexpat1`.
- Linux wheels for the IFC reader require glibc 2.31 or newer. On older systems use
  `.[mcp]` and add only the extras your workflow needs.
- On Linux ARM64 the `all` and `dev` extras omit Netgen and select OpenUSD on Python
  3.11 or newer. The [built-in prism mesher](domains/finite-elements.md#choose-the-solver)
  works without Netgen.
- OrcaSlicer, PrusaSlicer and OpenSCAD are separate local applications.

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

## Check an installed wheel

If you are testing a packaged installation, run the following command at the repository root
with the Python executable from its own fresh virtual environment. Use the wheel built with
the web assets. An editable checkout and an installed wheel use different file locations.

```sh
python -I tools/check_install.py
```

The check uses an isolated project and temporary client profile. It reads the bundled
manual, checks the viewer, creates a 10 × 20 × 30 mm block and verifies 6,000 mm³ and
7.44 g at the bundled PLA density. It reopens STL and 3MF, plus STEP when the B-rep
kernel is installed. With the MCP extra it starts a local stdio client using the installed
command after the operation catalog has been populated. It exercises all seven tools,
reads a manual topic, retrieves an operation schema, measures the same block, checks
the result resource against the expected mass, obtains a review prompt and runs a volume
assertion. It then exposes one direct unit conversion and checks both a successful
conversion and the response to a misspelling. This extra tool lives only in that session.
The same check inserts the generated Codex entry into an in-memory TOML example, removes
it and verifies that the original bytes survived. It never edits your settings.

Use `--version VERSION` for a specific package version. Add `--expect-mcp` or
`--no-expect-mcp` to verify the dependency choice. The corresponding kernel checks are
`--expect-brep` and `--no-expect-brep`. The output is JSON and contains no project path.
