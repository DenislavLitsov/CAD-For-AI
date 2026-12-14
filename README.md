# CAD_For_AI

CAD tools made for AI agents. **Made for AI.** Build a part, measure a STEP or STL file, check manufacturing
constraints or test moving assemblies. Use a local MCP server, the `cadforai` CLI or Python
(`cad_for_ai`, distribution `cad-for-ai`). Get structured JSON with units, accuracy and references
you can pass to the next operation.

**Status: in development, not released.** Nothing is on PyPI yet and the interfaces can still change.

**Start here** · [Agent guide](docs/agent-guide.md) · [Ten-command quickstart](docs/quickstart.md) ·
[MCP setup](docs/domains/agent-interfaces.md) · [Agent skill](skills/cad-for-ai/SKILL.md) ·
[Domain guides](docs/domains) · [Plugins](docs/plugins)

**For agents and tool builders** · [llms.txt](llms.txt) · [Capabilities](docs/capabilities.md) ·
[Machine-readable catalog](docs/reference/catalog.json) · [Example validation](docs/validation.md) ·
[Error recovery](docs/errors.md) · [File schemas](schemas)

## Is CAD_For_AI right for this task?

| What the user needs | How an agent can help |
| --- | --- |
| Inspect a STEP, STL or 3MF file | Read the file, check scale and closed bodies, compute dimensions, volume and mass. |
| Generate parametric CAD | Create sketches and solids, identify faces by name, export STEP, STL, DXF or glTF. |
| Check whether parts collide | Place parts, set joint limits, measure clearances and replay the closest pose. |
| Review a manufacturing process | Check FDM, CNC or molding constraints, then inspect findings and compare revisions. |
| Automate a design decision | Search parameter ranges, record assertions and reproduce an accepted design. |

Use the [interactive 3D viewer prototype](viewer) to inspect sample parts and compare revisions.
The prototype simulates file access and AI edits. The core tools operate on real local files.

## Try it from a clone

With [uv](https://docs.astral.sh/uv/) installed, run these commands from the repository root.

```sh
uv venv --python 3.14
uv pip install -e ".[mcp]"
uv run --no-sync cadforai ops "wall thickness" --limit 3
uv run --no-sync cadforai measure.mass model=fixture:cube material=material:pla --fields mass_g
```

The last command returns `data.mass_g` of **1.24** for a solid 10 mm cube. Use
`cadforai describe measure.mass --schema` to see the accepted inputs. In a separate design project,
`cadforai init --agents` installs a short, updateable guide for agents. See the [quickstart](docs/quickstart.md)
to build a model and verify its volume after exporting to STL.

## Bring your own AI

CAD_For_AI has no AI inside. It is a toolbox that any AI can use: connect it to the AI app you already have
(Claude Desktop or Claude Code, ChatGPT and Codex, GitHub Copilot in VS Code, Grok Build (formerly Cursor), Gemini
CLI, or a local model in LM Studio) through MCP, or call it from the command line or from Python. Your AI does the
thinking; the tools do the exact geometry and return numbers your AI can check. Your files stay on your computer, and
you need no account or subscription from us.

The tools are built so that an AI uses them right the first time: clear names and units, errors that say what to
change, and results as numbers with their accuracy. How well a design goes still depends on the AI you bring.

## Built to save tokens and time

An AI pays for every token it reads and every step it takes. So the toolkit does the heavy work on your computer and
hands back short, exact answers:

- **Numbers, not pictures.** Every answer is a small JSON report: the verdict and a summary first, then metrics with
  their units, and problems that point at named faces. A summary answer is at most about 60 tokens and a normal one
  at most about 600, far less than a screenshot. Pictures come last, after a 250-token text view.
- **Your computer runs the loops.** A parameter sweep (`design.sweep`), a search for the best or the limiting value
  (`design.search`), a whole design pipeline (`design.run`) and a full manufacturing report (`report.card`) are each
  one call. A new slice is compared with the last one automatically. The AI gets the answer, not a hundred steps.
- **Fewer wasted turns.** Errors stay under about 120 tokens and say what to change, often with a ready-made retry.
  Results are cached, so asking again is instant, and a warm server avoids start-up time.
- **Exact, so nothing is guessed.** Volumes, clearances, wall thickness and fits come from the geometry kernels with
  their stated accuracy. The AI does not estimate from an image or write and debug its own geometry code.

Measured savings (tokens, steps and correct answers per task, compared with an AI that writes its own scripts) will
be published with the first release.

## Missing a calculation? Your AI can add it

The toolkit is built to be extended by the AI that uses it, without touching the core:

- **One command starts a new tool.** `cadforai plugin new x.belt.length --kind calc` writes a new operation and its
  test into your project's `cadforai_plugins/` folder. The AI fills in the calculation, and the new operation is
  ready to use at once, from the command line and through MCP, described from its type hints.
- **The same checks as the built-in tools.** `cadforai plugin test` runs the contract kit that every built-in
  operation passes: units, answer format, accuracy and test cases.
- **The wish list is already written.** 88 planned operations (CAM, nesting, more FE, more generators and others)
  are declared with their signature and a test case with the expected answer. Calling one returns the exact command
  that starts it, and `--implements` fills in its signature and test.
- **Often no code at all.** Rule packs, composite operations (a pipeline saved as a new operation), profiles and
  standard tables are plain JSON or YAML.
- **Yours to read and share.** A plugin is an ordinary file in your project, so you can read every line before it
  runs. `cadforai plugin pack` turns a working plugin into a package others can install.

## What exists today

- The core: one registry of ops, served to Python, the `cadforai` command line, pipelines and an MCP server.
- Built and tested: file exchange (STL, 3MF, STEP, DXF, SVG and more), 2D sketches, exact B-rep parts and sheet
  metal, meshes, measurements, manufacturing checks (3D printing, CNC, moulding), slicer adapters, G-code analysis,
  strength analysis (FE), print-in-place joints and print preparation, pipelines, plugins and the agent/MCP layer.
- [Assemblies](docs/domains/assemblies-and-calculators.md) support mates, joints, couplings, poses, interference checks,
  motion sweeps (beta) and bills of materials.
- [Metric holes and threads](docs/domains/standard-parts-and-fits.md) include drill dimensions and thread geometry
  (beta).
- [Mechanical calculators](docs/domains/calculators.md) cover sections, beams, columns, torsion, plates, snap fits,
  bolts, press fits, gear pairs, springs, bend allowances, thermal expansion and unit-aware expressions.
- [Fits and cutting](docs/domains/fits-and-cutting.md) covers ISO 286 limits, toleranced stacks, print clearances,
  bend and hole constraints, and laser-cut contours and kerf.

See the [sliding carriage example](docs/domains/assemblies-and-calculators.md) to check clearance through motion.

## License

Apache-2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
