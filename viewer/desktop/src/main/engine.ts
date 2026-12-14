import { spawn } from "node:child_process";
import { existsSync, statSync } from "node:fs";
import { isAbsolute, resolve } from "node:path";
import { EngineError, engineFileError } from "./diagnostics";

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

export function start(target: string, cwd: string, executable: string) {
  const child = spawn(
    executable,
    ["view", "--port", "0", "--no-open", "--json", "--lifeline", "--app", "desktop", "--", target],
    {
      shell: false,
      windowsHide: true,
      cwd,
      env: environment(),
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
  const ready = new Promise<URL>((resolve, reject) => {
    const timer = setTimeout(() => fail(new EngineError("E_ENGINE_TIMEOUT")), 15000);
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
        resolve(launchURL(text.slice(0, newline)));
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
  return { ready, closed, stop };
}
