/** Verified, user-initiated engine upgrades. No shell, index, inherited pip settings or automatic downloads. */
import { createHash, randomUUID } from "node:crypto";
import { execFile } from "node:child_process";
import {
  createReadStream,
  lstatSync,
  mkdirSync,
  mkdtempSync,
  readdirSync,
  readFileSync,
  realpathSync,
  renameSync,
  rmSync,
  statfsSync,
  writeFileSync,
} from "node:fs";
import { copyFile } from "node:fs/promises";
import { devNull } from "node:os";
import { basename, isAbsolute, join, normalize, parse } from "node:path";
import { promisify } from "node:util";
import { environment } from "./engine";
import { EngineError } from "./diagnostics";
import { validateRuntime, verifyRuntime, type Runtime } from "./runtime";
import { remember } from "./setup";

const execute = promisify(execFile);
const digest = /^[a-f0-9]{64}$/i;
const version = /^\d+(?:\.\d+){1,3}(?:(?:a|b|rc)\d+)?(?:\.post\d+)?(?:\.dev\d+)?(?:\+[0-9a-z]+(?:\.[0-9a-z]+)*)?$/;
const win = process.platform === "win32";
const bin = win ? "Scripts" : "bin";
const suffix = win ? ".exe" : "";
export const manifest = "cadforai-install.json";
type File = { file: string; size: number; sha256: string };
type Kit = {
  cadforai: number;
  python: string;
  platform: string;
  arch: string;
  version: string;
  launcher: string;
  wheels: File[];
  runtime?: Runtime;
};
type Progress = (step: string) => void;

function local(file: string, directory = false) {
  if (!isAbsolute(file) || /^[\\/]{2}/.test(file) || file.split(/[\\/]/).includes(".."))
    throw new EngineError("E_SETUP_MANIFEST");
  const info = lstatSync(file);
  const physical = realpathSync.native(file);
  if (
    (win ? physical.toLowerCase() !== normalize(file).toLowerCase() : physical !== normalize(file)) ||
    info.isSymbolicLink() ||
    !(directory ? info.isDirectory() : info.isFile())
  )
    throw new EngineError("E_SETUP_MANIFEST");
  return info;
}

async function hash(file: string): Promise<string> {
  const hasher = createHash("sha256");
  for await (const chunk of createReadStream(file)) hasher.update(chunk);
  return hasher.digest("hex");
}

export function readKit(folder: string, checksum: string): Kit {
  try {
    local(folder, true);
    const path = join(folder, manifest);
    if (!digest.test(checksum) || local(path).size > 1024 * 1024) throw Error();
    const raw = readFileSync(path);
    if (createHash("sha256").update(raw).digest("hex") !== checksum.toLowerCase()) throw Error();
    const kit = JSON.parse(raw.toString("utf8")) as Kit;
    if (
      kit?.cadforai !== 1 ||
      typeof kit.version !== "string" ||
      kit.version.length > 96 ||
      !version.test(kit.version) ||
      !Array.isArray(kit.wheels) ||
      !kit.wheels.length ||
      kit.wheels.length > 2048 ||
      typeof kit.launcher !== "string" ||
      !/^cadforai_launcher-[0-9a-z.+]+-py3-none-any\.whl$/.test(kit.launcher)
    )
      throw Error();
    const names = new Set<string>();
    for (const wheel of kit.wheels) {
      if (
        typeof wheel.file !== "string" ||
        !/^[a-zA-Z0-9][a-zA-Z0-9_.+!-]{1,224}\.whl$/.test(wheel.file) ||
        names.has(wheel.file.toLowerCase()) ||
        !Number.isSafeInteger(wheel.size) ||
        wheel.size <= 0 ||
        wheel.size > 2 ** 32 ||
        typeof wheel.sha256 !== "string" ||
        !digest.test(wheel.sha256)
      )
        throw Error();
      names.add(wheel.file.toLowerCase());
    }
    if (
      !kit.wheels.some((w) => w.file === kit.launcher) ||
      !kit.wheels.some((w) => w.file.startsWith("cad_for_ai-" + kit.version + "-"))
    )
      throw Error();
    if (
      kit.platform !== process.platform ||
      kit.arch !== process.arch ||
      typeof kit.python !== "string" ||
      !/^3\.1[0-4]$/.test(kit.python)
    )
      throw new EngineError("E_SETUP_PLATFORM");
    if (kit.runtime !== undefined) {
      if (!win) throw new EngineError("E_SETUP_PLATFORM");
      validateRuntime(kit.runtime, kit.python);
    }
    return kit;
  } catch (error) {
    throw error instanceof EngineError ? error : new EngineError("E_SETUP_MANIFEST");
  }
}

