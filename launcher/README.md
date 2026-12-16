# CAD_For_AI desktop launcher

This small Python package gives a local AI client a stable `cadforai` executable
while a desktop installation switches between CAD engine versions. It uses only
the Python standard library. The engine is a separate installation. For a regular
installation of `cad-for-ai`, use that package's own command and
[client setup guide](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/docs/connect.md).

## Windows kits with an included interpreter

Launcher 0.1.4 accepts a Windows kit with an optional `python-runtime` folder. Its
`cadforai-install.json` includes the Python patch version, the relative name, size and
SHA-256 of every interpreter file, and the wheel inventory. The desktop app can prepare
its own Python copy during initial setup or a reviewed launcher upgrade. Keep earlier
runtime folders with the engines that depend on them, including rollback versions.
An installation with a matching launcher continues to use its original Python.
Wheel-only kits and the separate system interpreter setup remain supported.

The manager validates the package against the trusted digest. It does not import code
from the runtime directory during inventory. The app copies only checked files into
its private installation directory. The package source still needs independent review.

## Use a managed installation

The launcher belongs in its own virtual environment, separate from every engine.
The client starts the executable in `desktop/launcher/venv/Scripts/cadforai.exe`
on Windows or `desktop/launcher/venv/bin/cadforai` on macOS and Linux. A desktop
packager can configure a local MCP client to pass `serve` and `mcp` as its two
arguments. Existing servers continue running their original engine until restart.

The launcher reads `desktop/engine/current.json` relative to this environment.
It never chooses an executable from a project folder or by searching the client's
`PATH`. The file names an installed engine, so keep it in a trusted, user-controlled
installation directory. Never import an engine configuration from an untrusted
project.

A minimal example of the record on a POSIX system looks like this.

```json
{
  "cadforai": 1,
  "version": "0.1.1",
  "previous": "0.1.0",
  "argv": ["/opt/cad/desktop/engine/0.1.1/venv/bin/cadforai"]
}
```

The first array element must be an absolute executable path. The launcher appends
the caller's arguments to the array. Arguments travel individually without shell
expansion. The current directory, environment, standard streams and engine exit
status pass through. On POSIX the engine replaces the launcher process. On Windows
the engine and its worker processes run in a job owned by the launcher.

The offline manager verifies the new engine first, then replaces the record
atomically. A missing engine or invalid record produces a short message on standard
error and exit code 3. Reopen or repair the desktop setup if this occurs. A system
policy may block an executable. Use a package permitted by the system administrator.

