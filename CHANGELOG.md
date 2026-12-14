# Changes

## Unreleased

- Results changed: meta.doctor reference comparisons now omit the machine-dependent summary.
  CLI, Python and MCP responses still report the full environment.

- Added local CAD operations through Python, CLI, MCP and pipelines with versioned models and JSON reports.
- Added rigid assembly mates, poses, mass breakdowns, interference and experimental motion sweeps.
- Added sourced standard dimensions, metric holes and threads, printer clearances and tolerance stack-ups.
- Added analytic section, beam, column and torsion calculations and experimental plate estimates.
- Published a browser prototype with sample meshes, measurements, comparisons and 26 view cube directions.
- Added offline agent guidance and optional project instructions through `cadforai docs` and `cadforai init`.
- Added the local `cadforai view` service, offline WebGL interface and desktop launcher for real CAD files.
  The viewer measures faces and sections on source geometry, compares revisions and replays assembly poses.
- Added browser project creation and switching, local recent projects with thumbnails, theme and shortcut
  preferences, and viewport PNG export. Switching invalidates old tabs and unused links on the same service.
- Added `viewer.selection` and `viewer.notes` for signed local handoffs, including a version and pose.
- Added project following for local AI clients, per-request execution restrictions and `cadforai connect`
  to generate settings without changing client applications.
- Added searchable public documentation, a complete AI reference, reproducible CLI benchmarks,
  22 executable recipes and regression checks for the viewer's compact and desktop layouts.

This is a source checkout. No release tag or package publication is implied.
