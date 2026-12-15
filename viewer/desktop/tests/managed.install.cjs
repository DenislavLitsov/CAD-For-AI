// Deliberately opt-in. The operator must supply two approved wheelhouses and trusted hashes.
// Exercises the packaged app in a private profile, without invoking an operating system installer.
const assert = require("node:assert/strict");
const test = require("node:test");
const { spawnSync } = require("node:child_process");
const { mkdtempSync, readFileSync, mkdirSync, realpathSync, rmSync, renameSync, existsSync } = require("node:fs");
const { tmpdir } = require("node:os");
const { join, isAbsolute, resolve } = require("node:path");
const { layout } = require("../scripts/package.cjs");
const { environment } = require("../out/main/engine");
const { readKit, paths } = require("../out/main/offline");

// Exercise the real Electron renderer against the packaged installation. Redirect only native
// dialogs. The temporary launcher's Python process verifies, rebuilds and probes the real engine.
async function repairFromProjects(home, profile, env, kit) {
  const { _electron } = require("playwright");
  const engine = join(paths(profile).root, "engine");
  const pointer = join(engine, "current.json");
  const original = readFileSync(pointer);
  const command = process.platform === "win32" ? "Scripts/cadforai.exe" : "bin/cadforai";
  const selected = join(engine, kit.version, "venv", command);
  const marker = join(engine, ".repair.json");
  assert.equal(JSON.parse(original).version, kit.version);
  assert.equal(realpathSync.native(selected), selected);
  assert.ok(selected.startsWith(home + require("node:path").sep));
  renameSync(selected, selected + ".damaged");
  const app = await _electron.launch({
    executablePath: require("electron"),
    args: ["--user-data-dir=" + profile, resolve(__dirname, "..")],
    chromiumSandbox: true,
    env,
    cwd: home,
    timeout: 30000,
  });
  try {
    const page = await app.firstWindow();
    await page.waitForURL("cadforai://shell/projects");
    page.setDefaultTimeout(30000);
    await app.evaluate(({ BrowserWindow, dialog }, folder) => {
      BrowserWindow.getAllWindows()[0].setSize(650, 530);
      dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [folder] });
      dialog.reviews = [];
      dialog.showMessageBox = async (options) => {
        dialog.reviews.push(options);
        return { response: dialog.reviews.length === 2 ? 1 : 0 };
      };
    }, kit.folder);
    if (await page.locator("#engine").isHidden()) await page.getByRole("button", { name: "Engine setup" }).click();
    await page.getByText("Install or upgrade from an offline package").click();
    await page.getByText("Choose wheel folder…").click();
    await page.getByLabel(/SHA-256/).fill(kit.digest);
    for (const accept of [false, true]) {
      await page.getByRole("button", { name: "Check requirements" }).click();
      const repair = page.getByRole("button", { name: "Review repair…" });
      await repair.waitFor({ timeout: 120000 });
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
      await repair.click();
      await page.waitForFunction(
        (success) =>
          document.getElementById("warning").textContent ||
          document.getElementById("notice").textContent.includes(success ? "repaired and tested" : "Repair cancelled"),
        accept,
        { timeout: 2600000 },
      );
      assert.equal(await page.locator("#warning").textContent(), "");
      const reviews = await app.evaluate(({ dialog }) => dialog.reviews);
      assert.equal(reviews.length, accept ? 2 : 1);
      const last = reviews.at(-1);
      assert.equal(last.defaultId, 0);
      assert.equal(last.cancelId, 0);
      assert.equal(last.message, "Repair engine " + kit.version + "?");
      assert.ok(last.detail.includes(kit.digest));
      assert.ok(last.detail.includes("Keep rollback version " + JSON.parse(original).previous));
      assert.equal(existsSync(selected), accept);
      assert.ok(!existsSync(marker));
      if (!accept) assert.deepEqual(readFileSync(pointer), original);
      else {
        const notice = await page.locator("#notice").textContent();
        const backup = notice.match(/\.repair-backup-[a-zA-Z0-9_-]+/)[0];
        assert.ok(existsSync(join(engine, backup, "original", "venv", command + ".damaged")));
        assert.equal(JSON.parse(readFileSync(pointer)).previous, JSON.parse(original).previous);
      }
    }
  } finally {
    await app.close();
  }
}

test("managed installation, update, recheck, rejected replacement and rollback", { timeout: 4800000 }, async (t) => {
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
  if (process.env.CADFORAI_TEST_REPAIR === "1") {
    await repairFromProjects(home, profile, env, second);
    assert.deepEqual(readFileSync(join(profile, "engine.json")), expected);
    assert.equal(run(0, "--check-engine").engine, second.version);
    t.diagnostic("Electron cancelled repair, then restored the missing command and kept the backup, pairing and rollback.");
  }
  assert.deepEqual(run(0, "--rollback-engine"), { ok: true, engine: first.version, action: "rollback" });
  assert.deepEqual(readFileSync(command), currentLauncher);
  assert.equal(run(0, "--check-engine").engine, first.version);
});