As of 0.1.5, if `serve mcp` cannot start the engine, the launcher can also send the
requesting client a [JSON-RPC error](https://modelcontextprotocol.io/specification/2026-07-28/basic#errors).
Application code `41001` carries a short message and `error.data.action` of `setup`,
`repair` or `permissions`. A successful dispatch passes the original streams through
untouched. The failure path gives a piped client up to half a second to supply a
newline-terminated request up to 256 KiB. It accepts a string ID up to 256 characters
or an integer within the exact JavaScript range. It answers a first request and can
also answer `initialize` directly after `server/discover` for clients negotiating
automatically. It omits request parameters and local paths. Notifications, terminals
and other transports receive no protocol response. Ordinary diagnostics go to standard
error, in line with [MCP stdio](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports#stdio).

New records also hold the executable digest in `sha256` and the prior digest in
`previous_sha256`. The launcher verifies the selected executable before handing it
arguments, and the manager checks the previous command before a rollback. A legacy
record without these fields remains usable. A digest covers only that command file.
Keep the whole installation and the Python runtime under trusted local control.

## Install from an offline wheelhouse

The optional `cadforai-engine` command ships alongside the launcher. Use it when
you already have a trusted CAD wheel and all its dependency wheels locally.
Installing Python packages runs code on your computer. Verify the source and
checksums of the wheelhouse beforehand. The manager does not sign, download or
authenticate releases.

Use the Python version, OS and CPU architecture for which you prepared the
wheels. The manager uses the same Python as its own interpreter to create
each new virtual environment. That interpreter must provide `venv` and
`ensurepip`. The launcher package has no third-party runtime dependencies.
The CAD engine and its optional MCP integration have their own dependencies.

### Prepare a private installation

Choose a dedicated local directory that you control. The desktop root and
wheelhouse must be absolute paths without symlinks, directory junctions or
parent traversal. Keep the installation outside CAD project folders.
For a new installation, first create the launcher's own virtual environment
and install the launcher wheel. The following PowerShell example uses
directories under the current folder.

```powershell
$desktop = Join-Path $PWD 'desktop'
$wheels = Join-Path $PWD 'wheelhouse'
python -I -m venv "$desktop/launcher/venv"
& "$desktop/launcher/venv/Scripts/python.exe" -I -m pip install --no-index --find-links "$wheels" cadforai-launcher
$manager = "$desktop/launcher/venv/Scripts/cadforai-engine.exe"
```

In Bash, the equivalent paths use `bin`.

```sh
desktop="$PWD/desktop"
wheels="$PWD/wheelhouse"
python3 -I -m venv "$desktop/launcher/venv"
"$desktop/launcher/venv/bin/python" -I -m pip install --no-index --find-links "$wheels" cadforai-launcher
manager="$desktop/launcher/venv/bin/cadforai-engine"
```

### Prepare a verified desktop package

From a reviewed checkout, build the launcher wheel with `uv build --wheel launcher`.
Include that wheel alongside a built `cad-for-ai` wheel with viewer assets, its MCP
dependencies and any required geometry extras. Keep one tested wheel per distribution.
Use the same OS, CPU architecture and Python minor version as the target computer.
Review the provenance and hashes of every wheel before preparing the manifest. The
launcher environment above provides the `cadforai-engine` command.

```sh
"$manager" lock --wheelhouse "$wheels" --version 0.1.1
```

This creates `cadforai-install.json` in the wheel folder. The command refuses to overwrite
an existing manifest. JSON output reports the engine `version`, manifest `file`, package
`bytes` and manifest `sha256`. The manifest identifies the launcher wheel and the name,
length and SHA-256 of every wheel. Treat its digest as trusted input. Give it to the
recipient through a separate authenticated channel. Never generate a fresh digest for an
unreviewed folder simply to make the installation pass.

The [desktop setup guide](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/viewer/desktop/SETUP.md)
shows the graphical setup flow. The desktop creates its launcher environment itself, so the
manual launcher bootstrap above is for package preparation or standalone administration.
To verify a reviewed manifest in a manual install, replace `$verified_digest` with that
trusted value and run the following command.

```sh
"$manager" install --desktop-root "$desktop" --wheelhouse "$wheels" --version 0.1.1 --with-mcp --lock-sha256 "$verified_digest"
```

The installer checks the manifest against its own private copies of the wheels before
running pip. A missing, extra or altered wheel, a different platform or an incorrect digest
stops installation. A dry run compares the manifest with the original directory. Keep the
same reviewed launcher wheel for successive desktop upgrades.

### Assemble a private Windows release

The checkout's `tools/prepare_offline.py` combines an approved engine wheel, the stable
launcher wheel and compatible dependencies with an existing Windows ZIP and NSIS installer.
Run it on the target Windows architecture with the target Python minor version. A development
environment with `packaging` is required. The tool reads archives without installing software,
fetching packages or starting a desktop executable.

Build the desktop once using `npm --prefix viewer/desktop run dist:local` and
`npm --prefix viewer/desktop run dist:installer`. Run `test:package` and `test:installer`
in the same package before assembly. Keep each artifact's adjacent `.sha256` file. Validate
the new engine wheel with `python tools/check_distribution.py` and the wheel path. For upgrades,
reuse the exact reviewed launcher wheel. A rebuilt wheel with the same version string can have
different bytes.

The following PowerShell example runs from the repository root. Replace the sample versions,
paths and release name. Choose a destination that does not yet exist. Use an independently verified
manifest digest for the dependency wheelhouse from the previous section.

```powershell
$python = '.\.venv\Scripts\python.exe'
$inputs = 'D:\CAD-build\approved'
$desktop = 'D:\CAD-build\viewer\desktop\out'
$output = Join-Path $PWD 'dist\release-id\windows'
$approved = Read-Host 'Trusted SHA-256 of the dependency folder manifest'
$options = @(
  'build',
  '--engine', "$inputs\cad_for_ai-0.1.1-py3-none-any.whl",
  '--launcher', "$inputs\cadforai_launcher-0.1.0-py3-none-any.whl",
  '--wheelhouse', "$inputs\wheelhouse",
  '--wheelhouse-sha256', $approved,
  '--desktop', "$desktop\package\CAD_For_AI-0.1.0-win-x64.zip",
  '--installer', "$desktop\installer\CAD_For_AI-0.1.0-win-x64.exe",
  '--dest', $output
)
$report = & $python tools\prepare_offline.py @options | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or !$report.ok) { throw $report.error }
& $python tools\prepare_offline.py check $output --sha256 $report.sha256
if ($LASTEXITCODE -ne 0) { throw 'Private release check failed' }
$report.manifest_sha256
```

Only the selected engine, launcher and transitive dependencies required by `cad-for-ai[mcp]`
on this host enter the offline folder. The explicit engine and launcher inputs replace any old
versions from the dependency folder. Review those two inputs separately. The optional
`--wheelhouse-sha256` pins the dependencies to an existing trusted manifest. Without it, you
must establish the provenance of the dependency wheels yourself. The tool checks compatible
wheel tags, Python constraints, requirement markers, versions, local-only dependencies and
embedded wheel file hashes. It checks the public documentation inventory, viewer assets,
desktop package names and hashes, the portable binary architecture and the setup entry point.

| Output | Purpose |
|---|---|
| `START-HERE.txt` | Plain-language setup steps, Python version and engine manifest digest |
| `offline/` | Selected wheels and `cadforai-install.json` for the desktop's offline setup |
| Windows ZIP, EXE and their `.sha256` files | Portable and per-user options for the same desktop version |
| `release.json` | Platform, engine, launcher, desktop version, wheel and topic counts and manifest digest |
| `SHA256SUMS.txt` | SHA-256 and relative name of each other release file |

`build` and `check` emit one JSON object. A successful response includes `ok`, `sha256` for
the complete checksum list and `manifest_sha256` for the desktop setup field. Preserve those
two values independently of the files. A later `check` with the trusted `--sha256` detects
changed, missing or additional files. A check without a trusted digest verifies consistency only.
For a failed check, inspect `error` and the nonzero exit status. The checker leaves the supplied
folder intact. Identical reviewed inputs produce identical file contents, without local paths or
timestamps in the generated metadata.

Keep the output under ignored `dist/`. The directory is already complete and needs no additional
wrapper archive. For a live offline setup and rollback rehearsal, follow the
[desktop package tests](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/viewer/desktop/README.md#verify-the-shell)
using two trusted releases and a disposable profile. The packaging check alone does not run
an installer, test a CAD kernel, authenticate the publisher or change an AI client.

### Check, install and switch

Replace `0.1.1` with the exact version in the local wheel's metadata.

On Windows, launcher 0.1.3 supports long filenames nested inside engine dependencies.
Keep the kit and the installation on a local drive. Supply ordinary absolute paths
such as `C:\CAD\offline`. The manager validates the installation directory before
using [extended-length paths](https://learn.microsoft.com/en-us/windows/win32/fileio/maximum-file-path-limitation)
internally. The saved executable path stays unchanged and setup leaves system settings
alone. The launcher and the kit themselves still need to be accessible to Windows.
For PowerShell, prefix each command below with `&`. Omit `--with-mcp` if
you only need the viewer and command line.

```sh
"$manager" status --desktop-root "$desktop"
"$manager" install --desktop-root "$desktop" --wheelhouse "$wheels" --version 0.1.1 --with-mcp --dry-run
"$manager" install --desktop-root "$desktop" --wheelhouse "$wheels" --version 0.1.1 --with-mcp
"$manager" check --desktop-root "$desktop"
```

Each command prints JSON. A successful command exits 0. A rejected installation
or failed check exits 3. Argument errors exit 2.

With `--with-mcp`, version 0.1.5 checks the new installation's own MCP tools before
switching versions. This also applies during an approved repair. An engine that advertises
`mcp_probe=1` in its viewer self-test must pass `connect self-test --engine-only` from
the same installation. The reported engine version, seven working tools, volume,
dimensions, stored result and pipeline verdict are checked. A successful install or
repair reports `mcp_verified=true` only after this verification. An older engine
without `mcp_probe` keeps its viewer-only check and reports `mcp_verified=false`.
An unknown probe version fails the check. The user can test the stable client command
after selection with `cadforai connect self-test`.

| Action | What it verifies or changes |
| --- | --- |
| `lock` | Writes the reviewed wheel inventory and prints the digest needed for the desktop setup. |
| `status` | Reads the selected version, previous version and whether their command files exist. A fresh root has a null version. |
| `install --dry-run` | Reads wheel metadata, validates names and paths, and shows the proposed versions. It creates no environment and does not resolve dependencies or execute an engine. |
| `install` | Stages local wheels, creates a new environment under `engine/<version>/venv`, installs the selected wheel, checks dependencies and runs `cadforai view --self-test`. Only a passing engine reporting the requested version becomes active. |
| `check` | Runs the selected engine's self-test in a disposable home and workspace without changing the selection. |
| `rollback --dry-run` | Shows the pending switch and checks that the previous executable is available. |
| `rollback` | Tests the previous version and switches back. The version you just left becomes the next rollback target. |
| `cleanup --dry-run` | Reviews unchanged, inactive installations. Reports protected versions, candidates, sizes and one approval digest per candidate. |
| `cleanup --version VERSION --approve DIGEST` | Checks the current and previous engines again and moves the reviewed candidate into quarantine. |
| `cleanup --restore --dry-run` | Reviews quarantined installations for a move back to their original locations. |

Use one directory containing regular `.whl` files for all dependencies and
one CAD wheel for the requested version. For reproducible deployments include
only the tested release of each dependency. A mixed wheelhouse can lead different
installers to choose different versions, including pre-releases.
Direct dependency URLs are rejected,
including URLs in other wheels in that directory. The manager uses
[pip's offline installation options](https://pip.pypa.io/en/stable/cli/pip_install/)
and disables package indexes. The viewer diagnostic can still start a local
loopback server. A trusted wheelhouse is essential because these checks cannot
constrain the behaviour of the installed software.

### Check compatibility

The desktop shell accepts viewer protocol 1. The engine's `view --self-test` must report
that protocol, success and the exact requested CAD package version. Installation, checks and
rollback all verify this response. The launcher and manager accept selection record schema 1
and reject an explicit mismatch in `viewer_protocol`. A legacy record can lack that field.
Use `check` to verify its running engine.

Desktop setup pins the launcher wheel by SHA-256. Changing it requires an explicit
[launcher upgrade review](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/viewer/desktop/SETUP.md)
and preserves the old environment in a separate backup. Where the shell created `launcher/receipt.json`, the manager
checks the stable command and manager executable against that receipt. The JSON from
`status` includes `viewer_protocol` and `launcher_wheel_sha256`. A null field means that
record is unavailable, as can happen with a manually installed launcher. A command digest
cannot attest to all installed Python modules. Use trusted wheels and protect the desktop root.

### Recover from an update

```sh
"$manager" rollback --desktop-root "$desktop" --dry-run
"$manager" rollback --desktop-root "$desktop"
"$manager" status --desktop-root "$desktop"
```

Restart the client to pick up the selected version. Existing engine directories
are preserved. The manager never replaces a version in place. If an install fails,
check that the wheelhouse contains compatible wheels for the interpreter and
the requested extras, then retry after correcting the inputs.

Keep the previous version available while checking the new one. An abrupt
shutdown may leave `engine/.install.lock` or a partially built directory.
Before recovering manually, make sure no installation is running and confirm
which version `engine/current.json` selects. Do not remove any version in use by
an active session.

### Repair the selected installation

Launcher 0.1.2 adds reviewed repair for a managed engine with its original ownership receipt.
Use it to replace a damaged environment with the **same version**, keeping the original copy
and the existing rollback choice. Close running projects, clients and servers first.
The [desktop guide](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/viewer/desktop/SETUP.md#repair-the-current-engine)
covers the graphical workflow and interrupted repairs.

Use a trusted local kit, the selected version from `status`, and the separately verified
SHA-256 of `cadforai-install.json`. Include `--with-mcp` in both commands when the installation
needs the MCP server. The first command checks the kit and reads the installation without
running its engine or writing any files.

```sh
"$manager" repair --desktop-root "$desktop" --wheelhouse "$wheels" --version "$version" --with-mcp --lock-sha256 "$verified_digest" --dry-run
```

Inspect `version`, `previous`, `files`, `bytes` and `changed`. A changed snapshot can include
ordinary cache updates. Once the installation owner approves this exact review, use its
`approve_sha256` as `$approval`. Do not automatically approve a new review after a conflict.

```sh
"$manager" repair --desktop-root "$desktop" --wheelhouse "$wheels" --version "$version" --with-mcp --lock-sha256 "$verified_digest" --approve "$approval"
"$manager" check --desktop-root "$desktop"
```

The manager rechecks the approved state, backs up the old folder, installs offline and verifies
the replacement before updating the selection. The result names the backup relative to
`desktop/engine`. A changed selection, a different kit or a changed installation invalidates
approval. The operation rejects redirected locations, projects, shared files and unowned
environments. Platforms whose virtual environments contain links may require a separate new
installation. When `status` reports `repair_pending`, preserve the marker and backups and
follow the interrupted repair instructions before starting other sessions.

### Review older installations

Close the desktop app and stop any AI clients and background servers using older engines.
A running server may still depend on the files of an inactive version. Use the same
`manager` and `desktop` paths as above. The review only reads files and never runs an engine.

```sh
"$manager" cleanup --desktop-root "$desktop" --dry-run
```

Check `current`, `previous`, `skipped` and `candidates`. Each candidate lists its source and
destination relative to the engine directory, the number of files and the size in bytes.
Cancel by stopping here. To proceed, copy one candidate's exact version and
`approve_sha256` into the following command.

```sh
"$manager" cleanup --desktop-root "$desktop" --version VERSION --approve DIGEST
```

Approval authorizes two self-tests in a disposable profile and one directory move. Both
the current and rollback commands must match their saved hashes and pass. The manager
revalidates the reviewed installation under the installation lock. If selection or contents
changed, run a new review. A successful move preserves the selected engine, rollback,
projects, settings and AI client configuration.

Quarantine keeps the complete version under `engine/.quarantine/VERSION` on the same drive.
**It does not free disk space.** To reverse the move, review the quarantined version and
use its new digest. Restoration requires an empty destination path and leaves activation
unchanged.

```sh
"$manager" cleanup --desktop-root "$desktop" --restore --dry-run
"$manager" cleanup --desktop-root "$desktop" --restore --version VERSION --approve RESTORE_DIGEST
```

Only new installations with a manager-created `.cadforai-managed.json` receipt and unchanged
environment qualify. Legacy installations, extra files, changed contents, linked files,
redirected folders and detected project directories remain protected. The manager never
adopts existing directories. If a folder is skipped, inspect it separately and preserve any
personal files. Keep the entire installation in a trusted, private local directory.

## Test and package

From the repository root, run these commands with an active Python 3.10 or later
environment. The tests use temporary directories and a stand-in engine. They do
not require the CAD kernels or a real AI client.

```sh
python -m unittest discover -s launcher/tests
uv build launcher
```

For an installation test, build a wheel and install it into a temporary
`desktop/launcher/venv`. Set `CADFORAI_TEST_LAUNCHER` to the full path of that
temporary console entry point when running the tests. This optional mode requires
a fresh test layout with no existing `engine/current.json`.
