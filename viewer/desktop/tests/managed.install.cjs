// Deliberately opt-in. The operator must supply two approved wheelhouses and trusted hashes.
// Exercises the packaged app in a private profile, without invoking an operating system installer.
const assert = require("node:assert/strict");
const test = require("node:test");
const { spawnSync } = require("node:child_process");
const { mkdtempSync, readFileSync, mkdirSync, realpathSync, rmSync } = require("node:fs");
const { tmpdir } = require("node:os");
const { join, isAbsolute } = require("node:path");
const { layout } = require("../scripts/package.cjs");
const { environment } = require("../out/main/engine");
const { readKit, paths } = require("../out/main/offline");

test(
  "managed installation, update, recheck, rejected replacement and rollback",
  { timeout: 4800000 },
  async (t) => {
    const python = process.env.CADFORAI_TEST_PYTHON;
    assert.ok(python && isAbsolute(python), "Set CADFORAI_TEST_PYTHON to the trusted system interpreter.");
    const approved = (key) => {
      const folder = process.env[key],
        digest = process.env[key + "_SHA256"];
      assert.ok(folder && digest, "Set " + key + " and " + key + "_SHA256.");
      const kit = readKit(folder, digest);
      return {
        folder,
        digest,
        version: kit.version,
        wheel: kit.wheels.find((w) => w.file === kit.launcher).sha256,
      };
    };
    const first = approved("CADFORAI_TEST_KIT");
    const second = approved("CADFORAI_TEST_UPGRADE");
    assert.notEqual(first.version, second.version);
    const home = realpathSync.native(mkdtempSync(join(tmpdir(), "cad-update-")));
    const profile = join(home, "browser");
    mkdirSync(profile);
    t.after(() => rmSync(home, { recursive: true, force: true, maxRetries: 10, retryDelay: 200 }));
    const env = {
      ...environment(),
      HOME: home,
      USERPROFILE: home,
      APPDATA: join(home, "roaming"),
      LOCALAPPDATA: join(home, "local"),
      XDG_CACHE_HOME: join(home, "cache"),
      XDG_DATA_HOME: join(home, "data"),
      XDG_CONFIG_HOME: join(home, "config"),
      XDG_STATE_HOME: join(home, "state"),
      TEMP: home,
      TMP: home,
      TMPDIR: home,
    };
    delete env.FLATPAK_ID;
    function run(expect, ...args) {
      const proc = spawnSync(layout().binary, ["--user-data-dir=" + profile, ...args, "--json"], {
        cwd: home,
        env,
        encoding: "utf8",
        windowsHide: true,
        timeout: 1900000,
      });
      assert.equal(proc.error, undefined);
      assert.equal(proc.status, expect, proc.stdout);
      const result = JSON.parse(proc.stdout);
      assert.equal(result.ok, expect === 0);
      assert.doesNotMatch(proc.stdout, /\?t=|127\.0\.0\.1|[A-Za-z]:\\\\|\/tmp\//);
      return result;
    }
    const setup = (kit, expect, ...extra) =>
      run(expect, "--setup-from", kit.folder, "--sha256", kit.digest, "--python", python, ...extra);
    const install = (kit) => setup(kit, 0);
    const command = paths(profile).command;
    assert.deepEqual(install(first), { ok: true, engine: first.version, action: "install" });
    const launcher = readFileSync(command);
    if (first.wheel === second.wheel) {
      assert.deepEqual(install(second), { ok: true, engine: second.version, action: "install" });
    } else {
      const pairing = readFileSync(join(profile, "engine.json"));
      assert.equal(setup(second, 3).error.code, "E_SETUP_LAUNCHER_REVIEW");
      assert.deepEqual(readFileSync(join(profile, "engine.json")), pairing);
      assert.deepEqual(readFileSync(command), launcher);
      const result = setup(second, 0, "--upgrade-launcher-from", first.wheel);
      assert.equal(result.engine, second.version);
      assert.equal(result.action, "install");
      assert.match(result.launcherBackup, /^launcher-backup-[a-f0-9-]+$/);
      const backup = join(paths(profile).root, result.launcherBackup);
      assert.equal(JSON.parse(readFileSync(join(backup, "receipt.json"))).wheel, first.wheel);
      assert.equal(JSON.parse(readFileSync(paths(profile).receipt)).wheel, second.wheel);
    }
    const currentLauncher = readFileSync(command);
    assert.deepEqual(install(second), { ok: true, engine: second.version, action: "check" });
    const expected = readFileSync(join(profile, "engine.json"));
    const rejected = run(3, "--setup-from", first.folder, "--sha256", "0".repeat(64), "--python", python);
    assert.equal(rejected.error.code, "E_SETUP_MANIFEST");
    assert.deepEqual(readFileSync(join(profile, "engine.json")), expected);
    assert.deepEqual(run(0, "--rollback-engine"), { ok: true, engine: first.version, action: "rollback" });
    assert.deepEqual(readFileSync(command), currentLauncher);
    assert.equal(run(0, "--check-engine").engine, first.version);
  },
);
