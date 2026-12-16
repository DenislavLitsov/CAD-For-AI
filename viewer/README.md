# CAD_For_AI viewer

Use the [local viewer](../docs/viewer.md) for your own STEP, STL and 3MF files, saved versions,
pinned notes, moving assemblies and live CAD results. Use the [desktop launcher](desktop) for native
project windows. The [web app](web) is shared by the browser and desktop.

The [OpenAPI document](schemas/viewer-api-1.json) describes the local HTTP service.
Keep the [geometry index](schemas/viewer-index-1.json) and
[result overlay](schemas/viewer-overlay-1.json) in the same directory for offline reference
resolution. Run `python tools/gen_viewer_api.py --check` and
`python -m pytest -m integration tests/integration/test_viewer_protocol.py` after API changes.
Edit the generator and regenerate with `python tools/gen_viewer_api.py`.

## Run the local viewer

Install the Python project as described in the [quickstart](../docs/quickstart.md). From the repository
root, with the virtual environment active and Node.js 24 installed, run the following.

```sh
npm --prefix viewer/web ci
npm --prefix viewer/web run build
cadforai view --self-test
cadforai view .
```

For review with an AI, share a saved model in the same project and use the
[selection and notes guide](../docs/domains/viewer-bridge.md). For an isolated, read-only view,
use `cadforai view part.stl`. A terminal running `cadforai view` accepts Enter for a fresh link.

## Run the separate sample prototype

The original [prototype](prototype) is a static demonstration with bundled sample parts.

From the repository root, start a local server with Python.

```sh
python -m http.server 8765 --bind 127.0.0.1 --directory viewer/prototype
```

