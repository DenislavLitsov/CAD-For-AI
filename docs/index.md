# CAD_For_AI

Build and inspect CAD models locally from **Python, the command line or an MCP client**.
Use this project when you need a 3D file, a measurement you can reproduce, or a check you
can run again after a dimension changes. One operation name and one set of parameters work
across all three interfaces.

An agent can [export STL, slice with OrcaSlicer or PrusaSlicer and inspect G-code through MCP](agent-guide.md#export-stl-slice-and-check-g-code-over-mcp).
The [local viewer](viewer.md#export-or-slice-a-model) offers the same export formats and a slicing preview.

**[Build your first STL](quickstart.md)** · **[Open the viewer](viewer.md)** · **[Connect an AI agent](connect.md)**

**[Find an operation](capabilities.md)** · **[Download the JSON catalog](reference/catalog.json)**

## Start with a question

| Question | Worked example | What to bring back |
| --- | --- | --- |
| What does this STEP part weigh? | [Inspect a solid](recipes/inspect_step.md) | Dimensions, closed bodies, volume, density and mass |
| How can I make a part from a drawing? | [Trace a sketch](recipes/sketch_from_image.md) and [make a bracket](recipes/bracket_cnc.md) | Scale, closed profile and reopened geometry |
| Which bearing, bolt or thread fits? | [Select standard parts](recipes/std_parts.md) and [check a joint](recipes/bolt_fit.md) | Nominal size, limits and load assumptions |
| Where does the model bend under a load? | [Run a beam example](domains/finite-elements.md#review-the-solution-on-a-saved-model) and [inspect the solver field](viewer.md#review-stress-and-displacement) | Model version, loads, constraints, peaks, spacing and uncertainty |
| Will the tolerances add up? | [Evaluate a stack](recipes/stackup.md) | Minimum and maximum gap, distribution assumptions and main contributors |
| Will a mechanism bind? | [Move a hinge](recipes/pip_hinge.md) or [a gear train](recipes/gearbox_motion.md) | Joint range, minimum separation and replay pose |
| Can this shape be fabricated? | [Unfold sheet metal](recipes/sheet_bracket_dxf.md), [check a cut](recipes/laser_box.md), [review a mold](recipes/molding_review.md) | Rule profile, offending geometry, dimensions and export files |
| What will the printer actually do? | [Prepare an enclosure](recipes/enclosure_print.md), [compare slices](recipes/compare_slices.md) or [inspect the printed core](recipes/solid_neck.md) | Slicer settings, toolpaths and evidence at the region of interest |
| What changed in this revision? | [Compare a scan](recipes/scan_deviation.md) and [save a repeatable test](recipes/regression_case.md) | Input versions, alignment, changes and thresholds |
| Can an agent act on a selected face? | [Read a viewer selection](domains/viewer-bridge.md) | A versioned model reference and the actual selection |
| Can I make drawings or paths? | [Create a scaled PDF](domains/sketch-and-drawings.md#issue-a-dimensioned-pdf), [arrange stock](domains/fits-and-cutting.md#nest-several-parts-on-stock) or [verify NC files](domains/cnc-toolpaths.md) | Revision, dimensions, scale, clearance and readback |
| Can I fit hardware or a circuit board? | [Frame, pipe and PCB workflows](domains/frame-pipe-board.md) | Cut settings, hole positions, thickness and path length |
| Can I print a model of a building? | [Construct walls or import IFC](domains/building-models.md) | Scale, component placement, openings and adjusted walls |
| What does manufacturing cost? | [Estimate a print, a machining job or a sheet part](domains/manufacturing-costs.md) | Your rates and currency, measured inputs, assumptions and exclusions |
| Can I automate a project-specific check? | [Search a parameter range](recipes/design_search.md) or [write a plugin](recipes/plugin_belt.md) | Reproducible inputs, passing and failing examples |

## Try a measurement

With the [checkout installed](quickstart.md), run this command in an empty project directory.
The built-in box is 10 × 20 × 30 mm. Its volume is 6,000 mm³. At a supplied density of
2.7 g/cm³ it weighs **16.2 g** as a solid.

```sh
cadforai measure.mass model=fixture:box:x_mm=10,y_mm=20,z_mm=30 density_g_cm3=2.7 --fields mass_g,volume_mm3
```

An MCP client can pass this JSON object to `cad_call`.

```json
{
  "op": "measure.mass",
  "params": {"model": "fixture:box:x_mm=10,y_mm=20,z_mm=30", "density_g_cm3": 2.7},
  "fields": ["mass_g", "volume_mm3"]
}
```

Use [measure.mass](ops/measure.mass.md) for all parameters, return units and tested examples.
An infill pattern changes how much plastic a print uses. For that question, inspect the
[toolpath](domains/gcode-twin.md).

## Know what the answer establishes

- [Read the result](concepts/results-and-verdicts.md) to distinguish execution errors,
  failed checks and missing evidence.
- [Select a feature by name](concepts/model-references.md) and
  [pin a revision](concepts/workspace-and-cache.md) to make the answer reproducible.
- [Choose units and an accuracy model](concepts/units-and-accuracy.md) before comparing a value with a limit.
- [Combine steps and requirements](concepts/pipelines-and-intents.md) to rerun a decision.
- [Troubleshoot unexpected measurements](reference/pitfalls.md) or look up a
  [diagnostic code](errors.md).
- [Review measured examples](validation.md) and [reproduce the agent benchmark](benchmark.md).
  The catalog marks reserved interfaces separately. Use `cadforai ops --all --format json`
  to check availability on the machine that will run the task.

## Read the documentation locally

With an installed package, use the same offline guides from the CLI or as MCP resources.
Run `cadforai docs` for the topic list. The [JSON topic map](reference/topics.json)
links each topic to its Markdown path. Use the exact topic name to read a complete page.

```sh
cadforai docs overview
cadforai docs --search wall thickness --format json --limit 3
cadforai docs measure.thickness
cadforai docs viewer
cadforai docs benchmark
```

In an MCP client, read `cadforai://docs/index`, then `cadforai://docs/overview`
or a single page such as `cadforai://docs/units-and-accuracy`. Search matches all
the requested words, with exact topic names first. A result marked `reserved`
describes an interface that needs a provider.

The [agent guide](agent-guide.md) covers discovery, JSON results and safe retries.
Get the source and examples from the [GitHub repository](https://github.com/DenislavLitsov/CAD-For-AI).
For local search in a browser, build the documentation from the repository root with the
development environment active. Use an empty destination directory.

```sh
uv pip install -e ".[docs]"
python tools/build_site.py --output site
```

Open `site/index.html` directly in a browser. Keep the whole directory together when
moving it. Search, page navigation and downloads work without an internet connection.
Links to the repository and third-party references still require access to those sites.

To make a portable ZIP instead, choose a new file and run
`python tools/build_site.py --archive dist/cad-manual.zip`. Extract the ZIP into
its own folder and open `index.html`. The builder verifies the archive and prints
its SHA-256 digest. The ZIP includes the public Markdown, catalog, search assets,
license notices and agent guides. It does not collect workspaces or client settings.

Try searching for `gcode.fill`. On the operation page, read the required model and
toolpath inputs and check which layers contribute to the minimum. The controls below
the page title let you share that exact topic with another person or an AI.

| Action | What you get |
| --- | --- |
| **Copy for AI** | The full public page as Markdown, including examples, units and limitations. Paste it into the client you choose. |
| **Download Markdown** | A local copy of the same text. Use this to attach one topic to a conversation. |
| **Copy docs command** | The installed CLI lookup, for example `cadforai docs gcode.fill`. You can give that command to an agent with local access. |

If clipboard access is unavailable, the page selects the text for manual copying.
These controls do not contact an AI service or execute a command. Review the copied
text and any project details you intend to add before sending it.

To serve the same folder over local HTTP, use the following command.

```sh
python -m http.server 8000 --bind 127.0.0.1 --directory site
```

Open `http://127.0.0.1:8000/`. Stop the local server with Ctrl+C. To validate a build
without saving it, run `python tools/build_site.py --check`. Each HTML page links to a Markdown
copy. The site root also contains `llms.txt` and `llms-full.txt` for clients that read plain text.