export function paths(data: string) {
  const root = join(data, "desktop");
  const launcher = join(root, "launcher");
  const venv = join(launcher, "venv");
  return {
    root,
    launcher,
    venv,
    python: join(venv, bin, "python" + suffix),
    manager: join(venv, bin, "cadforai-engine" + suffix),
    command: join(venv, bin, "cadforai" + suffix),
    receipt: join(launcher, "receipt.json"),
  };
}

type Receipt = { command: string; manager: string; wheel: string };
type Swap = {
  backup?: string;
  original?: Receipt;
  selection?: Buffer;
  committed?: Buffer;
  created?: bigint;
};

function present(path: string) {
  return lstatSync(path, { throwIfNoEntry: false }) !== undefined;
}

async function validateLauncher(data: string): Promise<Receipt> {
  const files = paths(data);
  try {
    local(files.launcher, true);
    local(files.venv, true);
    const receipt = local(files.receipt);
    if (receipt.size > 1024 || receipt.nlink !== 1) throw Error();
    const record = JSON.parse(readFileSync(files.receipt, "utf8"));
    if (typeof record?.wheel !== "string" || !digest.test(record.wheel)) throw Error();
    for (const key of ["command", "manager"] as const) {
      if (local(files[key]).nlink !== 1 || typeof record[key] !== "string" || !digest.test(record[key])) throw Error();
      if ((await hash(files[key])) !== record[key]) throw Error();
    }
    return record;
  } catch {
    throw new EngineError("E_SETUP_LAUNCHER");
  }
}

export async function launcherReview(data: string, kit: Kit) {
  if (!present(paths(data).launcher)) return;
  const record = await validateLauncher(data);
  const wheel = kit.wheels.find((item) => item.file === kit.launcher)!;
  if (record.wheel !== wheel.sha256) return { from: record.wheel, to: wheel.sha256 };
}

function selection(path: string) {
  if (!present(path)) return;
  if (local(path).size > 65536) throw new EngineError("E_SETUP_LAUNCHER");
  return readFileSync(path);
}

async function restoreLauncher(data: string, swap: Swap, requested: string) {
  const files = paths(data);
  try {
    // Both directories stay outside the disposable work folder, even if Windows blocks a rename.
    if (present(files.launcher)) {
      local(files.launcher, true);
      if (lstatSync(files.launcher, { bigint: true }).ino !== swap.created) throw Error();
      renameSync(files.launcher, join(files.root, "launcher-failed-" + randomUUID()));
    }
    local(swap.backup!, true);
    renameSync(swap.backup!, files.launcher);
    if (JSON.stringify(await validateLauncher(data)) !== JSON.stringify(swap.original)) throw Error();
    const path = join(files.root, "engine", "current.json");
    const now = selection(path);
    if (now && !now.equals(swap.selection ?? Buffer.alloc(0))) {
      // The manager can commit before the final pairing write fails. Never undo an unrelated switch.
      const state = JSON.parse(now.toString("utf8"));
      const previous = swap.selection ? JSON.parse(swap.selection.toString("utf8")).version : null;
      if (!swap.committed?.equals(now) || state.version !== requested || state.previous !== previous) throw Error();
      if (swap.selection) {
        const temp = join(files.root, "selection-" + randomUUID() + ".tmp");
        writeFileSync(temp, swap.selection, { flag: "wx", mode: 0o600 });
        renameSync(temp, path);
      } else {
        renameSync(path, join(files.root, "selection-failed-" + randomUUID() + ".json"));
      }
    } else if (!now && swap.selection) throw Error();
  } catch {
    throw new EngineError("E_SETUP_LAUNCHER_RECOVERY");
  }
}

