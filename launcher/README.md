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

For an installation manager, verify the new engine first, then replace the record
atomically. A missing engine or invalid record produces a short message on standard
error and exit code 3. Reopen or repair the desktop setup if this occurs. A system
policy may block an executable. Use a package permitted by the system administrator.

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
