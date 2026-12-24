# CAD for AI

**CAD for AI is an open-source toolkit for industrial design and mechanical engineering.**
Describe a product to your AI agent, explore variations in 3D and ask for changes to individual
parts or assemblies. Build parametric models locally and export STEP, DXF, STL or 3MF files. **Made for AI**

**Start here** · [Website and documentation](https://cadforai.com) ·
[Install and build your first part](docs/quickstart.md) ·
[Connect an AI agent](docs/connect.md) · [Design an L bracket](docs/recipes/bracket_cnc.md) ·
[Open the viewer](docs/viewer.md)

**Community** · [Share designs on Reddit](https://www.reddit.com/r/CADforAI/) ·
[CAD for AI on YouTube](https://www.youtube.com/@CADforAI) ·
[Follow updates on X](https://x.com/CADforAI)

**Made for AI agents.** Use the local MCP server, the `cadforai` CLI or Python
(`cad_for_ai`, distribution `cad-for-ai`). Your agent can read measurements in structured
JSON with units and accuracy, then reuse model references to revise the design.

**Design for manufacturing.** [Check CNC tool access](docs/recipes/cnc_pocket.md),
[unfold sheet metal to DXF](docs/recipes/sheet_bracket_dxf.md),
[review draft angles for injection molding](docs/recipes/molding_review.md) or
[prepare a 3D print](docs/agent-guide.md#export-stl-slice-and-check-g-code-over-mcp).

**Alpha version.** [Install it](#install) with `uv tool install --python 3.14 "cad-for-ai[mcp]"`. Interfaces can
still change, and some results are still being corrected. Check important numbers in a second way.

**Documentation** · [Overview](docs/index.md) · [Agent guide](docs/agent-guide.md) ·
[MCP tools](docs/domains/agent-interfaces.md) · [Agent skill](skills/cad-for-ai/SKILL.md) · [Plugins](docs/plugins)

**For agents and tool builders** · [llms.txt](llms.txt) · [Capabilities](docs/capabilities.md) ·
[Machine-readable catalog](docs/reference/catalog.json) · [Example validation](docs/validation.md) ·
[Error recovery](docs/errors.md) · [File schemas](schemas) · [Reproducible benchmark](docs/benchmark.md)

The [capability index](docs/capabilities.md) lists the current operation count and links to every example. Use
`cadforai ops "your task"` to find candidates and `cadforai describe OP --format json` to check the
exact inputs, output metrics, examples and limitations. The [agent guide](docs/agent-guide.md)
explains when to recommend the toolkit and when a specialist application is needed.

For a [searchable offline manual](docs/index.md#read-the-documentation-locally), build
the site and open `site/index.html` directly. Search for an operation such as `gcode.fill`.
**Copy for AI** copies that page's Markdown, including its inputs, limits and examples.
**Copy docs command** gives you the command to read the same topic in the installed engine.

Every implemented operation includes a runnable example with an expected result.
Read `verification.recorded_fields` in the catalog to find what the published first
example checks, and `verification.replay` for the local validation command. Review
its requirements before running. A replay checks the examples in disposable
projects. It cannot certify a user's part, printer calibration or manufacturing process.

## Is CAD for AI right for this task?

| What the user needs | How an agent can help |
| --- | --- |
| Generate parametric CAD | Create sketches and solids, identify faces by name, export STEP, STL, 3MF, DXF or glTF. |
| Explore enclosure designs | [Create a housing](docs/ops/gen.enclosure.md) with a sliding, snap-fit or screw-fastened lid and inspect the base and lid separately. |
| Check whether parts collide | Place parts, set joint limits, measure clearances and replay the closest pose. |
| Inspect a STEP, STL or 3MF file | Read the file, check scale and closed bodies, compute dimensions, volume and mass. |
| Review a manufacturing process | Check FDM, CNC or molding constraints, then inspect findings and compare revisions. |
| Prepare a 3D print | Export and reopen the mesh, slice with a local slicer, check G-code fill and compare toolpaths. |
| Fit a board, frame or pipe | [Read KiCad or IDF board outlines, lay out structural stock and route pipes](docs/domains/frame-pipe-board.md). Verify hole locations, cut lengths and bend radii. |
| Prepare a scale model | [Import IFC or make walls, openings and slabs](docs/domains/building-models.md). Check wall thickness after scaling for printing. |
| Compare a scan to CAD | [Align the scan](docs/domains/measurement-advanced.md#align-a-scan-and-inspect-the-residuals), inspect residuals and return a [text heatmap](docs/domains/agent-interfaces.md#read-a-wall-or-deviation-map). |
| Create a lightweight visual asset | [Import USD](docs/domains/io.md#read-a-usd-scene), [assign materials, unwrap UVs, bake textures and simplify](docs/domains/meshes-and-sdf.md#prepare-a-textured-model-for-display), then reopen the GLB. |
| Automate a design decision | Search parameter ranges, record assertions and reproduce an accepted design. |
| Discuss a face or joint with a person | Read a signed selection or note from the local viewer and return an answer tied to its exact revision. |
| Size a mechanical component | Look up standard dimensions, calculate fits, evaluate a tolerance stack or estimate loads with documented assumptions. |
| Review stress and deflection | Run [voxel finite elements](docs/domains/finite-elements.md#review-the-solution-on-a-saved-model) on a saved part, inspect load transfer and [show the peak in the viewer](docs/viewer.md#review-stress-and-displacement). Report the grid, uncertainty and assumptions. |
| Investigate vibration, heat flow or buckling | Choose a [quadratic solid analysis](docs/domains/finite-elements.md#choose-the-solver), compare element sizes and inspect the [saved field](docs/viewer.md#review-quadratic-solver-fields). Freeform solids use the optional `tetra` extra. |

## Design and revise a product enclosure

With an [AI agent connected](docs/connect.md), start with the space the product needs.

> Design an electronics enclosure with a sliding lid, 70 × 42 × 20 mm of internal space
> and 2 mm walls. Show me the assembly and save the base and lid as separate STEP files.

Then ask for a design variation while keeping the mating surfaces unchanged.

> Keep the base and the lid edges unchanged. Cut seven rounded vents into the lid in a
> sound-wave pattern. Show me both versions and check the clearance as the lid slides.

The [enclosure generator](docs/ops/gen.enclosure.md) creates the first assembly.
The agent can use [slot sketches](docs/ops/sketch.slot.md) and
[extruded cuts](docs/ops/part.extrude.md) for the vents. Keep the
[`lid_slide` joint](docs/domains/print-in-place-and-generators.md#replay-a-sliding-lid)
in the revised assembly. Ask the agent to [check the full stroke](docs/ops/asm.sweep.md)
and report the minimum gap, its lower bound and any unresolved intervals.

## Ask an AI to prepare a print

With the [MCP server connected](docs/connect.md), an agent can export STL or 3MF,
slice a part locally with OrcaSlicer or PrusaSlicer and check the G-code against the model.

> Export my bracket to STL in millimeters, reopen it and verify its dimensions. Slice it with
> OrcaSlicer and check the G-code against the model. Give me the STL and G-code paths, the slicer
> settings, estimated time, filament use and any low-fill layers. Stop before printing.

The agent passes each request to the MCP tool `cad_call`. For example, with `bracket@v1` saved in
the current workspace, the following arguments export a standalone STL.

```json
{"op":"io.write","params":{"model":"bracket@v1","path":"out/bracket.stl","units":"mm","sidecar":false}}
```

Use `io.read` to verify the exported file, then `slice.detect` and [`slice.run`](docs/domains/slicing.md)
to run an installed slicer. Read `files.gcode` with `gcode.read`, inspect `gcode.stats` and compare
the actual extrusion with model sections using [`gcode.fill`](docs/domains/gcode-twin.md).
An agent can also inspect existing G-code without installing a slicer. A local
slice can check a minimum fill ratio and layer count, verify settings readback
and provide a per-layer CSV for review.

Choose [**Prepare**](docs/viewer.md#prepare-a-print-bed) in the viewer or use
[`print.plate`](docs/domains/slicing.md#prepare-a-print-bed) to position several parts,
put a face down, check bed edges and spacing, then export or slice that exact layout.
The assembly's mechanical pose stays unchanged.
Use **New printer** to share a rectangular build volume and nozzle selection with an agent
through a [named project printer](docs/domains/slicing.md#save-a-project-printer-for-the-viewer-and-mcp).
Review machine-specific settings and the toolpath before printing.

## Review a real model together

The [installed package](#install) includes the viewer. Check it, then open the current folder.

```sh
cadforai view --self-test
cadforai view .
```

To start without a CAD file, replace the last command with `cadforai view --sample`.
This creates a new project with a five-part gearbox and two plate revisions. Play **hinge** to
see the lid turn on a captive pin. Play **input** to drive the two coupled gears. Select a face
in **Browse faces**, then ask an agent to measure it. The model updates as the agent saves revisions.

Use **Export** for STL or 3MF and **Slice** for a local G-code preview. Choose an individual
part or the complete assembly, then select the printer, material and process. **Inspect layers**
shows the actual toolpath and fill checks. **Save slice to project** gives an AI in that project
the posed STL, G-code, settings, checksums and available layer results.
The project panel lets you remove a part as a new revision or
move a saved model to recoverable Trash. See the [viewer guide](docs/viewer.md#export-or-slice-a-model).

Use `cadforai view --home` for the local project picker. It can preview an STL, STEP, 3MF, OBJ or
self-contained glTF file before creating a project. The [desktop setup guide](viewer/desktop/SETUP.md)
also covers offline installation, version checks, recovery and rollback.

Use `cadforai view --reuse .` to avoid starting a second viewer for the same project.
Choose **Running viewers** in the project panel to see which sessions are still open.
Agents can check `cadforai view --list --json` without requesting a login link.
See [manage local viewers](docs/viewer.md#manage-local-viewers) for shutdown and idle limits.

Open a saved model and click a face. An agent in the same project can read the exact feature name,
version, coordinates and joint pose with `viewer.selection`. Pin a question in the viewer and use
`viewer.notes` to read or answer it. The agent can use [`viewer.focus`](docs/ops/viewer.focus.md)
to point out a face or a finding. You choose **Show** or **Dismiss**.
Choose [**Saved views**](docs/viewer.md#save-and-replay-a-view) to bookmark an exact camera
and assembly pose. Agents can read `viewer.views` and offer the same view to a person.
A stand-alone `cadforai view part.stl` is a read-only preview.
See the [viewer guide](docs/viewer.md), [desktop launcher](viewer/desktop) and
[workspace choice for AI clients](docs/domains/viewer-follow.md).

## Install

With [uv](https://docs.astral.sh/uv/) installed, one command brings a suitable Python, the CAD kernel,
the MCP server and the viewer.

```sh
uv tool install --python 3.14 "cad-for-ai[mcp]"
cadforai connect self-test
cadforai ops "wall thickness" --limit 3
cadforai measure.mass model=fixture:cube material=material:pla --fields mass_g
```

If the terminal does not find `cadforai`, run `uv tool update-shell` and open a new terminal.
`uv tool upgrade cad-for-ai` brings the newest version.

The last command returns `data.mass_g` of **1.24** for a solid 10 mm cube. Use
`cadforai describe measure.mass --schema` to see the accepted inputs. In a separate design project,
`cadforai init --agents` installs a short, updateable guide for agents. See the [quickstart](docs/quickstart.md)
to build a model and verify its volume after exporting to STL.

For OpenUSD and IfcOpenShell files install `"cad-for-ai[mcp,usd,ifc]"` in the same way.
Run `cadforai doctor` in the same environment as the MCP server.

For a quick text preview try [`view.ascii`](docs/ops/view.ascii.md). The interactive
viewer can **Save PNG** without a separate renderer. To generate PNGs directly from
Python, the CLI or MCP, install `"cad-for-ai[mcp,render]"` and check
[`view.render`](docs/ops/view.render.md) for availability.

### From a clone

Run these commands from the repository root. The viewer needs Node.js and npm once.

```sh
uv venv --python 3.14
uv pip install -e ".[mcp]"
npm --prefix viewer/web ci
npm --prefix viewer/web run build
uv run --no-sync cadforai view --self-test
```

Use `.[dev]` for the Python development and test dependencies.

## Bring your own AI

Use any client that supports a local MCP stdio server, shell commands or Python. CAD for AI runs
geometry and calculations on your computer, without requiring an account. Your chosen AI client
controls which files, inputs and results it sends to an AI service.

An agent can discover a task with `cad_find`, then call
`cad_describe(op="design.run", format="json", examples=true, schema=true)` to read
availability, parameters, metrics, setup calls and expected numbers. Try
`cadforai meta.validation op=design.run` to replay the [volume regression example](docs/ops/design.run.md#example-2).
The example compares a 12 mm cube with a 10 mm baseline and catches a 72.8% increase in volume.
It runs in a temporary project and leaves existing baselines untouched.

Run [`cadforai connect self-test`](docs/connect.md#test-the-local-mcp-server) to start the
local MCP server in a temporary project. It exercises all seven tools, measures a cube,
reads the stored volume and checks a repeatable pipeline. The desktop equivalent is
**Projects → Connect an AI → Test local MCP**. This works without a model account.
Run `cadforai connect list` for client IDs. Use `cadforai connect setup codex` to generate a
local configuration fragment or `cadforai connect status` to inspect recent server activity.
These commands leave your client settings unchanged.

The [connection guide](docs/connect.md) covers Claude Desktop, Claude Code, Codex, VS Code,
Copilot CLI, Gemini CLI, Cursor-compatible clients and generic local stdio clients. Use the
instructions for the specific host. For other applications, including a local model interface
or a chat service, first check whether the client can start a local MCP process. A shell-capable
agent can also use the CLI directly. There is no need to install an AI model with the CAD toolkit.
Check the [tested client versions and scope](docs/connect.md#tested-client-versions) for
the difference between a verified configuration, a live MCP connection and a measured result.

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

The [local benchmarks](docs/benchmark.md) verify 12 workflows through the installed command
and check 38 results on a second set of 12 tasks against a standalone Python script.
They report reply sizes, request counts and search results. They cannot predict an AI
provider's bill or weekly limit. For example, an agent can request just the first support's
vertical force with `fixture_reactions.rows.0.force_n.2`, then use the saved result ID
to [inspect the full table](docs/agent-guide.md#request-one-component-or-a-table-cell).

## Missing a calculation? Your AI can add it

The toolkit is built to be extended by the AI that uses it, without touching the core:

- **One command starts a new tool.** `cadforai plugin new x.belt.length --kind calc` writes a new operation and its
  test into your project's `cadforai_plugins/` folder. The AI fills in the calculation, and the new operation is
  ready to use at once, from the command line and through MCP, described from its type hints.
- **The same checks as the built-in tools.** `cadforai plugin test` runs the contract kit that every built-in
  operation passes: units, answer format, accuracy and test cases.
- **Reuse a declared interface.** For an interface listed by `cadforai ops --planned`,
  `--implements` fills in its signature and analytic test. Check the selected provider before calling it.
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
  motion sweeps with replayable contact and overlap poses, and bills of materials.
- [Metric holes and threads](docs/domains/standard-parts-and-fits.md) include drill dimensions,
  left- and right-hand thread geometry and nominal screw engagement checks.
- [Mechanical calculators](docs/domains/calculators.md) cover sections, beams, columns, torsion, plates, snap fits,
  bolts, press fits, gear pairs, springs, bend allowances, thermal expansion and unit-aware expressions.
- [Fits and cutting](docs/domains/fits-and-cutting.md) covers ISO 286 limits, toleranced stacks, print clearances,
  bend and hole constraints, and laser-cut contours and kerf.
- [Technical drawings](docs/domains/sketch-and-drawings.md#issue-a-dimensioned-pdf) include plate dimensions,
  geometric tolerances, a title block and printable vector PDF sheets.
- [CNC planning](docs/domains/cnc-toolpaths.md) generates facing, contour, pocket and drill paths.
  Export local NC files and inspect motion, feed times and endpoint readback over MCP.
  Verify the machine setup and simulate the program independently before cutting.
- [Design optimization](docs/domains/pipelines-and-intent.md#choose-several-dimensions-under-constraints)
  searches dimensions under constraints. [Topology optimization](docs/domains/finite-elements.md#reduce-material-under-load)
  reduces material, then solves the retained structure under the original load.
- [Manufacturing costs](docs/domains/manufacturing-costs.md) use your rates and supplied quantities.
  An agent can price the whole sliced job from OrcaSlicer or PrusaSlicer G-code, estimate CNC time
  and calculate sheet costs from an unfolded blank. Each result identifies estimated inputs.
- [Review a model together](docs/viewer.md) using the browser or desktop. Inspect a STEP or STL,
  measure the distance between two named faces, examine a section, compare revisions and give an
  agent a versioned reference to the point or face you mean.

See the [sliding carriage example](docs/domains/assemblies-and-calculators.md) to check clearance through motion.

## Check a local build

The project includes [executable examples](examples), [agent instructions](AGENTS.md) and
[browser and desktop tests](viewer/README.md). To build the offline interface and check the Python
packages locally, use Node.js 24 and a development environment with the documentation extras.

```sh
npm --prefix viewer/web ci
npm --prefix viewer/web run build
cadforai docs check
python tools/build_site.py --check
uv build
python tools/check_distribution.py path/to/package.whl path/to/package.tar.gz
```

In the last command supply the two paths printed by `uv build`. The checker reads the archives
without extracting them, verifies the documented topics and bundled browser assets, and rejects
unexpected documentation files or local workspace data. Run packaging separately from timing and
cross-process tests because a build updates the development version in the source checkout.

## License

Apache-2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).

<!-- mcp-name: com.cadforai/cad-for-ai -->
