import { execFile, spawn } from "node:child_process";
import { randomBytes } from "node:crypto";
import { existsSync, statSync } from "node:fs";
import { isAbsolute, resolve } from "node:path";
import { promisify } from "node:util";
import { EngineError, engineFileError } from "./diagnostics";
import { pairedSlicers } from "./slicers";

/** Use a fixed executable. Neither the selected project nor PATH participates in discovery. */
export function command(env = process.env): string {
  const configured = env.CADFORAI_COMMAND;
  if (configured !== undefined) {
    if (!isAbsolute(configured) || !statSync(configured, { throwIfNoEntry: false })?.isFile())
      throw new EngineError("E_ENGINE_OVERRIDE");
    return configured;
  }
  const venv = resolve(__dirname, "../../../..", ".venv");
  const file = resolve(venv, process.platform === "win32" ? "Scripts/cadforai.exe" : "bin/cadforai");
  if (!existsSync(file)) throw new EngineError("E_PAIR_MISSING");
  return file;
}

export function environment(env = process.env): NodeJS.ProcessEnv {
  const clean = Object.fromEntries(
    Object.entries(env).filter(([key]) => !/^(?:PYTHON|CADFORAI_|NODE_OPTIONS|ELECTRON_)/i.test(key)),
  );
  // Only the viewer owner can opt into these local paths. The engine validates
  // both the file and the platform-specific executable name before use.
  for (const key of ["CADFORAI_VIEWER_ORCA_EXE", "CADFORAI_VIEWER_PRUSA_EXE", "CADFORAI_VIEWER_ORCA_SHA256","CADFORAI_VIEWER_PRUSA_SHA256"]) {
    if (env[key] !== undefined) clean[key] = env[key];
  }
  return {
    ...clean,
    CADFORAI_ALLOW_PLUGINS: "0",
    CADFORAI_ALLOW_SCRIPTS: "0",
    CADFORAI_DAEMON: "off",
    PYTHONUTF8: "1",
    PYTHONNOUSERSITE: "1",
    PYTHONSAFEPATH: "1",
  };
}

export function launchURL(line: string): URL {
  // Reject malformed records without copying a one-time login code into diagnostics.
  try {
    const { protocol, port, url } = JSON.parse(line);
    if (
      protocol === 1 &&
      Number.isInteger(port) &&
      port > 0 &&
      port <= 65535 &&
      typeof url === "string" &&
      url === "http://127.0.0.1:" + port + "/?t=" + new URL(url).searchParams.get("t") &&
      /\?t=[A-Za-z0-9_-]{43}$/.test(url)
    ) {
      return new URL(url);
    }
  } catch {
    // All boot protocol errors use the same redacted message.
  }
  throw new EngineError("E_ENGINE_PROTOCOL");
}

export type Target = string | { create: string } | { sample: true } | { recent: string };
const recentId = /^[a-f0-9]{32}$/;

