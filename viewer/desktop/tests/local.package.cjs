const test = require("node:test");
const assert = require("node:assert/strict");
const { spawnSync, execFileSync } = require("node:child_process");
const { mkdtempSync, mkdirSync, rmSync, readFileSync, writeFileSync } = require("node:fs");
const { join, basename, relative } = require("node:path");
const { tmpdir } = require("node:os");
const { createHash } = require("node:crypto");
const { verify, layout, checkArtifacts } = require("../scripts/package.cjs");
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
  checkPairing(home, binary);
});

// Explicit opt-in runs only the outputs of a trusted local Linux build. The
// desktop packages are extracted to temporary folders without registering them.
if (process.platform === "linux" && process.env.CADFORAI_TEST_LINUX_INSTALLERS === "1") {
  test("Debian and AppImage commands check their own private engine pairings", async (t) => {
    await checkArtifacts(true);
    const { artifacts } = layout("linux", process.arch, true);
    for (const artifact of artifacts) {
      const home = mkdtempSync(join(tmpdir(), "CAD package test "));
      t.after(() => rmSync(home, { recursive: true, force: true, maxRetries: 8, retryDelay: 200 }));
      if (artifact.endsWith(".deb")) {
        execFileSync("dpkg-deb", ["--extract", artifact, join(home, "debian")], { timeout: 90000 });
        checkPairing(home, join(home, "debian", "opt", "CAD for AI", "cad-for-ai"));
      } else {
        assert.ok(artifact.endsWith(".AppImage"));
        execFileSync(artifact, ["--appimage-extract"], { cwd: home, timeout: 90000, stdio: "ignore" });
        checkPairing(home, join(home, "squashfs-root", "AppRun"));
      }
    }
  });
}

function checkPairing(home, binary) {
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
  const pairing = join(storage, "engine.json");
  function check(expectedFailure) {
    const run = spawnSync(binary, ["--user-data-dir=" + storage, "--check-engine", "--json"], {
      cwd: home,
      env,
      windowsHide: true,
      encoding: "utf8",
      timeout: 95000,
    });
    assert.equal(run.error, undefined);
    assert.equal(run.status, expectedFailure ? 3 : 0, run.stderr);
    assert.doesNotMatch(run.stderr, /ShaderCache/i);
    const result = JSON.parse(run.stdout);
    assert.equal(result.ok, !expectedFailure);
    if (expectedFailure) {
      assert.equal(result.error.code, expectedFailure);
      assert.ok(result.error.msg.length && result.error.fix.length);
    } else {
      assert.equal(result.protocol, 1);
      assert.ok(result.engine);
    }
    assert.doesNotMatch(run.stdout, /\?t=|127\.0\.0\.1|[A-Za-z]:\\\\|\/sensitive\//);
  }
  check("E_PAIR_MISSING");
  writeFileSync(pairing, "{");
  check("E_PAIR_INVALID");
  assert.equal(readFileSync(pairing, "utf8"), "{");
  const sha256 = createHash("sha256").update(readFileSync(executable)).digest("hex");
  const record = { cadforai: 1, executable, sha256 };
  writeFileSync(pairing, JSON.stringify({ ...record, executable: join(home, "missing", basename(executable)) }));
  check("E_ENGINE_MISSING");
  writeFileSync(pairing, JSON.stringify({ ...record, sha256: "0".repeat(64) }));
  // Repeat against the same profile to catch Windows shader-cache races on quick exits.
  for (let attempt = 0; attempt < 5; attempt++) check("E_PAIR_CHANGED");
  writeFileSync(pairing, JSON.stringify(record));
  check();
  assert.deepEqual(JSON.parse(readFileSync(pairing, "utf8")), record);
}
