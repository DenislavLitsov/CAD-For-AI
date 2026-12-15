/** Pairing is deliberately independent of the current project, shell PATH and other applications. */
import { createHash, randomUUID } from "node:crypto";
import {
  constants,
  accessSync,
  existsSync,
  mkdtempSync,
  readFileSync,
  renameSync,
  rmSync,
  statSync,
  writeFileSync,
} from "node:fs";
import { basename, isAbsolute, join } from "node:path";
import { tmpdir } from "node:os";
import { command, start } from "./engine";
import { EngineError, diagnostic, engineFileError } from "./diagnostics";

export const expectedName = process.platform === "win32" ? "cadforai.exe" : "cadforai";

function fingerprint(file: string) {
  if (
    typeof file !== "string" ||
    !isAbsolute(file) ||
    (process.platform === "win32" && !/^[a-z]:[\\/]/i.test(file)) ||
    basename(file).toLowerCase() !== expectedName
  )
    throw new EngineError("E_ENGINE_MISSING");
  try {
    const stat = statSync(file);
    if (!stat.isFile() || !stat.size || stat.size > 64 * 1024 * 1024) throw new EngineError("E_ENGINE_ACCESS");
    accessSync(file, constants.X_OK);
    return createHash("sha256").update(readFileSync(file)).digest("hex");
  } catch (error) {
    throw error instanceof EngineError ? error : engineFileError(error);
  }
}

export function selected(data: string, development: boolean, env = process.env): string {
  if (env.CADFORAI_COMMAND !== undefined) return command(env);
  const settings = join(data, "engine.json");
  if (existsSync(settings)) {
    let saved;
    try {
      saved = JSON.parse(readFileSync(settings, "utf8"));
    } catch {
      throw new EngineError("E_PAIR_INVALID");
    }
    if (
      saved?.cadforai !== 1 ||
      typeof saved.executable !== "string" ||
      typeof saved.sha256 !== "string" ||
      !/^[0-9a-f]{64}$/.test(saved.sha256)
    )
      throw new EngineError("E_PAIR_INVALID");
    if (fingerprint(saved.executable) !== saved.sha256) throw new EngineError("E_PAIR_CHANGED");
    return saved.executable;
  }
  if (development) return command(env);
  throw new EngineError("E_PAIR_MISSING");
}

export function guidance(reason: unknown) {
  const folder = process.platform === "win32" ? "Scripts" : "bin";
  const location =
    "Look for " +
    expectedName +
    " in your virtual environment’s " +
    folder +
    " folder. A managed installation may also provide a stable launcher in desktop/launcher/venv/" +
    folder +
    ".";
  const { msg, fix } = diagnostic(reason);
  return {
    message: msg,
    detail: fix + "\n\n" + location + "\n\nThe offline check opens a temporary model. Your project stays untouched.",
  };
}

function sample() {
  const vertices = ["0 0 0", "1 0 0", "0 1 0", "0 0 1"];
  return (
    "solid probe\n" +
    [
      [0, 2, 1],
      [0, 1, 3],
      [1, 2, 3],
      [2, 0, 3],
    ]
      .map(
        (triangle) =>
          "facet normal 0 0 0\nouter loop\n" +
          triangle.map((id) => "vertex " + vertices[id] + "\n").join("") +
          "endloop\nendfacet\n",
      )
      .join("") +
    "endsolid probe\n"
  );
}

export async function checkEngine(file: string) {
  const work = mkdtempSync(join(tmpdir(), "cadforai-probe-"));
  const target = join(work, "probe.stl");
  let engine: ReturnType<typeof start> | undefined;
  try {
    writeFileSync(target, sample());
    engine = start(target, work, file);
    const url = await engine.ready;
    const signal = AbortSignal.timeout(60000);
    const headers: Record<string, string> = { Origin: url.origin, "Content-Type": "application/json" };
    async function request(path: string, payload?: object) {
      try {
        const response = await fetch(url.origin + "/api/v1/" + path, {
          method: payload ? "POST" : "GET",
          redirect: "error",
          signal,
          headers,
          body: payload ? JSON.stringify(payload) : undefined,
        });
        if (!response.ok) throw new EngineError(path === "view" ? "E_ENGINE_STL" : "E_ENGINE_CONNECT");
        return await response.json();
      } catch (error) {
        if (error instanceof EngineError) throw error;
        throw new EngineError(signal.aborted ? "E_ENGINE_TIMEOUT" : "E_ENGINE_CONNECT");
      }
    }
    const session = await request("session", { code: url.searchParams.get("t") });
    headers["X-CadForAI-Session"] = session.secret;
    const hello = await request("hello");
    if (
      hello.protocol !== 1 ||
      hello.app !== "desktop" ||
      typeof hello.engine !== "string" ||
      !/^[0-9][0-9a-z+.!_-]{0,80}$/i.test(hello.engine)
    )
      throw new EngineError("E_ENGINE_PROTOCOL");
    if (!hello.ui) throw new EngineError("E_ENGINE_UI");
    const result = await request("view", { file: basename(target) });
    if (result.status !== "ready" || result.tris !== 4) throw new EngineError("E_ENGINE_STL");
    return hello.engine;
  } finally {
    await engine?.stop();
    rmSync(work, { recursive: true, force: true, maxRetries: 8, retryDelay: 100 });
  }
}

/** Persist only after the chosen executable successfully ran and stayed unchanged throughout. */
export async function pair(data: string, executable: string) {
  const sha256 = fingerprint(executable);
  const version = await checkEngine(executable);
  if (fingerprint(executable) !== sha256) throw new EngineError("E_PAIR_CHANGED");
  return remember(data, executable, version, sha256);
}

/** Used only after a manual probe or the managed installer's full viewer diagnostic. */
export function remember(data: string, executable: string, version: string, expected: string) {
  const sha256 = fingerprint(executable);
  if (sha256 !== expected) throw new EngineError("E_PAIR_CHANGED");
  const temporary = join(data, randomUUID() + ".tmp");
  try {
    writeFileSync(temporary, JSON.stringify({ cadforai: 1, executable, sha256, version }) + "\n", {
      flag: "wx",
      mode: 0o600,
    });
    renameSync(temporary, join(data, "engine.json"));
  } catch {
    throw new EngineError("E_PAIR_WRITE");
  } finally {
    rmSync(temporary, { force: true });
  }
  return version;
}
