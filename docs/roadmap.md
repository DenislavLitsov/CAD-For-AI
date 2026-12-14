# Development roadmap

CAD_For_AI is in development. The command `cadforai ops --all --planned --format json` lists the operations in your checkout. Stable and beta operations run. Planned entries describe interfaces with acceptance cases for future implementations or plugins.

## What works

The Python API, CLI, MCP server and pipelines share a registry and workspace. The implementation covers file exchange, sketches and drawings, B-rep and sheet metal, mesh and SDF modelling, measurement, manufacturing checks, print preparation, slicing, G-code analysis, voxel finite elements and plugins. See the [domain guides](domains) for the individual capabilities and limits.

## Next milestones

1. **Assemblies and motion.** Connect the joint kernel to the operation registry. Preserve part names, tags and intents through assembly creation, saving and 3MF exchange. Check collisions through motion, including between keyframes. Return the pose of minimum clearance so that a caller can reproduce it with a single interference check. Verify the bill of materials against the mass of the assembly.
2. **Standard parts and engineering calculations.** Start with the hole dimensions and threads used by parts and generators. Add sourced tables, fasteners, gears, fits, tolerance stacks, sheet and laser checks, assembly mates and analytic calculators. Check each result against an independent case and declare the remaining extension interfaces.
3. **Integration and reliability.** Make failed pipeline steps visible in composite results. Compare predicted and sliced fill over the same region, exercise installed tool adapters and review beta accuracy limits. Record reference results on Linux with Python 3.14 and B-rep support. Run the cross-platform checks locally.
4. **Live viewer.** Start with workspace events, model identity and a local read-only scene. Add selection, inspection, live updates and assembly playback. Verify that a motion result opens at its reported pose. Desktop packaging, connection options and an optional hosted page have separate release decisions.
5. **Documentation and release.** Complete the examples, generated operation reference, agent guides and installation checks. Run the twelve benchmark tasks against their numeric answers and publish the measured token and call counts. Verify a clean wheel installation and review the changelog before publishing.

## Local checks

From a development installation with the virtual environment active, run these checks at the repository root.

```console
ruff check .
ruff format --check .
python -m pytest -n 2 --timeout=900
python -m pytest -m "integration and not slicer and not tool"
python -m pytest -m "slicer or tool"
```

The last command uses locally installed applications. Review skips separately, especially when testing a release.