async function run(command: string, args: string[], work: string, timeout = 120000) {
  const env = environment();
  for (const key of Object.keys(env)) if (/^(PIP|UV|VIRTUAL_ENV|CONDA)/i.test(key)) delete env[key];
  for (const key of [
    "HOME",
    "USERPROFILE",
    "APPDATA",
    "LOCALAPPDATA",
    "XDG_CONFIG_HOME",
    "XDG_CACHE_HOME",
    "XDG_DATA_HOME",
    "XDG_STATE_HOME",
    "TMP",
    "TEMP",
    "TMPDIR",
  ])
    env[key] = work;
  env.PIP_CONFIG_FILE = devNull;
  const { stdout } = await execute(command, args, {
    cwd: work,
    env,
    timeout,
    windowsHide: true,
    shell: false,
    maxBuffer: 1024 * 1024,
  });
  return stdout;
}

async function verifyWheels(destination: string, folder: string, kit: Kit, progress: Progress) {
  try {
    const runtime = kit.runtime ? validateRuntime(kit.runtime, kit.python) : 0;
    const wheelBytes = kit.wheels.reduce((size, item) => size + item.size, 0);
    const total = wheelBytes + runtime;
    const disk = statfsSync(destination);
    const required = 2 * 1024 ** 3 + total;
    if (disk.bavail * disk.bsize < required) throw new EngineError("E_SETUP_DISK");
    const wheels = readdirSync(folder).filter((file) => file.toLowerCase().endsWith(".whl"));
    if (wheels.length !== kit.wheels.length) throw new EngineError("E_SETUP_MANIFEST");
    let checked = 0;
    for (const item of kit.wheels) {
      const file = join(folder, item.file);
      if (local(file).size !== item.size || (await hash(file)) !== item.sha256.toLowerCase()) throw Error();
      checked += item.size;
      progress("Verifying package · " + Math.floor((100 * checked) / wheelBytes) + "%");
    }
    if (kit.runtime) await verifyRuntime(folder, kit.runtime, kit.python, hash, progress);
    return { total, required };
  } catch (error) {
    throw error instanceof EngineError ? error : new EngineError("E_SETUP_MANIFEST");
  }
}

// Only suggest a location for the native file chooser. Nothing on PATH, in a
// project or in the Windows Store aliases directory is run to find Python.
export function pythonHint(python: string, env: NodeJS.ProcessEnv = process.env) {
  if (!win || !/^3\.1[0-4]$/.test(python)) return;
  const name = "Python" + python.replace(".", "");
  const candidates = [
    env.LOCALAPPDATA && join(env.LOCALAPPDATA, "Programs", "Python", name),
    env.LOCALAPPDATA && join(env.LOCALAPPDATA, "Python", "pythoncore-" + python + "-64"),
    env.ProgramFiles && join(env.ProgramFiles, name),
    env.SystemRoot && join(parse(env.SystemRoot).root, name),
  ];
  for (const directory of candidates) {
    if (!directory) continue;
    const file = join(directory, "python.exe");
    try {
      if (local(file).size > 0) return file;
    } catch {
      // Missing installation, inaccessible location or redirected path.
    }
  }
}

export async function inspectKit(data: string, folder: string, checksum: string, progress: Progress = () => {}) {
  const kit = readKit(folder, checksum);
  const files = paths(data);
  const managed = present(files.launcher);
  const upgrade = Boolean(await launcherReview(data, kit));
  const { total, required } = await verifyWheels(data, folder, kit, progress);
  return {
    version: kit.version,
    arch: kit.arch,
    platform: kit.platform,
    python: kit.python,
    wheels: kit.wheels.length,
    total,
    required,
    launcher: upgrade ? "upgrade" : managed ? "reuse" : "new",
    hint: (!managed || upgrade) && !kit.runtime ? pythonHint(kit.python) : undefined,
    runtime: kit.runtime?.version,
  };
}

