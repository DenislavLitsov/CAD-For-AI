/** Native-only portable slicer settings. No path, command or arguments come from a project. */
import { execFile } from "node:child_process";
import { createHash, randomUUID } from "node:crypto";
import {
  createReadStream,
  lstatSync,
  mkdtempSync,
  readFileSync,
  realpathSync,
  renameSync,
  rmSync,
  writeFileSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { basename, isAbsolute, join, normalize } from "node:path";
import { promisify } from "node:util";
import { dialog } from "electron";
import { EngineError } from "./diagnostics";

const execute = promisify(execFile);
const specs = {
  orca: { name: "OrcaSlicer", windows: "orca-slicer.exe", others: ["orca-slicer", "OrcaSlicer", "orca_slicer"] },
  prusa: {
    name: "PrusaSlicer",
    windows: "prusa-slicer-console.exe",
    others: ["prusa-slicer-console", "prusa-slicer", "PrusaSlicer"],
  },
};
type Slicer = keyof typeof specs;
type Pair = { file: string; sha256: string; version: string; tested: boolean };
const names: Slicer[] = ["orca", "prusa"];
const digest = /^[a-f0-9]{64}$/;
const version = /^[0-9][a-zA-Z0-9._+-]{0,62}$/;
const win = process.platform === "win32";
const prefix = (slicer: Slicer) => "CADFORAI_VIEWER_" + slicer.toUpperCase() + "_";
const record = (root: string, slicer: Slicer) => join(root, "slicer-" + slicer + ".json");

export function validSlicer(slicer: Slicer, file: string) {
  if (
    typeof file !== "string" ||
    file !== file.trim() ||
    file.length > 4096 ||
    !isAbsolute(file) ||
    normalize(file) !== file ||
    /^[\\/]{2}/.test(file) ||
    /["%$\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069]/.test(file)
  )
    return false;
  const name = basename(file);
  return win
    ? /^[a-zA-Z]:\\[^:]+$/.test(file) && name.toLowerCase() === specs[slicer].windows
    : specs[slicer].others.includes(name);
}

async function hash(slicer: Slicer, file: string) {
  try {
    if (!validSlicer(slicer, file)) throw Error();
    const info = lstatSync(file);
    const target = realpathSync.native(file);
    if (
      !info.isFile() ||
      info.isSymbolicLink() ||
      !info.size ||
      info.size > 1024 ** 3 ||
      (win ? file.toLowerCase() !== target.toLowerCase() : file !== target)
    )
      throw Error();
    const digest = createHash("sha256");
    for await (const chunk of createReadStream(file)) digest.update(chunk);
    return digest.digest("hex");
  } catch {
    throw new EngineError("E_SLICER_FILE");
  }
}

function read(root: string, slicer: Slicer): Pair | undefined {
  const path = record(root, slicer);
  try {
    const info = lstatSync(path, { throwIfNoEntry: false });
    if (!info) return;
    if (!info.isFile() || info.isSymbolicLink() || info.nlink !== 1 || info.size > 16384) throw Error();
    const item = JSON.parse(readFileSync(path, "utf8"));
    if (
      item?.cadforai !== 1 ||
      item.slicer !== slicer ||
      !validSlicer(slicer, item.file) ||
      typeof item.sha256 !== "string" ||
      !digest.test(item.sha256) ||
      typeof item.version !== "string" ||
      !version.test(item.version) ||
      typeof item.tested !== "boolean"
    )
      throw Error();
    return { file: item.file, version: item.version, sha256: item.sha256, tested: item.tested };
  } catch {
    throw new EngineError("E_SLICER_SETTINGS");
  }
}

function external(slicer: Slicer, env: NodeJS.ProcessEnv) {
  const key = prefix(slicer);
  return env[key + "EXE"] !== undefined || env[key + "SHA256"] !== undefined;
}

export function pairedSlicers(root: string, env: NodeJS.ProcessEnv) {
  const result = { ...env };
  for (const slicer of names) {
    if (external(slicer, env)) continue;
    const key = prefix(slicer);
    try {
      const item = read(root, slicer);
      if (!item) continue;
      result[key + "EXE"] = item.file;
      result[key + "SHA256"] = item.sha256;
    } catch {
      // Invalid saved choices must not substitute a different executable.
      result[key + "EXE"] = "";
    }
  }
  return result;
}

export async function slicerDetails(root: string, env: NodeJS.ProcessEnv) {
  return Promise.all(
    names.map(async (slicer) => {
      const label = { id: slicer, name: specs[slicer].name };
      if (external(slicer, env)) return { ...label, state: "external" };
      try {
        const item = read(root, slicer);
        if (!item) return { ...label, state: "default" };
        let ok = false;
        try {
          ok = (await hash(slicer, item.file)) === item.sha256;
        } catch {
          /* moved executable */
        }
        return {
          ...label,
          state: ok ? "paired" : "changed",
          file: item.file,
          version: item.version,
          tested: item.tested,
        };
      } catch {
        return { ...label, state: "invalid" };
      }
    }),
  );
}

async function probe(executable: string, env: NodeJS.ProcessEnv, slicer: Slicer, file: string, sha256: string) {
  const work = mkdtempSync(join(tmpdir(), "cad-test-slicer-"));
  try {
    const isolated = { ...env };
    for (const key of [
      "HOME",
      "USERPROFILE",
      "APPDATA",
      "LOCALAPPDATA",
      "XDG_CONFIG_HOME",
      "XDG_CACHE_HOME",
      "XDG_DATA_HOME",
      "XDG_STATE_HOME",
      "TEMP",
      "TMP",
      "TMPDIR",
      "CADFORAI_WORKSPACE",
    ])
      isolated[key] = work;
    isolated[prefix(slicer) + "EXE"] = file;
    isolated[prefix(slicer) + "SHA256"] = sha256;
    const { stdout } = await execute(executable, ["view", "--check-slicer", slicer, "--json"], {
      cwd: work,
      env: isolated,
      timeout: 160000,
      windowsHide: true,
      shell: false,
      maxBuffer: 16384,
    });
    const result = JSON.parse(stdout);
    if (
      result?.ok !== true ||
      result.slicer !== slicer ||
      typeof result.version !== "string" ||
      !version.test(result.version) ||
      !Array.isArray(result.warnings)
    )
      throw Error();
    return {
      file,
      sha256,
      version: result.version as string,
      tested: !result.warnings.includes("W_SLICER_UNTESTED"),
    };
  } catch {
    throw new EngineError("E_SLICER_PROBE");
  } finally {
    rmSync(work, { recursive: true, force: true, maxRetries: 4, retryDelay: 200 });
  }
}

export async function slicerAction(
  root: string,
  env: NodeJS.ProcessEnv,
  engine: () => string,
  id: string,
  forget: boolean,
) {
  if ((id !== "orca" && id !== "prusa") || external(id, env)) throw new EngineError("E_SLICER_SETTINGS");
  const path = record(root, id);
  const name = specs[id].name;
  const snapshot = () => {
    const info = lstatSync(path, { throwIfNoEntry: false });
    if (!info) return "";
    if (!info.isFile() || info.nlink !== 1 || info.size > 16384) throw new EngineError("E_SLICER_SETTINGS");
    return createHash("sha256").update(readFileSync(path)).digest("hex");
  };
  const before = snapshot();
  const cancelled = "Cancelled. The slicer selection is unchanged.";
  const reopen = " Reopen project windows to use the new setting.";
  const confirm = async (message: string, detail: string, verb: string) =>
    (
      await dialog.showMessageBox({
        type: "question",
        message,
        detail,
        buttons: ["Cancel", verb],
        cancelId: 0,
        defaultId: 0,
        noLink: true,
      })
    ).response === 1;
  if (forget) {
    if (!before) return "No saved selection.";
    if (
      !(await confirm(
        "Forget the selected " + name + "?",
        "New windows will use standard installation locations. The program and its profiles stay on disk.",
        "Forget selection",
      ))
    )
      return cancelled;
    if (snapshot() !== before) throw new EngineError("E_SLICER_SETTINGS");
    rmSync(path);
    return "Selection removed." + reopen;
  }
  const selected = await dialog.showOpenDialog({
    title: "Choose " + (win ? specs[id].windows : name),
    properties: ["openFile"],
    filters: win ? [{ name, extensions: ["exe"] }] : undefined,
  });
  if (selected.canceled) return cancelled;
  const file = selected.filePaths[0];
  const sha256 = await hash(id, file);
  const command = engine();
  if (
    !(await confirm(
      "Run a local test with " + name + "?",
      "Only run a trusted installation. This starts the selected program with your account permissions and slices a temporary 10 mm cube. No printer connection is requested.\n\n" +
        file +
        "\nSHA-256 " +
        sha256,
      "Test slicer",
    ))
  )
    return cancelled;
  if (engine() !== command || (await hash(id, file)) !== sha256) throw new EngineError("E_SLICER_SETTINGS");
  const item = await probe(command, env, id, file, sha256);
  if (
    !(await confirm(
      "Use " + name + " " + item.version + " in the viewer?",
      file +
        (item.tested ? "" : "\nThis version is outside the tested range. Verify the generated G-code.") +
        "\n\nA changed executable must be reviewed again. CLI settings and printer profiles stay unchanged.",
      "Use this slicer",
    ))
  )
    return cancelled;
  if (snapshot() !== before || (await hash(id, file)) !== sha256) throw new EngineError("E_SLICER_SETTINGS");
  const temp = join(root, ".slicer-" + randomUUID() + ".tmp");
  try {
    writeFileSync(temp, JSON.stringify({ cadforai: 1, slicer: id, ...item }), { mode: 0o600, flag: "wx" });
    renameSync(temp, path);
  } finally {
    rmSync(temp, { force: true });
  }
  return name + " " + item.version + " selected." + reopen;
}