export function projectArgs(target: Target): string[] {
  if (typeof target === "string" && isAbsolute(target)) return ["--", target];
  if (typeof target === "object" && target) {
    if ("sample" in target && target.sample === true) return ["--sample"];
    if ("recent" in target && typeof target.recent === "string" && recentId.test(target.recent))
      return ["--open-recent", target.recent];
    if ("create" in target && typeof target.create === "string") {
      const name = target.create.trim();
      if (
        name.length &&
        name.length <= 80 &&
        !/^[.]|[.]$|[\\/:*?"<>|\x00-\x1f]/.test(name) &&
        !/^(?:aux|con|prn|nul|com[1-9]|lpt[1-9])(?:\..*)?$/i.test(name)
      )
        return ["--new=" + name];
    }
  }
  throw new EngineError("E_PROJECT_OPEN");
}

export type Recent = { id: string; path: string; name: string; available: boolean; pinned: boolean };
export async function projects(cwd: string, executable: string): Promise<{ items: Recent[]; projectsDir: string }> {
  const { stdout } = await promisify(execFile)(executable, ["view", "--recent", "--json"], {
    cwd,
    env: environment(),
    shell: false,
    windowsHide: true,
    timeout: 15000,
    maxBuffer: 512 * 1024,
  });
  const reply = JSON.parse(stdout);
  if (
    typeof reply?.projectsDir !== "string" ||
    !isAbsolute(reply.projectsDir) ||
    !Array.isArray(reply.items) ||
    reply.items.length > 20
  )
    throw new EngineError("E_ENGINE_PROTOCOL");
  return {
    projectsDir: reply.projectsDir,
    items: reply.items.map((row: Recent) => {
      if (
        typeof row?.id !== "string" ||
        !recentId.test(row.id) ||
        typeof row.path !== "string" ||
        !isAbsolute(row.path) ||
        typeof row.name !== "string"
      )
        throw new EngineError("E_ENGINE_PROTOCOL");
      return {
        id: row.id,
        path: row.path,
        name: row.name,
        available: row.available === true,
        pinned: row.pinned === true,
      };
    }),
  };
}

/** Repeated failures stop at the fourth exit within a minute. */
export function restartDelay(exits: number[], now = Date.now()) {
  while (exits.length && now - exits[0] >= 60000) exits.shift();
  if (exits.length >= 3) return undefined;
  return 500 * 2 ** (exits.push(now) - 1);
}

export function start(target: Target, cwd: string, executable: string) {
  const child = spawn(
    executable,
    ["view", "--port", "0", "--no-open", "--json", "--lifeline", "--app", "desktop", ...projectArgs(target)],
    {
      shell: false,
      windowsHide: true,
      cwd,
      env: pairedSlicers(cwd,environment()),
      stdio: ["pipe", "pipe", "ignore"],
    },
  );
  const closed = new Promise<void>((resolve) => child.once("close", () => resolve()));
  let stopped = false;
  function stop() {
    if (!stopped) {
      stopped = true;
      child.stdin.end();
      const kill = setTimeout(() => child.kill(), 10000);
      kill.unref();
      void closed.then(() => clearTimeout(kill));
    }
    return closed;
  }
  // An early engine exit can close its pipe before the parent finishes writing EOF.
  child.stdin.on("error", () => stop());
  let project: string | undefined;
  let canReview = false;
  let pendingReview = false;
  async function trust(operation?: { approval: string; trust: boolean }) {
    if (stopped || !canReview || pendingReview) throw new EngineError("E_FOLDER_REVIEW");
    const request = randomBytes(16).toString("hex");
    pendingReview = true;
    try {
      return await new Promise<{
        path?: string;
        exact?: boolean;
        approval?: string;
        settings?: number;
        trusted: boolean;
      }>((resolve, reject) => {
        let text = "";
        const timer = setTimeout(failed, 12000);
        function finish() {
          clearTimeout(timer);
          child.stdout.off("data", receive);
          child.off("close", failed);
        }
        function failed() {
          finish();
          reject(new EngineError("E_FOLDER_REVIEW"));
        }
        function receive(chunk: string) {
          text += chunk;
          if (text.length > 16384) return failed();
          while (text.includes("\n")) {
            const pos = text.indexOf("\n");
            const line = text.slice(0, pos);
            text = text.slice(pos + 1);
            try {
              const reply = JSON.parse(line);
              if (reply.request !== request) continue;
              if (reply.ok !== true || typeof reply.trusted !== "boolean") return failed();
              if (
                !operation &&
                (typeof reply.path !== "string" ||
                  !isAbsolute(reply.path) ||
                  typeof reply.approval !== "string" ||
                  !/^[a-f0-9]{48}$/.test(reply.approval) ||
                  !Number.isSafeInteger(reply.settings) ||
                  typeof reply.exact !== "boolean")
              )
                return failed();
              finish();
              resolve(reply);
              return;
            } catch {
              return failed();
            }
          }
        }
        child.once("close", failed);
        child.stdout.on("data", receive);
        child.stdin.write(JSON.stringify({ request, action: operation ? "apply" : "review", ...operation }) + "\n");
      });
    } finally {
      pendingReview = false;
    }
  }
  const ready = new Promise<URL>((resolve, reject) => {
    const timer = setTimeout(
      () => fail(new EngineError("E_ENGINE_TIMEOUT")),
      typeof target === "object" && "sample" in target ? 120000 : 15000,
    );
    function fail(error: EngineError) {
      clearTimeout(timer);
      child.stdout.off("data", onData);
      reject(error);
      void stop();
    }
    const onClose = () => fail(new EngineError("E_ENGINE_START"));
    child.once("error", (err) => fail(engineFileError(err)));
    child.once("close", onClose);
    let text = "";
    child.stdout.setEncoding("utf8");
    function onData(chunk: string) {
      text += chunk;
      if (text.length > 4096) return fail(new EngineError("E_ENGINE_PROTOCOL"));
      const newline = text.indexOf("\n");
      if (newline < 0) return;
      clearTimeout(timer);
      child.stdout.off("data", onData);
      child.stdout.resume();
      try {
        const address = launchURL(text.slice(0, newline));
        canReview = JSON.parse(text.slice(0, newline)).folderReview === 1;
        if (typeof target === "object") {
          const path = JSON.parse(text.slice(0, newline)).project;
          if (typeof path !== "string" || !isAbsolute(path) || path.includes("\0"))
            throw new EngineError("E_ENGINE_PROTOCOL");
          project = path;
        }
        resolve(address);
        child.off("close", onClose);
      } catch {
        // The CLI can emit a structured error in place of its startup record.
        // Map only known codes and discard all untrusted text.
        try {
          const code = JSON.parse(text.slice(0, newline)).error?.code;
          if (code === "E_PARAM_RANGE") return fail(new EngineError("E_PROJECT_OPEN"));
          if (code === "E_DEP_MISSING") return fail(new EngineError("E_ENGINE_UI"));
        } catch {
          /* malformed startup record */
        }
        fail(new EngineError("E_ENGINE_PROTOCOL"));
      }
    }
    child.stdout.on("data", onData);
  });
  return {
    ready,
    closed,
    stop,
    trust,
    get project() {
      return project;
    },
  };
}
