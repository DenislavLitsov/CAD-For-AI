// Real renderer tests. The only paths this process hands to the application are under its temporary home.
const test = require("node:test");
const assert = require("node:assert/strict");
const { mkdtempSync, mkdirSync, rmSync, existsSync, writeFileSync, realpathSync } = require("node:fs");
const { tmpdir } = require("node:os");
const { join, resolve, relative } = require("node:path");
const { _electron } = require("playwright");
const { command, environment } = require("../out/main/engine");
const { fixture } = require("./kit.cjs");

async function launch(t, broken = false) {
  const home = realpathSync(mkdtempSync(join(tmpdir(), "cad-projects-")));
  const storage = join(home, "browser");
  mkdirSync(storage);
  if (broken) writeFileSync(join(storage, "engine.json"), "{");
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
    ...(!broken && { CADFORAI_COMMAND: command() }),
  };
  delete env.FLATPAK_ID;
  let app;
  t.after(async () => {
    try {
      await app?.close();
    } finally {
      rmSync(home, { recursive: true, force: true, maxRetries: 8, retryDelay: 200 });
    }
  });
  app = await _electron.launch({
    executablePath: require("electron"),
    args: ["--user-data-dir=" + storage, resolve(__dirname, "..")],
    cwd: home,
    env,
    chromiumSandbox: true,
    timeout: 30000,
  });
  const page = await app.firstWindow();
  page.setDefaultTimeout(20000);
  await page.waitForURL("cadforai://shell/projects");
  assert.equal(await page.evaluate(() => typeof window.require), "undefined");
  assert.equal(await page.evaluate(() => typeof window.cadforaiDesktop), "object");
  assert.equal(await page.evaluate(() => window.open("/") === null), true);
  assert.equal(await page.evaluate(async () => (await window.cadforaiDesktop.run("arbitrary")).ok), false);
  return { app, home, page };
}

async function open(app, button) {
  const child = app.waitForEvent("window");
  await button.click();
  const project = await child;
  project.setDefaultTimeout(30000);
  await project.waitForURL(/^http:\/\/127\.0\.0\.1:\d+\/$/, { timeout: 120000 });
  assert.equal(await project.evaluate(() => typeof window.cadforaiDesktop), "undefined");
  assert.equal(await project.evaluate(() => typeof window.require), "undefined");
  await project.getByText("Watching", { exact: true }).waitFor();
  return project;
}

test(
  "desktop creates, recovers, reopens and samples projects in an isolated profile",
  { timeout: 225000 },
  async (t) => {
    const { app, home, page } = await launch(t);
    const title = "Test bracket & support";
    const create = page.getByRole("button", { name: "Create project" });
    await page.getByRole("button", { name: "New project" }).click();
    const input = page.getByLabel("Project name");
    await input.fill("../secret");
    await create.click();
    await page.getByText(/E_PROJECT_OPEN/).waitFor();
    assert.equal(app.windows().length, 1);
    const parent = await page.locator("#parent").innerText();
    assert.ok(relative(home, parent) && !relative(home, parent).startsWith(".."));
    await input.fill(title);
    const project = await open(app, create);
    assert.ok(existsSync(join(parent, title)));
    const recent = page.locator("#recent button").filter({ hasText: title });
    await recent.waitFor();
    const url = project.url();
    // Crash only the renderer created here. Recovery must reconnect to the same folder with a fresh session.
    await app.evaluate(({ BrowserWindow }, address) => {
      BrowserWindow.getAllWindows()
        .find((w) => w.webContents.getURL() === address)
        .webContents.forcefullyCrashRenderer();
    }, url);
    const original = await app.browserWindow(project);
    await new Promise((resolve, reject) => {
      const end = Date.now() + 30000;
      const poll = async () => {
        try {
          const address = await original.evaluate((w) => w.webContents.getURL());
          if (address !== url && /^http:\/\/127\.0\.0\.1:\d+\/$/.test(address)) resolve();
          else if (Date.now() > end) reject(Error("The renderer did not recover."));
          else setTimeout(poll, 150);
        } catch (error) {
          reject(error);
        }
      };
      void poll();
    });
    await assert.rejects(fetch(url, { signal: AbortSignal.timeout(3000) }), TypeError);
    await original.evaluate((w) => w.close());
    await page.bringToFront();
    const reopened = await open(app, recent);
    assert.notEqual(reopened.url(), url);
    const sample = await open(app, page.getByRole("button", { name: "Try sample gearbox" }));
    await sample.getByLabel("3D model").waitFor();
    await page.locator("#recent button").filter({ hasText: "Gearbox" }).waitFor();
    assert.equal(app.windows().length, 3);
    assert.ok(existsSync(join(parent, "Gearbox")));
  },
);

test("recovery presents safe offline choices and requires a trusted digest", { timeout: 60000 }, async (t) => {
  const { app, home, page } = await launch(t, true);
  await page.getByText(/saved pairing is unreadable/i).waitFor();
  assert.ok(await page.getByRole("button", { name: "Open folder…" }).isDisabled());
  await app.evaluate(({ BrowserWindow, dialog }, path) => {
    BrowserWindow.getAllWindows()[0].setSize(650, 530);
    dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [path] });
  }, home);
  await page.getByText("Install or upgrade from an offline package").click();
  await page.getByText("Choose wheel folder…").click();
  await page.getByText("Choose Python…").click();
  const review = page.getByRole("button", { name: "Review installation…" });
  await page.getByLabel(/SHA-256/).fill("a".repeat(63));
  assert.ok(await review.isDisabled());
  await page.getByLabel(/SHA-256/).fill("a".repeat(64));
  await review.click();
  await page.getByText(/E_SETUP_MANIFEST/).waitFor();
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
  assert.ok(!existsSync(join(home, "browser", "desktop")));
  assert.ok(await page.getByRole("button", { name: "Choose engine…" }).isEnabled());
});

test("inspect the offline kit before choosing Python and invalidate stale results", { timeout: 60000 }, async (t) => {
  const { app, page, home } = await launch(t, true);
  const { folder, write, engine } = fixture(t);
  const digest = write();
  await app.evaluate(({ BrowserWindow, dialog }, path) => {
    BrowserWindow.getAllWindows()[0].setSize(650, 530);
    dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [path] });
  }, folder);
  await page.getByText("Install or upgrade from an offline package").click();
  await page.getByText("Choose wheel folder…").click();
  const field = page.getByLabel(/SHA-256/);
  const inspect = page.getByRole("button", { name: "Check requirements" });
  const result = page.locator("#requirements");
  await field.fill(digest + "a");
  assert.ok(await inspect.isDisabled());
  await field.fill(" " + digest.toUpperCase() + " ");
  await inspect.click();
  await result.waitFor();
  assert.match(await result.innerText(), /Verified 2 wheels for engine 0\.2\.0/);
  assert.match(await result.innerText(), /Python 3\.14/);
  assert.ok(await page.getByRole("button", { name: "Review installation…" }).isDisabled());
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
  if (process.env.CADFORAI_SCREENSHOTS)
    await page.screenshot({ path: join(process.env.CADFORAI_SCREENSHOTS, "setup-check.png"), fullPage: true });
  await field.fill(digest.slice(1));
  assert.ok(await result.isHidden());
  await field.fill(digest);
  writeFileSync(join(folder, engine), "x".repeat(engine.length));
  await inspect.click();
  await page.getByText(/E_SETUP_MANIFEST/).waitFor();
  assert.ok(await result.isHidden());
  assert.ok(!existsSync(join(home, "browser", "desktop")));
});
