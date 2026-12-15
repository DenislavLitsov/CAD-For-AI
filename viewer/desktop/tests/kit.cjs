// Harmless test wheel bytes, used for read-only inspection and failure cases only.
const { mkdtempSync, realpathSync, writeFileSync, rmSync, mkdirSync } = require("node:fs");
const { tmpdir } = require("node:os");
const { join, dirname } = require("node:path");
const { createHash } = require("node:crypto");
const { manifest } = require("../out/main/offline");

const sha = (text) => createHash("sha256").update(text).digest("hex");
function fixture(t) {
  const temp = realpathSync.native(mkdtempSync(join(tmpdir(), "cad-kit-")));
  const folder = join(temp, "wheelhouse");
  const data = join(temp, "profile");
  t.after(() => rmSync(temp, { recursive: true, force: true }));
  mkdirSync(data);
  mkdirSync(folder);
  const launcher = "cadforai_launcher-0.1.0-py3-none-any.whl";
  const engine = "cad_for_ai-0.2.0-py3-none-any.whl";
  const wheels = [engine, launcher].map((file) => {
    writeFileSync(join(folder, file), file);
    return { file, size: file.length, sha256: sha(file) };
  });
  const base = {
    cadforai: 1,
    version: "0.2.0",
    python: "3.14",
    platform: process.platform,
    arch: process.arch,
    launcher,
    wheels,
  };
  function write(extra = {}) {
    const raw = JSON.stringify({ ...base, ...extra });
    writeFileSync(join(folder, manifest), raw);
    return sha(raw);
  }
  return { folder, data, base, write, engine };
}

function fakeRuntime(folder) {
  const files = [
    "python.exe",
    "python314.dll",
    "LICENSE.txt",
    "include/patchlevel.h",
    "Lib/os.py",
    "Lib/venv/__init__.py",
    "Lib/encodings/__init__.py",
    "Lib/ensurepip/__init__.py",
    "Lib/venv/scripts/nt/venvlauncher.exe",
    "Lib/ensurepip/_bundled/pip-1.0-py3-none-any.whl",
  ].map((file) => {
    const path = join(folder, "python-runtime", file);
    mkdirSync(dirname(path), { recursive: true });
    const body = "Fixture only " + file;
    writeFileSync(path, body);
    return { file, size: body.length, sha256: sha(body) };
  });
  return { version: "3.14.10", files };
}

module.exports = { fixture, sha, fakeRuntime };