async function checkPython(python: string, kit: Kit, work: string, progress: Progress) {
  progress("Checking Python " + kit.python);
  if (
    !isAbsolute(python) ||
    /^[\\/]{2}/.test(python) ||
    python.split(/[\\/]/).includes("..") ||
    !/^python(?:3(?:\.\d+)?)?(?:\.exe)?$/i.test(basename(python))
  )
    throw new EngineError("E_SETUP_PLATFORM");
  try {
    if (win) local(python);
    const output = await run(
      python,
      [
        "-I",
        "-c",
        "import platform,sys,sysconfig,venv,ensurepip;" +
          "cpu=sysconfig.get_platform().removeprefix('win-') if sys.platform=='win32' else platform.machine();" +
          "print('%s.%s'%sys.version_info[:2],cpu.lower(),int(bool(sysconfig.get_config_var('Py_GIL_DISABLED'))))",
      ],
      work,
      15000,
    );
    const [runtime, cpu, freeThreaded] = output.trim().split(" ");
    const arch = cpu === "x86_64" || cpu === "amd64" ? "x64" : cpu === "aarch64" ? "arm64" : cpu;
    const abi = "cp" + kit.python.replace(".", "") + (freeThreaded === "1" ? "t" : "");
    if (
      runtime !== kit.python ||
      !["0", "1"].includes(freeThreaded) ||
      arch !== kit.arch ||
      kit.wheels.some(({ file }) => {
        const tag = file.split("-").at(-2);
        return tag && /^cp\d+t?$/.test(tag) && tag !== abi;
      })
    )
      throw Error();
  } catch {
    throw new EngineError("E_SETUP_PLATFORM");
  }
}

async function bootstrap(data: string, install: Installation, kit: Kit, work: string, progress: Progress, swap: Swap) {
  const { folder, upgradeFrom } = install;
  const files = paths(data);
  const wheel = kit.wheels.find((w) => w.file === kit.launcher)!;
  // Always recheck the package, even after a successful read-only inspection.
  await verifyWheels(files.root, folder, kit, progress);
  if (present(files.launcher)) {
    const record = await validateLauncher(data);
    if (record.wheel === wheel.sha256) {
      await checkPython(files.python, kit, work, progress);
      return record;
    }
    if (!upgradeFrom || upgradeFrom !== record.wheel) throw new EngineError("E_SETUP_LAUNCHER_REVIEW");
    swap.original = record;
  } else if (upgradeFrom) throw new EngineError("E_SETUP_LAUNCHER_REVIEW");
  const python =
    install.python || (kit.runtime && (await verifyRuntime(folder, kit.runtime, kit.python, hash, progress, work)));
  if (!python) throw new EngineError("E_SETUP_PLATFORM");
  await checkPython(python, kit, work, progress);

  progress("Preparing the stable AI launcher…");
  const copy = join(work, wheel.file);
  await copyFile(join(folder, wheel.file), copy);
  if ((await hash(copy)) !== wheel.sha256) throw new EngineError("E_SETUP_MANIFEST");
  if (swap.original) {
    if (JSON.stringify(await validateLauncher(data)) !== JSON.stringify(swap.original))
      throw new EngineError("E_SETUP_LAUNCHER_REVIEW");
    swap.selection = selection(join(files.root, "engine", "current.json"));
    const backup = join(files.root, "launcher-backup-" + randomUUID());
    // Virtual environments contain absolute paths. Create the replacement at the stable path.
    renameSync(files.launcher, backup);
    swap.backup = backup;
  }
  mkdirSync(files.launcher, { mode: 0o700 });
  swap.created = lstatSync(files.launcher, { bigint: true }).ino;
  try {
    await run(python, ["-I", "-m", "venv", "--copies", files.venv], work, 180000);
    await run(
      files.python,
      [
        "-I",
        "-m",
        "pip",
        "--isolated",
        "--disable-pip-version-check",
        "--no-input",
        "--no-cache-dir",
        "install",
        "--require-virtualenv",
        "--no-index",
        "--no-deps",
        copy,
      ],
      work,
    );
    const receipt = {
      wheel: wheel.sha256,
      command: await hash(files.command),
      manager: await hash(files.manager),
    };
    writeFileSync(files.receipt, JSON.stringify(receipt), {
      flag: "wx",
      mode: 0o600,
    });
    return await validateLauncher(data);
  } catch {
    // Only the fresh launcher directory from this attempt may be removed.
    if (!swap.backup) {
      local(files.launcher, true);
      if (lstatSync(files.launcher, { bigint: true }).ino === swap.created)
        rmSync(files.launcher, { recursive: true, force: true, maxRetries: 4 });
    }
    throw new EngineError("E_SETUP_LAUNCHER");
  }
}

