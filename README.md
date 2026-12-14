# CAD_For_AI

CAD tools made for AI agents. Exact B-rep and mesh modelling, 2D sketches, measurements, manufacturing
checks, assemblies, metric holes and threads, slicing, G-code analysis and FE. Every tool returns compact JSON numbers, so an agent works
with numbers instead of pictures. 3D printing is one domain among many.

**Status: in development, not released.** Nothing is on PyPI yet and the interfaces can still change. A live 3D
viewer, for the humans who watch their AI work, is planned.

- Docs for AI readers: [docs/domains](docs/domains) (what each part of the toolkit does) and
  [docs/plugins](docs/plugins) (how to extend it).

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
- [Assemblies](docs/domains/assemblies-and-calculators.md) support joints, couplings, poses, interference checks,
  motion sweeps (beta) and bills of materials.
- [Metric holes and threads](docs/domains/standard-parts-and-fits.md) include drill dimensions and thread geometry
  (beta).

## Try it from a clone

```
uv venv --python 3.14
uv pip install -e ".[dev]"
cadforai ops
cadforai std.hole_spec size=M6 kind=tap
cadforai asm.sweep asm=fixture:asm_hinge joint=hinge "range_deg=[0,90]"
```

The hinge starts in contact. The sweep can report `incomplete` when it cannot rule out a collision between samples.
See the [sliding carriage example](docs/domains/assemblies-and-calculators.md) for a positive clearance.

## License

Apache-2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
