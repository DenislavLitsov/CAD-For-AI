const test = require("node:test");
const assert = require("node:assert/strict");
const { spawnSync, execFileSync } = require("node:child_process");
const { mkdtempSync, mkdirSync, rmSync, readFileSync, writeFileSync } = require("node:fs");
const { join, basename, relative } = require("node:path");
const { tmpdir } = require("node:os");
const { createHash } = require("node:crypto");
const { verify, layout } = require("../scripts/package.cjs");
const { environment, command } = require("../out/main/engine");

test("package contains only the release entry points and the expected runtime safeguards", async () => {
  const digest = await verify();
  const { archive } = layout();
  assert.equal(readFileSync(archive + ".sha256", "utf8"), digest + "  " + basename(archive) + "\n");
});

test("archive extracts, opens the installed CAD engine and rejects changed pairings", async (t) => {
  const { binary: source, folder, archive, resources } = layout();
  const home = mkdtempSync(join(tmpdir(), "cad-package-"));
  t.after(() => rmSync(home, { recursive: true, force: true, maxRetries: 8, retryDelay: 200 }));
  const unpacked = join(home, "portable");
  mkdirSync(unpacked);
  execFileSync("tar", ["-xf", archive, "-C", unpacked], { windowsHide: true, timeout: 60000 });
  const root = process.platform === "linux" ? join(unpacked, basename(archive, ".tar.gz")) : unpacked;
  const binary = join(root, relative(folder, source));
  await verify({ binary, archive, resources: join(root, relative(folder, resources)) });
  const storage = join(home, "browser");
  mkdirSync(storage);
  const env = {
    ...environment(),
    HOME: home,
    USERPROFILE: home,
    APPDATA: join(home, "roaming"),
    LOCALAPPDATA: join(home, "local"),
    XDG_CACHE_HOME: join(home, "cache"),
    XDG_CONFIG_HOME: join(home, "config"),
    XDG_DATA_HOME: join(home, "data"),
    XDG_STATE_HOME: join(home, "state"),
  };
  const executable = command();
  function check(sha256, status) {
    writeFileSync(join(storage, "engine.json"), JSON.stringify({ cadforai: 1, executable, sha256 }));
    const run = spawnSync(binary, ["--user-data-dir=" + storage, "--check-engine"], {
      cwd: home,
      env,
      windowsHide: true,
      encoding: "utf8",
      timeout: 95000,
    });
    assert.equal(run.error, undefined);
    assert.equal(run.status, status, run.stderr);
  }
  check(createHash("sha256").update(readFileSync(executable)).digest("hex"), 0);
  check("0".repeat(64), 3);
});