export type Installation = {
  folder: string;
  checksum: string;
  python: string;
  upgradeFrom?: string;
};
async function withSetupLock<T>(data: string, operation: (work: string) => Promise<T>): Promise<T> {
  const files = paths(data);
  local(files.root, true);
  const work = mkdtempSync(join(files.root, ".setup-"));
  const lock = join(files.root, ".setup.lock");
  let locked = false;
  try {
    try {
      writeFileSync(lock, "", { flag: "wx", mode: 0o600 });
      locked = true;
    } catch {
      throw new EngineError("E_SETUP_BUSY");
    }
    return await operation(work);
  } finally {
    if (locked) rmSync(lock, { force: true });
    rmSync(work, {
      recursive: true,
      force: true,
      maxRetries: 6,
      retryDelay: 200,
    });
  }
}

type Older = { version: string; bytes: number; files: number; approve_sha256: string };

/** Recheck ownership, selection and the reviewed version under the launcher's installation lock. */
export async function olderEngines(
  data: string,
  restore: boolean,
  requested: string,
  confirm: (item: Older) => Promise<boolean>,
) {
  const files = paths(data);
  if (requested && (requested.length > 96 || !version.test(requested))) throw new EngineError("E_SETUP_CLEANUP");
  return withSetupLock(data, async (work) => {
    try {
      const original = await validateLauncher(data);
      const args = [
        "cleanup",
        "--desktop-root",
        files.root,
        ...(restore ? ["--restore"] : []),
        ...(requested ? ["--version", requested] : []),
      ];
      const plan = JSON.parse(await run(files.manager, [...args, "--dry-run"], work, 600000));
      const validVersion = (v: unknown) => typeof v === "string" && v.length <= 96 && version.test(v);
      if (
        plan?.ok !== true ||
        plan.action !== "cleanup" ||
        plan.dry_run !== true ||
        plan.operation !== (restore ? "restore" : "quarantine") ||
        !validVersion(plan.current) ||
        !validVersion(plan.previous) ||
        plan.current === plan.previous ||
        !Array.isArray(plan.candidates) ||
        !Array.isArray(plan.skipped) ||
        plan.candidates.length > 200
      )
        throw Error();
      const items = (plan.candidates as Older[]).map((item) => {
        if (
          !validVersion(item.version) ||
          [plan.current, plan.previous].includes(item.version) ||
          !Number.isSafeInteger(item.files) ||
          item.files <= 0 ||
          !Number.isSafeInteger(item.bytes) ||
          item.bytes < 0 ||
          typeof item.approve_sha256 !== "string" ||
          !digest.test(item.approve_sha256)
        )
          throw Error();
        return { version: item.version, files: item.files, bytes: item.bytes };
      });
      if (!requested) return { items, skipped: plan.skipped.length, current: plan.current, previous: plan.previous };
      if (items.length !== 1 || items[0].version !== requested) throw Error();
      const item = plan.candidates[0];
      if (!(await confirm(item))) return { cancelled: true };
      if (JSON.stringify(await validateLauncher(data)) !== JSON.stringify(original)) throw Error();
      const result = JSON.parse(await run(files.manager, [...args, "--approve", item.approve_sha256], work, 1200000));
      if (
        result?.ok !== true ||
        result.dry_run !== false ||
        result.action !== "cleanup" ||
        result.moved !== requested ||
        result.operation !== plan.operation ||
        result.current !== plan.current ||
        result.previous !== plan.previous
      )
        throw Error();
      return { moved: requested };
    } catch {
      throw new EngineError("E_SETUP_CLEANUP");
    }
  });
}

type RepairReview = {
  version: string;
  previous: string | null;
  changed: boolean;
  files: number;
  bytes: number;
};

