/** Verify a private offline CPython payload before starting any executable in it. */
import { randomUUID } from "node:crypto";
import { copyFile, mkdir, rename } from "node:fs/promises";
import { constants, lstatSync, readdirSync, realpathSync } from "node:fs";
import { dirname, join, normalize } from "node:path";
import { EngineError } from "./diagnostics";

type Entry = { file: string; size: number; sha256: string };
export type Runtime = { version: string; files: Entry[] };
const roots = new Set(["DLLs", "Lib", "include", "libs", "tcl"]);
const maxBytes = 192 * 1024 ** 2;
const maxFile = 32 * 1024 ** 2;

function component(name: string) {
  return (
    /^[a-z0-9_][a-z0-9_.+-]*$/i.test(name) &&
    !name.endsWith(".") &&
    !/^(?:con|aux|prn|nul|com[1-9]|lpt[1-9])(?:\.|$)/i.test(name) &&
    !/^(?:site-packages|__pycache__|sitecustomize\.py|usercustomize\.py)$/i.test(name)
  );
}

export function validateRuntime(runtime: Runtime, python: string) {
  const dll = "python" + python.replace(".", "") + ".dll";
  const single = new Set([
    "python.exe",
    "pythonw.exe",
    "python3.dll",
    dll,
    "vcruntime140.dll",
    "vcruntime140_1.dll",
    "BUILD",
    "LICENSE.txt",
  ]);
  if (
    !runtime ||
    typeof runtime.version !== "string" ||
    !/^3\.1[0-4]\.\d{1,4}$/.test(runtime.version) ||
    !runtime.version.startsWith(python + ".") ||
    !Array.isArray(runtime.files) ||
    runtime.files.length > 3500
  )
    throw new EngineError("E_SETUP_MANIFEST");
  const names = new Set<string>();
  let total = 0;
  for (const item of runtime.files) {
    if (
      !item ||
      typeof item.file !== "string" ||
      item.file.length > 160 ||
      typeof item.sha256 !== "string" ||
      !/^[a-f0-9]{64}$/.test(item.sha256) ||
      !Number.isSafeInteger(item.size) ||
      item.size < 0 ||
      item.size > maxFile
    )
      throw new EngineError("E_SETUP_MANIFEST");
    const parts = item.file.split("/");
    const key = item.file.toLowerCase();
    total += item.size;
    if (
      total > maxBytes ||
      names.has(key) ||
      !parts.every(component) ||
      /\.(?:pth|pyc|pyo|lnk)$/i.test(key) ||
      !(parts.length === 1 ? single.has(item.file) : roots.has(parts[0]))
    )
      throw new EngineError("E_SETUP_MANIFEST");
    names.add(key);
  }
  for (const name of [
    "python.exe",
    dll,
    "LICENSE.txt",
    "include/patchlevel.h",
    "Lib/os.py",
    "Lib/venv/__init__.py",
    "Lib/encodings/__init__.py",
    "Lib/ensurepip/__init__.py",
    "Lib/venv/scripts/nt/venvlauncher.exe",
  ])
    if (!names.has(name.toLowerCase())) throw new EngineError("E_SETUP_MANIFEST");
  if (!runtime.files.some((row) => /^Lib\/ensurepip\/_bundled\/pip-[^/]+\.whl$/.test(row.file)))
    throw new EngineError("E_SETUP_MANIFEST");
  return total;
}

function local(path: string, size?: number) {
  const entry = lstatSync(path);
  if (
    entry.isSymbolicLink() ||
    realpathSync.native(path).toLowerCase() !== normalize(path).toLowerCase() ||
    (size === undefined ? !entry.isDirectory() : !entry.isFile() || entry.size !== size || entry.nlink !== 1)
  )
    throw new EngineError("E_SETUP_MANIFEST");
}

function checkTree(root: string, runtime: Runtime) {
  const expected = new Set(runtime.files.map((item) => item.file));
  const directories = new Set<string>();
  for (const { file } of runtime.files) {
    const parts = file.split("/");
    for (let i = 1; i < parts.length; i++) directories.add(parts.slice(0, i).join("/"));
  }
  function visit(path: string, prefix: string) {
    local(path);
    for (const entry of readdirSync(path, { withFileTypes: true })) {
      const name = prefix + entry.name;
      if (entry.isDirectory() && directories.has(name)) visit(join(path, entry.name), name + "/");
      else if (!entry.isFile() || !expected.delete(name)) throw new EngineError("E_SETUP_MANIFEST");
    }
  }
  visit(root, "");
  if (expected.size) throw new EngineError("E_SETUP_MANIFEST");
}

/** Copy only inventoried names to a fresh folder. Hash the bytes at the destination. */
export async function verifyRuntime(
  folder: string,
  runtime: Runtime,
  python: string,
  hash: (file: string) => Promise<string>,
  progress: (s: string) => void,
  work?: string,
) {
  try {
    validateRuntime(runtime, python);
    const source = join(folder, "python-runtime");
    const staged = work && join(work, "python");
    checkTree(source, runtime);
    if (staged) await mkdir(staged, { mode: 0o700 });
    let last = -1;
    let done = 0;
    for (const entry of runtime.files) {
      const path = join(source, entry.file);
      local(path, entry.size);
      let file = path;
      if (staged) {
        file = join(staged, entry.file);
        await mkdir(dirname(file), { recursive: true, mode: 0o700 });
        await copyFile(path, file, constants.COPYFILE_EXCL);
        local(file, entry.size);
      }
      if ((await hash(file)) !== entry.sha256) throw new EngineError("E_SETUP_MANIFEST");
      const percent = Math.floor((++done * 100) / runtime.files.length);
      if (percent !== last) {
        progress(
          (staged ? "Preparing" : "Checking") + " private Python " + runtime.version + " · " + percent + "%",
        );
        last = percent;
      }
    }
    if (!staged) return;
    // Keep this base interpreter outside the temporary folder and launcher. Older
    // environments still need theirs after an engine rollback or launcher upgrade.
    checkTree(staged, runtime);
    const dest = join(dirname(dirname(staged)), "python-" + randomUUID());
    await rename(staged, dest);
    return join(dest, "python.exe");
  } catch {
    throw new EngineError("E_SETUP_MANIFEST");
  }
}
