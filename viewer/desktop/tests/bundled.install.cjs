// Opt in with an independently reviewed Windows wheel folder and manifest hash.
// Exercise the same native setup, installation and engine code without touching an installed app.
const test = require("node:test");
const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const {
  existsSync,
  mkdtempSync,
  mkdirSync,
  readFileSync,
  realpathSync,
  rmSync,
  readdirSync,
} = require("node:fs");
const { tmpdir } = require("node:os");
const { join, resolve, isAbsolute, sep } = require("node:path");
const { _electron } = require("playwright");
const { environment } = require("../out/main/engine");
const { readKit, paths } = require("../out/main/offline");
const { layout } = require("../scripts/package.cjs");

test(
  "install from a reviewed runtime kit, open the sample and recheck with no Python on PATH",
  {
    timeout: 2400000,
    skip: process.platform !== "win32" || !process.env.CADFORAI_TEST_BUNDLE,
  },
  async (t) => {
    const folder = process.env.CADFORAI_TEST_BUNDLE;
    const digest = process.env.CADFORAI_TEST_BUNDLE_SHA256;
    assert.ok(isAbsolute(folder) && /^[a-f0-9]{64}$/.test(digest || ""));
    const kit = readKit(folder, digest);
    assert.ok(kit.runtime);
    const home = realpathSync.native(mkdtempSync(join(tmpdir(), "cad-Шарнір-")));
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
      XDG_CONFIG_HOME: join(home, "config"),
      XDG_DATA_HOME: join(home, "data"),
      XDG_STATE_HOME: join(home, "state"),
      TEMP: home,
      TMP: home,
      TMPDIR: home,
    };
    for (const key of Object.keys(env))
      if (/^(?:path|uv_|pip_|virtual_env|conda)/i.test(key)) delete env[key];
    env.PATH = join(process.env.SystemRoot, "System32");
    const app = await _electron.launch({
      executablePath: require("electron"),
      args: ["--user-data-dir=" + profile, resolve(__dirname, "..")],
      chromiumSandbox: true,
      env,
      cwd: home,
      timeout: 60000,
    });
    try {
      const page = await app.firstWindow();
      await page.waitForURL("cadforai://shell/projects");
      page.setDefaultTimeout(45000);
      await app.evaluate(({ dialog }, selected) => {
        dialog.showOpenDialog = async (options) => {
          if (!options.properties.includes("openDirectory")) throw Error("Unexpected interpreter prompt");
          return { canceled: false, filePaths: [selected] };
        };
        dialog.reviews = [];
        dialog.showMessageBox = async (options) => {
          dialog.reviews.push(options);
          return {
            response: dialog.reviews.length === 2 && options.buttons[1] === "Install and test" ? 1 : 0,
          };
        };
      }, folder);
      if (await page.locator("#engine").isHidden())
        await page.getByRole("button", { name: "Engine setup" }).click();
      await page.getByRole("button", { name: "Set up from offline kit" }).click();
      await page.getByText("Choose wheel folder…").click();
      await page.getByLabel(/SHA-256/).fill(digest);
      await page.getByRole("button", { name: "Check requirements" }).click();
      await page.getByText(/Includes Python/).waitFor({ timeout: 180000 });
      assert.ok(await page.locator("#interpreter").isHidden());
      const install = page.getByRole("button", { name: "Review installation…" });
      await install.click();
      await page.waitForFunction(() => !document.getElementById("checksum").disabled);
      assert.ok(!existsSync(paths(profile).root));
      const start = performance.now();
      await install.click();
      await page.waitForFunction(
        () =>
          document.getElementById("warning").textContent ||
          document.getElementById("notice").textContent.includes("is ready"),
        undefined,
        { timeout: 2050000 },
      );
      assert.equal(await page.locator("#warning").textContent(), "");
      t.diagnostic(
        "Review through installed engine ready in " + Math.round(performance.now() - start) + " ms",
      );
      await page.locator("#setup-progress").waitFor({ state: "hidden" });
      assert.ok(await page.locator("#start-package").isHidden());
      const reviews = await app.evaluate(({ dialog }) => dialog.reviews);
      assert.equal(reviews.length, 2);
      assert.ok(
        reviews.every(
          (r) =>
            r.detail.includes("included Python " + kit.runtime.version) &&
            r.detail.includes(digest) &&
            r.defaultId === 0,
        ),
      );
      const base = paths(profile).root;
      const bases = readdirSync(base).filter((name) => /^python-[a-f0-9-]+$/.test(name));
      assert.equal(bases.length, 1);
      // -I ignores PYTHONUTF8 in the isolated process. Select UTF-8 explicitly for the non-English path.
      const child = spawnSync(
        paths(profile).python,
        ["-I", "-X", "utf8", "-c", "import sys;print(sys.base_prefix)"],
        {
          env,
          cwd: home,
          windowsHide: true,
          encoding: "utf8",
          timeout: 30000,
        },
      );
      assert.equal(child.status, 0);
      assert.equal(realpathSync.native(child.stdout.trim()), join(base, bases[0]));
      // Exercise the managed launcher the installed AI would actually use.
      // Keep clipboard operations in this test process.
      await app.evaluate(({ clipboard }) => {
        clipboard.writeText = (text) => {
          globalThis.testRequest = text;
        };
      });
      await page.getByText("Connect an AI", { exact: true }).click();
      await page.getByRole("button", { name: "Test local MCP" }).click({ timeout: 110000 });
      await page.waitForFunction(() => !document.getElementById("test-local").disabled, undefined, {
        timeout: 160000,
      });
      assert.equal(await page.locator("#mcp-failure").textContent(), "");
      assert.match(await page.locator("#mcp-proof").innerText(), /7 tools available.+1,000 mm³/);
      await page.getByRole("button", { name: "Copy test request" }).click();
      await page.getByText(/Test request copied/).waitFor();
      assert.match(await app.evaluate(() => globalThis.testRequest), /measure.summary on fixture:cube/);
      t.diagnostic("The managed MCP launcher verified a cube without system Python or a client installation");
      const open = app.waitForEvent("window", { timeout: 90000 });
      await page.getByRole("button", { name: "Try sample gearbox" }).click();
      const model = await open;
      await model.getByRole("slider", { name: "hinge", exact: true }).waitFor({ timeout: 180000 });
      assert.ok(realpathSync.native(paths(profile).command).startsWith(home + sep));
      if (process.env.CADFORAI_SCREENSHOTS)
        await model.screenshot({ path: join(process.env.CADFORAI_SCREENSHOTS, "bundled-sample.png") });
      t.diagnostic("A fresh profile opened the hinged assembly with private Python " + kit.runtime.version);
    } finally {
      await app.close();
    }
    // The packaged executable must also accept the same installed runtime without a system interpreter.
    const run = spawnSync(
      layout().binary,
      ["--user-data-dir=" + profile, "--setup-from", folder, "--sha256", digest, "--json"],
      { cwd: home, env, windowsHide: true, encoding: "utf8", timeout: 300000 },
    );
    assert.equal(run.status, 0, run.stdout);
    assert.deepEqual(JSON.parse(run.stdout), { ok: true, engine: kit.version, action: "check" });
    assert.ok(readFileSync(join(profile, "engine.json"), "utf8").includes("cadforai.exe"));
  },
);