/** Call only the verified existing manager. It binds approval to the damaged tree, selection and kit together. */
export async function repairEngine(
  data: string,
  folder: string,
  checksum: string,
  confirm: (plan: RepairReview) => Promise<boolean>,
  progress: Progress = () => {},
) {
  const files = paths(data);
  const kit = readKit(folder, checksum);
  return withSetupLock(data, async (work) => {
    try {
      const receipt = await validateLauncher(data);
      if (receipt.wheel !== kit.wheels.find((item) => item.file === kit.launcher)?.sha256)
        throw new EngineError("E_SETUP_REPAIR");
      await verifyWheels(files.root, folder, kit, progress);
      const args = [
        "repair",
        "--desktop-root",
        files.root,
        "--version",
        kit.version,
        "--wheelhouse",
        folder,
        "--lock-sha256",
        checksum,
        "--with-mcp",
      ];
      progress("Checking the selected installation and its backup requirements…");
      const plan = JSON.parse(await run(files.manager, [...args, "--dry-run"], work, 600000));
      if (
        plan?.ok !== true ||
        plan.action !== "repair" ||
        plan.dry_run !== true ||
        plan.version !== kit.version ||
        typeof plan.changed !== "boolean" ||
        (plan.previous !== null && (typeof plan.previous !== "string" || !version.test(plan.previous))) ||
        !Number.isSafeInteger(plan.bytes) ||
        plan.bytes < 0 ||
        !Number.isSafeInteger(plan.files) ||
        plan.files < 0 ||
        typeof plan.approve_sha256 !== "string" ||
        !digest.test(plan.approve_sha256)
      )
        throw new EngineError("E_SETUP_REPAIR");
      const { version: active, previous, changed, bytes, files: count } = plan;
      if (!(await confirm({ version: active, previous, changed, files: count, bytes }))) return;
      if (JSON.stringify(await validateLauncher(data)) !== JSON.stringify(receipt))
        throw new EngineError("E_SETUP_LAUNCHER");
      progress("Saving the original installation, rebuilding the engine and testing it…");
      const result = JSON.parse(await run(files.manager, [...args, "--approve", plan.approve_sha256], work, 1800000));
      if (
        result?.ok !== true ||
        result.action !== "repair" ||
        result.dry_run !== false ||
        result.version !== kit.version ||
        result.previous !== previous ||
        result.approve_sha256 !== plan.approve_sha256 ||
        typeof result.backup !== "string" ||
        !/^\.repair-backup-[a-zA-Z0-9_-]+$/.test(result.backup)
      )
        throw new EngineError("E_SETUP_REPAIR");
      return { engine: kit.version, backup: result.backup as string };
    } catch (error) {
      if (present(join(files.root, "engine", ".repair.json"))) throw new EngineError("E_SETUP_REPAIR_RECOVERY");
      throw error instanceof EngineError ? error : new EngineError("E_SETUP_REPAIR");
    }
  });
}

export async function changeEngine(data: string, install: Installation | null, progress: Progress = () => {}) {
  const files = paths(data);
  const kit = install ? readKit(install.folder, install.checksum) : undefined;
  mkdirSync(files.root, { recursive: true, mode: 0o700 });
  return withSetupLock(data, async (work) => {
    const swap: Swap = {};
    try {
      const receipt =
        kit && install ? await bootstrap(data, install, kit, work, progress, swap) : await validateLauncher(data);
      const root = ["--desktop-root", files.root];
      let args = ["rollback", ...root];
      if (kit && install) {
        const state = JSON.parse(await run(files.manager, ["status", ...root], work));
        if (state?.ok !== true || (swap.backup && state.launcher_wheel_sha256 !== receipt.wheel))
          throw new EngineError("E_SETUP_LAUNCHER");
        if (state.version === kit.version) args = ["check", ...root];
        else if (state.previous !== kit.version)
          args = [
            "install",
            ...root,
            "--wheelhouse",
            install.folder,
            "--version",
            kit.version,
            "--with-mcp",
            "--lock-sha256",
            install.checksum,
          ];
      }
      progress(args[0] === "install" ? "Installing and testing the CAD engine…" : "Checking the selected engine…");
      const result = JSON.parse(await run(files.manager, args, work, 1800000));
      if (
        result?.ok !== true ||
        typeof result.version !== "string" ||
        !version.test(result.version) ||
        (kit && kit.version !== result.version)
      )
        throw Error();
      if (swap.backup) swap.committed = selection(join(files.root, "engine", "current.json"));
      if (JSON.stringify(await validateLauncher(data)) !== JSON.stringify(receipt))
        throw new EngineError("E_SETUP_LAUNCHER");
      const engine = remember(data, files.command, result.version, receipt.command);
      return {
        ok: true,
        engine,
        action: result.action,
        ...(swap.backup && { launcherBackup: basename(swap.backup) }),
      };
    } catch (error) {
      if (swap.backup) await restoreLauncher(data, swap, kit!.version);
      throw error instanceof EngineError ? error : new EngineError(install ? "E_SETUP_INSTALL" : "E_SETUP_ROLLBACK");
    }
  });
}
