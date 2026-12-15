# CAD_For_AI desktop launcher

This small Python package gives a local AI client a stable `cadforai` executable
while a desktop installation switches between CAD engine versions. It uses only
the Python standard library. The engine is a separate installation. For a regular
installation of `cad-for-ai`, use that package's own command and
[client setup guide](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/docs/connect.md).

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

### Check, install and switch

Replace `0.1.1` with the exact version in the local wheel's metadata.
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

| Action | What it verifies or changes |
| --- | --- |
| `lock` | Writes the reviewed wheel inventory and prints the digest needed for the desktop setup. |
| `status` | Reads the selected version, previous version and whether their command files exist. A fresh root has a null version. |
| `install --dry-run` | Reads wheel metadata, validates names and paths, and shows the proposed versions. It creates no environment and does not resolve dependencies or execute an engine. |
| `install` | Stages local wheels, creates a new environment under `engine/<version>/venv`, installs the selected wheel, checks dependencies and runs `cadforai view --self-test`. Only a passing engine reporting the requested version becomes active. |
| `check` | Runs the selected engine's self-test in a disposable home and workspace without changing the selection. |
| `rollback --dry-run` | Shows the pending switch and checks that the previous executable is available. |
| `rollback` | Tests the previous version and switches back. The version you just left becomes the next rollback target. |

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
