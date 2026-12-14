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

export const expectedName = process.platform === "win32" ? "cadforai.exe" : "cadforai";

function fingerprint(file: string) {
  if (
    typeof file !== "string" ||
    !isAbsolute(file) ||
    (process.platform === "win32" && !/^[a-z]:[\\/]/i.test(file)) ||
    basename(file).toLowerCase() !== expectedName
  )
    throw Error("Select an installed " + expectedName + " executable.");
  const stat = statSync(file);
  if (!stat.isFile() || !stat.size || stat.size > 64 * 1024 * 1024) throw Error("Invalid CAD launcher");
  accessSync(file, constants.X_OK);
  return createHash("sha256").update(readFileSync(file)).digest("hex");
}

export function selected(data: string, development: boolean, env = process.env): string {
  if (env.CADFORAI_COMMAND !== undefined) return command(env);
  const settings = join(data, "engine.json");
  if (existsSync(settings)) {
    const saved = JSON.parse(readFileSync(settings, "utf8"));
    if (saved.cadforai !== 1 || fingerprint(saved.executable) !== saved.sha256) throw Error("CAD engine changed");
    return saved.executable;
  }
  if (development) return command(env);
  throw Error("No engine paired");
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
      const response = await fetch(url.origin + "/api/v1/" + path, {
        method: payload ? "POST" : "GET",
        redirect: "error",
        signal,
        headers,
        body: payload ? JSON.stringify(payload) : undefined,
      });
      if (!response.ok) throw Error("Engine check rejected");
      return response.json();
    }
    const session = await request("session", { code: url.searchParams.get("t") });
    headers["X-CadForAI-Session"] = session.secret;
    const hello = await request("hello");
    if (hello.protocol !== 1 || hello.app !== "desktop" || !hello.ui || typeof hello.engine !== "string")
      throw Error("Incompatible viewer assets");
    const result = await request("view", { file: basename(target) });
    if (result.status !== "ready" || result.tris !== 4) throw Error("The STL test did not complete");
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
  if (fingerprint(executable) !== sha256) throw Error("The selected engine changed");
  const temporary = join(data, randomUUID() + ".tmp");
  try {
    writeFileSync(temporary, JSON.stringify({ cadforai: 1, executable, sha256, version }) + "\n", {
      flag: "wx",
      mode: 0o600,
    });
    renameSync(temporary, join(data, "engine.json"));
  } finally {
    rmSync(temporary, { force: true });
  }
  return version;
}