Open [the viewer](http://127.0.0.1:8765/) in a WebGL-enabled browser. Stop the server with Ctrl+C.
Use a window at least 640 pixels wide. There is no build step. The page loads Three.js, camera-controls, Lucide
and two fonts from jsDelivr, so it needs internet access.

## Try the sample project

1. Choose **Try the sample project**. Drag to orbit and scroll to zoom.
2. Click a face to see its name and area. In a narrow window, choose **Details** to expand the inspector.
3. Press **M** and click two points to measure the distance. Press **Escape** to leave the tool.
4. Press **S** to try a section view. Use the **Findings** menu to switch to dimension lines.
5. Press **N** to simulate a new revision. Select **Compare** to inspect the changes. Open the **Prototype** menu
   at the bottom left to reset the demo.

The project list, file picker, AI connections, notes, findings and revision events are simulated. The prototype
does not open personal files, start an AI app or change its settings. Copy buttons use the system clipboard.
Measurements use the sample meshes. Reloading resets the demo.

## Use the view cube

Click a face of the cube in the upper right for a straight-on view. Click an edge for a 45° view or a corner
for an isometric view. All 26 views fit the whole model, even with a face selected. Click the same face,
edge or corner again to recenter after panning or zooming. Drag the cube to orbit freely.

## Check the viewer

With the development dependencies installed, run the following command at the repository root.

```sh
python -m pytest -m integration tests/integration/test_viewer_assets.py
python -m pytest -m "not slow" tests/unit/viewer tests/integration -k viewer
node --test viewer/tests/viewcube.test.mjs
npm --prefix viewer/web test
npm --prefix viewer/web run test:e2e
npm --prefix viewer/desktop run test:e2e
```

The checks match each GLB mesh to its JSON metadata and verify face names, triangle counts and finding references.
The cube tests use Node.js 24 and cover direction mapping and pointer gestures.
The browser test launches an isolated CLI service and uses Microsoft Edge on Windows or Playwright
Chromium on other systems. Install the latter with `npx playwright install chromium` inside
`viewer/web`. Set `CADFORAI_BROWSER` to an installed Playwright channel to override the default.
It checks model updates, revision pinning, AI replies, section menus, compact layouts and a real STL
import. The [desktop tests](desktop) require the desktop dependencies as well.

For save and recovery testing, run the following from the repository root.

```sh
python -m pytest tests/ops/viewer/test_document_recovery.py tests/unit/core/test_ws_recovery.py
python -m pytest -m integration tests/integration/test_viewer_bridge.py tests/integration/test_viewer_protocol.py
```

The recovery cases use temporary projects. They interrupt actual writers before and after
publishing, inject full-disk errors, and replace documents during a sharing retry. The bridge
selects a known face, measures a distance through a separate MCP client, displays its
endpoints over the local API and answers a note. The browser suite also drops the first
read and then loses a response after a real save to check that no duplicate edit is sent.

The [selected face exercise](../docs/domains/viewer-bridge.md#edit-a-selected-face-and-verify-the-revision)
uses a real browser click and separate stdio MCP sessions in two temporary projects.
Both have an identically named solid. The client matches the signed selection to the note,
checks a single rectangular section, adds 0.2 mm and measures the saved result.
The test checks the unchanged opposite face, the original revision, the untouched other
project, the reply on screen and the stale-pick path. It then reads the guide over MCP
and compares its requests with the calls just made. A scripted client makes these decisions.
No external model account is required.

The [Vite license output](https://vite.dev/config/build-options#build-license) collects the
notices for bundled JavaScript dependencies during the build. The generated viewer links
`assets/licenses.txt` and displays the file under **Third-party notices** in the keyboard guide.
It also ships [Inter](https://fontsource.org/fonts/inter/use) and
[Geist Mono](https://fontsource.org/fonts/geist-mono/use) as local variable fonts. The
package checks walk font URLs in the built CSS and verify the referenced WOFF2 assets.

### Check geometry, picking and package size

The browser suite also runs `tests/scenes.e2e.mjs`. For a focused check, run
`node --test tests/scenes.e2e.mjs` in `viewer/web`. It uses the Python interpreter
beside `CADFORAI_COMMAND`, defaulting to the development environment. The full test
requires the B-rep dependencies and `jsonschema`. All models are generated locally.
The [Khronos validator](https://github.com/KhronosGroup/glTF-Validator/blob/main/node/README.md)
reads the resulting bytes in the test process. It is a development dependency.

The cases include a translated part, hinged assembly, bracket at two resolutions, dense
and reduced meshes, a point cloud, colored and single-triangle surfaces, a sketch and
a flat pattern. They cover both triangle index widths. Per the
[glTF index rules](https://registry.khronos.org/glTF/specs/2.0/glTF-2.0.html#meshes-overview),
the maximum unsigned value is reserved. The exporter switches from 16 to 32 bits at
vertex index 65,535. The viewer sends a private copy to its picking worker and retains
the original display buffers for shared instances and revision changes.

Each display must have a valid [index](schemas/viewer-index-1.json), no glTF errors
or warnings, and complete face ranges on every triangle instance. Truncated files and
overlapping pick ranges must fail. The test reports file sizes and checks a maximum
of 100 bytes per triangle on the representative scenes with at least 1,000 triangles.
Tiny scenes carry fixed JSON and coordinate metadata. A one-triangle file can exceed
1,000 bytes. Lines and point clouds have no triangle ratio.

Run `python tools/check_distribution.py WHEEL SOURCE_ARCHIVE` from the repository root.
The report includes the entry scripts and preloaded modules in bytes before compression,
with a 1,500,000-byte limit. It also checks the worker file, the local font inventory
and a 400,000-byte total for fonts. The desktop packaging check measures the 150 MB
Windows installer separately from its optional offline CAD and Python packages.

### Accessibility, cross-browser and visual checks

The manual has a separate [browser exercise](web/tests/manual.site.mjs). Build a fresh
manual from the repository root with `python tools/build_site.py --output site`, then
run `npm --prefix viewer/web run test:manual`. For another output location, set
`CADFORAI_DOCS_SITE` to its absolute path. Use only a trusted local build.

The builder checks links on every manual page against the ZIP inventory, including
section targets, local assets, Markdown downloads and search results. Both the header
logo and the navigation drawer must return to the overview file. Directory links can
open a folder listing when the reader uses the extracted manual. Links to external
references still require a network connection. The build does not visit them.

An agent reading the extracted folder can start with `llms.txt` and follow the
local Markdown or JSON links. Use `reference/topics.json` for direct topic lookup
or `llms-full.txt` for the whole manual. Resolve a relative link within a topic
from the file in its source heading. The repository copies keep their online URLs.

The test opens the same site directly from disk with networking disabled and over a
temporary loopback server. Set `CADFORAI_CROSS_BROWSER=1` to include Firefox and
WebKit after installing them. It checks both logos, search and top matches, Markdown downloads,
a denied clipboard, command lookup, horizontal table scrolling and phone layouts.
The accessibility scan uses loopback because browser file origins restrict reading
linked stylesheets. A successful clipboard is simulated, leaving the real one alone.

The [surface tests](web/tests/appearance.mjs) rotate studio lights and count stripe
transitions on real rendered pixels. They test section clipping, X-ray, restoring a
signed view and preserving the user's preferred lighting during camera following.
They compare all six principal face picks in both projections against the selected
CAD reference, pick coordinates and changed pixels. The optional lighting uses
[material compilation](https://threejs.org/docs/pages/Material.html#onBeforeCompile)
with a shared control per viewport. Recheck the shader hook after upgrading Three.js.

The [forced colours](https://developer.mozilla.org/en-US/docs/Web/CSS/Reference/At-rules/@media/forced-colors)
checks emulate system palettes, inspect keyboard focus and the view cube, and measure
the foreground and background pixels in individual labels. Checking computed CSS alone
can miss a browser painting a solid rectangle over the text.

The [control layout tests](web/tests/controls.mjs) check 34 window sizes with both the
latest and a pinned revision. They measure the selected text and its arrow, check for
overlapping controls and click through revision changes with the inspector open. The
17 short layouts also exercise section planes and section boxes. A control covered by
another toolbar or a blocked pick at the centre of the model fails the check.
The dropdown checks cover 238 combinations of settings and window sizes in slice,
print bed, printer, shortcuts, section view, inspector and AI connection. In Chromium
they scroll each control into view, measure the options and click every enabled menu.
They check that the list opens and Escape returns focus without changing the selection.
They also choose new values by mouse and keyboard and verify the resulting state.

On supported desktops the [browser's anchored picker](https://developer.mozilla.org/en-US/docs/Learn_web_development/Extensions/Forms/Customizable_select)
keeps the active option in the viewport. In a short landscape window the tests press
**End** and check both the top and bottom of the last enabled option, including the last
of the 26 cube directions. Set `CADFORAI_SCREENSHOTS` to capture open menus at 320 and
660 pixels. Coarse pointers, forced colours and browsers without this feature use platform
menus. Check those on each supported desktop when testing a release.

The [solver field tests](web/tests/solverField.mjs) exercise real analyses, including a
jointed assembly. They count rendered sample pixels independently of the peak label,
switch quantities, filter by the peak, preserve the original pick, reject a mismatched
response, cancel a delayed request, and verify that changing revision clears the display.
The [protocol tests](../tests/integration/test_viewer_protocol.py) compare the actual
sample coordinates and values against the recorded arrays on small and reduced grids.

The normal browser suite includes light and dark [axe scans](https://playwright.dev/docs/accessibility-testing)
on model, workspace, connection, inspection and print screens. A serious or critical violation
fails the run. Review any remaining findings. A passing automated scan still needs keyboard
and screen-reader testing with people.

To exercise Firefox and WebKit in addition to the Chromium workflows, install the matching
Playwright browsers from `viewer/web`. In a new PowerShell session in that directory, run
the following commands. The tests open isolated local sessions and leave ordinary browsers
and personal data alone.

```powershell
npx playwright install firefox webkit
$env:CADFORAI_CROSS_BROWSER = '1'
node --test --test-name-pattern="cross-browser smoke|revision controls keep|dialog and inspector dropdowns" tests/viewer.e2e.mjs
```

For visual regression checks, capture a **new** local reference set under
`dist/visual/<name>`. Inspect the screenshots and accessibility snapshots before
comparing another build. Use the same browser, graphics driver, scale and machine.
The comparison allows 0.2% differing pixels with a 51-of-255 channel threshold.
It also compares the normalized accessibility trees. References include synthetic
project and UI state. Keep them private and outside version control.

```powershell
$env:CADFORAI_VISUAL_SET = 'review01'
$env:CADFORAI_VISUAL = 'record'
node --test --test-name-pattern="accessibility review" tests/viewer.e2e.mjs
$env:CADFORAI_VISUAL = 'compare'
node --test --test-name-pattern="accessibility review" tests/viewer.e2e.mjs
Remove-Item Env:CADFORAI_VISUAL, Env:CADFORAI_VISUAL_SET
```

Set `CADFORAI_SCREENSHOTS` to an existing private directory for diagnostic images and
changed accessibility trees. Recording refuses to overwrite an existing reference.
If a difference is intentional, assign a new name and review that set separately.
Project paths and generated IDs vary by run. Compare their surrounding layout and verify the
displayed result ID against the actual measurement before capturing the callout. Include
the dimension and version gallery in both themes. Diagnostic screenshots can contain local paths.

The browser suite measures launch to the first service response, sample click to the visible
hinge control and CLI return to updated dimensions plus two browser frames. It exercises a
WebGL context reset at double pixel density with a note in progress. For local screenshots,
set `CADFORAI_SCREENSHOTS` to an existing private folder. If sample startup fails, check that
folder and the test's recent request durations, pending requests and browser errors. A software
renderer or a busy host can produce very different timings from a dedicated GPU.

### Measure live updates and large revisions

For an optional local stress run, build the web viewer and use the development environment
with Playwright and `psutil`. Run from `viewer/web`. In PowerShell, use a temporary process
setting in the current terminal.

```powershell
$env:CADFORAI_STRESS = "1"
node --test --test-name-pattern="measure large models" tests/viewer.e2e.mjs
Remove-Item Env:CADFORAI_STRESS
```

In Bash, use `CADFORAI_STRESS=1 node --test --test-name-pattern="measure large models" tests/viewer.e2e.mjs`.

The test uses a 1,920 × 1,080 viewport, one cold save and twenty warm saves. It times the CLI
separately from the interval between CLI return and updated dimensions plus two browser frames.
Then it creates spheres with 1,002,000 and 1,996,568 triangles and measures hover response,
large-mesh draw intervals, idle draws and 24 revision switches. It checks the signed pick after
the switches and asserts that already loaded geometry and completed picking indexes are reused.
For the idle measurement, the test waits for the automatic revision comparison and its
highlight to finish. It then requires two seconds with no large mesh draw. A comparison
still pending after two minutes fails the run.

Compare runs on the same renderer. Draw intervals record frames that issue a large WebGL draw.
The test does not measure monitor presentation. The browser memory figures are samples across
the test browser's processes. RSS can include shared pages more than once. Windows also reports
private bytes. Neither includes the CAD engine's separate working set. The tab retains at most
two parsed displays of the current model subject to a 96 MiB budget for their source GLB lengths.
Renderer and picking data have their own allocations.

With an installed slicer the suite also verifies downloaded G-code settings, rendered layers,
the comparison of two profiles, the saved review and reloading the toolpath with the CLI.
See the [slicer guide](../docs/domains/slicing.md) for portable application paths.

The gearbox checks compare the visible pin at both limits of the hinge. Install the MCP extra in
the CAD virtual environment for the live update test. A separate MCP client saves two new poses
in a temporary project. The browser checks automatic updates, an explicitly pinned version and
**Follow latest** without a page reload.

The browser suite clicks each of the 26 cube directions on an imported STL in orthographic
and perspective mode. It measures the rendered outline in each screenshot and repeats a side
click after panning. A test failure includes the direction, margins and offset in pixels.
