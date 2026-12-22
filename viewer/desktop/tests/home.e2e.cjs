// Real renderer tests. The only paths this process hands to the application are under its temporary home.
const test = require("node:test");
const assert = require("node:assert/strict");
const {
  mkdtempSync,
  mkdirSync,
  rmSync,
  existsSync,
  readFileSync,
  writeFileSync,
  realpathSync,
} = require("node:fs");
const { tmpdir } = require("node:os");
const { join, resolve, relative } = require("node:path");
const { _electron } = require("playwright");
const { AxeBuilder } = require("@axe-core/playwright");
const { command, environment } = require("../out/main/engine");
const { fixture, fakeRuntime } = require("./kit.cjs");
const { graphicsArgs } = require("./graphics.cjs");
const { checkCompact } = require("./compact.cjs");

async function launch(t, broken = false, testEngine) {
  const home = realpathSync(mkdtempSync(join(tmpdir(), "cad-projects-")));
  const storage = join(home, "browser");
  mkdirSync(storage);
  if (broken) writeFileSync(join(storage, "engine.json"), "{");
  const env = {
    ...environment(),
    HOME: home,
    USERPROFILE: home,
    CODEX_HOME: join(home, ".codex"),
    COPILOT_HOME: join(home, ".copilot"),
    CLAUDE_CONFIG_DIR: join(home, ".claude"),
    APPDATA: join(home, "roaming"),
    LOCALAPPDATA: join(home, "local"),
    XDG_CACHE_HOME: join(home, "cache"),
    XDG_CONFIG_HOME: join(home, "config"),
    XDG_DATA_HOME: join(home, "data"),
    XDG_STATE_HOME: join(home, "state"),
    ...(!broken && { CADFORAI_COMMAND: testEngine ? command({ CADFORAI_COMMAND: testEngine }) : command() }),
  };
  delete env.FLATPAK_ID;
  // The browser suite can supply fixed slicers. The desktop tests need the
  // same editable selection a fresh user profile would show.
  for (const id of ["ORCA", "PRUSA"]) {
    delete env["CADFORAI_VIEWER_" + id + "_EXE"];
    delete env["CADFORAI_VIEWER_" + id + "_SHA256"];
  }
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
    args: [...graphicsArgs(), "--user-data-dir=" + storage, resolve(__dirname, "..")],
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

test(
  "local MCP proof and test request leave the selected client's settings unchanged",
  { timeout: 155000 },
  async (t) => {
    const { app, page, home } = await launch(t);
    const filename = join(home, ".codex", "config.toml");
    mkdirSync(join(home, ".codex"), { recursive: true });
    const original = '# user choice\n[custom]\nname = "keep-local"\n';
    writeFileSync(filename, original);
    await app.evaluate(({ BrowserWindow, clipboard, shell }) => {
      BrowserWindow.getAllWindows()[0].setSize(650, 530);
      globalThis.copied = [];
      globalThis.opened = [];
      clipboard.writeText = (value) => globalThis.copied.push(value);
      shell.openExternal = async (value) => globalThis.opened.push(value);
      shell.openPath = async (value) => globalThis.opened.push(value);
    });
    const button = (name) => page.getByRole("button", { name, exact: true });
    await page.getByText("Connect an AI", { exact: true }).click();
    await page.getByText(/Ready for setup/).waitFor();
    const local = button("Test local MCP");
    const prompt = button("Copy test request");
    const proof = page.locator("#mcp-proof");
    const response = await page.evaluate(() => window.cadforaiDesktop.run("ai-self-test", "project data"));
    assert.equal(response.ok, false);
    await local.click();
    await proof.filter({ hasText: "Starting local MCP" }).waitFor();
    assert.ok((await prompt.isDisabled()) && (await local.isDisabled()));
    await page.waitForFunction(() => !document.getElementById("test-local").disabled, undefined, {
      timeout: 130000,
    });
    assert.equal(await page.locator("#mcp-failure").textContent(), "");
    assert.match(await proof.innerText(), /7 tools available.+10 × 10 × 10 mm.+1,000 mm³/);
    assert.match(await page.locator("#client-status").innerText(), /Ready for setup/);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
    assert.deepEqual(await app.evaluate(() => globalThis.copied), []);
    await prompt.click();
    await page.getByText(/Test request copied/).waitFor();
    const [message] = await app.evaluate(() => globalThis.copied);
    assert.match(message, /measure.summary on fixture:cube/);
    assert.match(message, /result ID.*cad_show/);
    assert.ok(!message.includes("1,000") && !message.includes(home) && !message.includes("keep-local"));
    await button("Check connection").click();
    await page.waitForFunction(() => !document.getElementById("test-local").disabled);
    assert.match(await page.locator("#client-status").innerText(), /Ready for setup/);
    assert.deepEqual(await app.evaluate(() => globalThis.opened), []);
    assert.equal(readFileSync(filename, "utf8"), original);
    if (process.env.CADFORAI_SCREENSHOTS)
      await page.screenshot({
        path: join(process.env.CADFORAI_SCREENSHOTS, "local-mcp-proof.png"),
        fullPage: true,
      });
    const review = await new AxeBuilder({ page }).setLegacyMode(true).analyze();
    for (const v of review.violations)
      t.diagnostic([v.id, v.impact, ...v.nodes.flatMap((n) => n.target)].join(" "));
    assert.deepEqual(
      review.violations.filter((v) => ["serious", "critical"].includes(v.impact)).map((v) => v.id),
      [],
    );
  },
);

// These optional engines live in disposable environments. They never replace the paired engine.
for (const [condition, executable, expected] of [
  ["absent", process.env.CADFORAI_TEST_NO_MCP, "E_CLIENT_MCP_MISSING"],
  ["incompatible", process.env.CADFORAI_TEST_BROKEN_MCP, "E_CLIENT_MCP_LOAD"],
]) {
  if (!executable) continue;
  test(
    "local MCP diagnostics for " + condition + " dependencies survive copying and rechecking",
    { timeout: 125000 },
    async (t) => {
      const { app, page, home } = await launch(t, false, executable);
      // Exercise JSON even on a minimal engine installed without the optional TOML parser.
      const filename = join(home, ".copilot", "mcp-config.json");
      mkdirSync(join(home, ".copilot"), { recursive: true });
      const original = '{"mcpServers":{}}\n';
      writeFileSync(filename, original);
      await app.evaluate(({ BrowserWindow, clipboard }) => {
        BrowserWindow.getAllWindows()[0].setSize(650, 540);
        clipboard.writeText = () => {};
      });
      const button = (name) => page.getByRole("button", { name, exact: true });
      const status = page.locator("#client-status");
      const error = page.locator("#mcp-failure");
      await page.getByText("Connect an AI", { exact: true }).click();
      await page.locator("#client-controls").waitFor();
      await page.getByLabel("AI client", { exact: true }).selectOption("vscode");
      await page.locator("#client-path").filter({ hasText: "mcp-config.json" }).waitFor();
      await status.filter({ hasText: /Ready for setup|needs the MCP package/ }).waitFor();
      await button("Test local MCP").click();
      await error.filter({ hasText: expected }).waitFor({ timeout: 95000 });
      const message = await error.innerText();
      assert.match(message, /offline kit/);
      assert.ok(!message.includes(home) && !message.includes(executable));
      assert.doesNotMatch(await status.innerText(), /Ready for setup/);
      assert.equal(await page.locator("#mcp-proof").innerText(), "");
      await button("Copy test request").click();
      await page.getByText(/Test request copied/).waitFor();
      await button("Check connection").click();
      await page.waitForFunction(() => !document.getElementById("test-local").disabled);
      assert.equal(await error.innerText(), message);
      assert.doesNotMatch(await status.innerText(), /Ready for setup/);
      assert.equal(readFileSync(filename, "utf8"), original);
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
      if (process.env.CADFORAI_SCREENSHOTS)
        await page.screenshot({
          path: join(process.env.CADFORAI_SCREENSHOTS, "local-mcp-" + condition + ".png"),
          fullPage: true,
        });
    },
  );
}

test(
  "native AI setup preserves unrelated settings, reviews permissions and hands off only approved links",
  { timeout: 145000 },
  async (t) => {
    const { app, page, home } = await launch(t);
    const config = join(home, ".codex", "config.toml");
    mkdirSync(join(home, ".codex"), { recursive: true });
    const original = '# Keep my comments\n[other]\nkey = "fixture-other-private-entry"\n';
    writeFileSync(config, original);
    await app.evaluate(({ BrowserWindow, dialog, shell, clipboard }) => {
      BrowserWindow.getAllWindows()[0].setSize(650, 530);
      globalThis.reviews = [];
      globalThis.opened = [];
      globalThis.approve = false;
      dialog.showMessageBox = async (options) => {
        globalThis.reviews.push(options);
        return { response: globalThis.approve ? 1 : 0 };
      };
      clipboard.writeText = (text) => {
        globalThis.testClipboard = text;
      };
      shell.openExternal = async (link) => {
        globalThis.opened.push(link);
      };
      shell.openPath = async (file) => {
        globalThis.opened.push(file);
        return "";
      };
    });
    const choose = page.getByLabel("AI client", { exact: true });
    const button = (name) => page.getByRole("button", { name, exact: true });
    const view = page.locator("#client-status");
    const settled = async () => page.waitForFunction(() => !document.getElementById("client").disabled);
    await page.getByText("Connect an AI", { exact: true }).click();
    await page.getByText(/Ready for setup/).waitFor();
    await settled();
    assert.ok((await page.locator("#client-path").textContent()).startsWith(home));
    await button("Review connection…").click();
    await settled();
    assert.match(await page.locator("#client-result").textContent(), /Cancelled/);
    assert.equal(readFileSync(config, "utf8"), original);
    await app.evaluate(() => {
      globalThis.approve = true;
    });
    await button("Review connection…").click();
    await settled();
    assert.match(await view.textContent(), /CAD connection saved/);
    assert.match(readFileSync(config, "utf8"), /CADFORAI_ALLOW_SCRIPTS = (["'])0\1/);
    assert.ok(readFileSync(config, "utf8").startsWith(original));
    await page.getByText("Script permissions", { exact: true }).click();
    await button("Review allowing scripts…").click();
    await settled();
    assert.match(readFileSync(config, "utf8"), /CADFORAI_ALLOW_SCRIPTS = (["'])1\1/);
    assert.match(readFileSync(config, "utf8"), /CADFORAI_ALLOW_PLUGINS = (["'])0\1/);
    await button("Review turning scripts off…").click();
    await settled();
    assert.match(readFileSync(config, "utf8"), /CADFORAI_ALLOW_SCRIPTS = (["'])0\1/);
    await button("Copy settings").click();
    await settled();
    assert.match(await app.evaluate(() => globalThis.testClipboard), /\[mcp_servers\.cad-for-ai\]/);
    if (process.env.CADFORAI_SCREENSHOTS)
      await page.screenshot({
        path: join(process.env.CADFORAI_SCREENSHOTS, "desktop-ai-settings.png"),
        fullPage: true,
      });
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
    await page.getByText("Before uninstalling", { exact: true }).click();
    await button("Find saved connections").click();
    await page.locator("#managed-list").getByRole("button", { name: "Codex" }).click();
    await settled();
    await button("Review removal…").click();
    await settled();
    assert.ok(!readFileSync(config, "utf8").includes("cad-for-ai"));
    assert.ok(readFileSync(config, "utf8").includes("fixture-other-private-entry"));
    for (const client of ["cursor", "vscode", "claude-desktop"]) {
      await choose.selectOption(client);
      await settled();
      await button(client === "claude-desktop" ? "Review desktop extension…" : "Open in editor…").click();
      await settled();
      assert.equal(await page.locator("#client-error").textContent(), "");
    }
    const { opened, reviews } = await app.evaluate(() => ({
      opened: globalThis.opened,
      reviews: globalThis.reviews,
    }));
    assert.equal(opened.length, 3);
    assert.match(opened[0], /^cursor:\/\//);
    assert.match(opened[1], /^vscode:mcp\/install\?/);
    assert.ok(opened[2].startsWith(home) && opened[2].endsWith(".mcpb") && existsSync(opened[2]));
    assert.ok(
      reviews.every(
        (r) => r.cancelId === 0 && r.defaultId === 0 && !r.detail.includes("fixture-other-private-entry"),
      ),
    );
    assert.ok(reviews.some((r) => r.message.includes("Allow Python scripts")));
    await choose.selectOption("generic");
    await settled();
    assert.ok(await button("Review connection…").isHidden());
    assert.equal(
      await page.evaluate(async () => (await window.cadforaiDesktop.run("ai-add", "../../unknown")).ok),
      false,
    );
  },
);

test(
  "native folder trust is scoped to the current desktop project and reviewed twice",
  { timeout: 95000 },
  async (t) => {
    const { app, page, home } = await launch(t);
    await page.getByRole("button", { name: "New project" }).click();
    await page.getByLabel("Project name").fill("Test hinge");
    const project = await open(app, page.getByRole("button", { name: "Create project" }));
    assert.equal(await project.evaluate(() => typeof window.cadforaiDesktop), "undefined");
    const path = join(home, "CAD_For_AI", "Test hinge");
    const review = async (accept) =>
      app.evaluate(
        async ({ BrowserWindow, Menu, dialog }, { accept, address }) => {
          const window = BrowserWindow.getAllWindows().find((w) => w.webContents.getURL() === address);
          const item = Menu.getApplicationMenu().getMenuItemById("folder-trust");
          const calls = [];
          return new Promise((resolve, reject) => {
            const timeout = setTimeout(() => reject(Error("No native trust prompt")), 20000);
            dialog.showMessageBox = async (first, second) => {
              const options = second || first;
              calls.push(options);
              if (!accept || !options.buttons || calls.length === 2) {
                clearTimeout(timeout);
                resolve(calls);
              }
              return { response: accept ? 1 : 0 };
            };
            item.click(item, window, {});
          });
        },
        { accept, address: project.url() },
      );
    const cancelled = await review(false);
    assert.equal(cancelled.length, 1);
    assert.ok(cancelled[0].detail.includes(path));
    assert.equal(cancelled[0].defaultId, 0);
    assert.equal(cancelled[0].cancelId, 0);
    assert.equal(cancelled[0].buttons[1], "Trust folder");
    const approved = await review(true);
    assert.equal(approved[0].buttons[1], "Trust folder");
    assert.equal(approved[1].message, "Folder trusted");
    const removal = await review(true);
    assert.equal(removal[0].buttons[1], "Remove trust");
    assert.equal(removal[1].message, "Folder trust removed");
    assert.equal((await review(false))[0].buttons[1], "Trust folder");
  },
);

test(
  "browse for a portable PrusaSlicer, cancel each stage, slice a real model and forget the selection",
  { timeout: 260000, skip: !process.env.CADFORAI_TEST_PRUSA },
  async (t) => {
    const { app, page, home } = await launch(t);
    const picker = process.env.CADFORAI_TEST_PRUSA;
    const preference = join(home, "browser", "slicer-prusa.json");
    await app.evaluate(({ dialog, BrowserWindow }, source) => {
      BrowserWindow.getAllWindows()[0].setSize(650, 530);
      globalThis.calls = [];
      globalThis.accept = 0;
      dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [source] });
      dialog.showMessageBox = async (options) => {
        globalThis.calls.push(options);
        return { response: globalThis.accept > 0 && globalThis.accept-- ? 1 : 0 };
      };
    }, picker);
    await page.getByText("Local slicers", { exact: true }).click();
    const button = (name) => page.getByRole("button", { name, exact: true });
    const select = button("Choose PrusaSlicer…");
    const ready = async () => {
      await page.waitForFunction(() => !document.getElementById("manage").disabled, null, {
        timeout: 160000,
      });
      assert.equal(await page.locator("#slicer-error").textContent(), "");
    };
    await select.click();
    await ready();
    assert.ok(!existsSync(preference));
    await app.evaluate(() => {
      globalThis.accept = 1;
    });
    await select.click();
    await ready();
    assert.ok(!existsSync(preference));
    await app.evaluate(() => {
      globalThis.accept = 2;
    });
    await select.click();
    await ready();
    const saved = JSON.parse(readFileSync(preference, "utf8"));
    assert.equal(saved.file, picker);
    assert.match(saved.version, /^\d+\.\d+/);
    const calls = await app.evaluate(() => globalThis.calls);
    assert.equal(calls.length, 5);
    assert.ok(calls.every((request) => request.cancelId === 0 && request.defaultId === 0));
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
    if (process.env.CADFORAI_SCREENSHOTS)
      await page.screenshot({
        path: join(process.env.CADFORAI_SCREENSHOTS, "portable-slicer.png"),
        fullPage: true,
      });
    const project = await open(app, button("Try sample gearbox"));
    await project.getByRole("slider", { name: "hinge", exact: true }).waitFor({ timeout: 95000 });
    await project
      .getByRole("button", { name: /^plate\b/i })
      .first()
      .click();
    await project.getByText("mesh", { exact: true }).first().waitFor();
    await project.getByRole("button", { name: "Slice", exact: true }).click();
    await project.getByLabel("Slicer", { exact: true }).selectOption("prusa");
    await project.getByRole("button", { name: "Slice with PrusaSlicer", exact: true }).click();
    await project.getByRole("button", { name: "Inspect layers", exact: true }).click({ timeout: 100000 });
    await project.getByText("Layer review", { exact: true }).waitFor();
    assert.ok(await project.getByText("PrusaSlicer " + saved.version, { exact: false }).count());
    await project.close();
    await button("Forget PrusaSlicer…").click();
    await ready();
    assert.ok(existsSync(preference));
    await app.evaluate(() => {
      globalThis.accept = 1;
    });
    await button("Forget PrusaSlicer…").click();
    await ready();
    assert.ok(!existsSync(preference));
    assert.ok(existsSync(picker));
  },
);

async function open(app, button) {
  const child = app.waitForEvent("window");
  await button.click();
  const project = await child;
  project.setDefaultTimeout(30000);
  await project.waitForURL(/^http:\/\/127\.0\.0\.1:\d+\/$/, { timeout: 120000 });
  assert.equal(await project.evaluate(() => typeof window.cadforaiDesktop), "undefined");
  assert.equal(await project.evaluate(() => typeof window.require), "undefined");
  // The compact header hides connection text, while the actual status still changes.
  await project.getByText("Watching", { exact: true }).waitFor({
    state: await project.evaluate(() => innerWidth <= 830) ? "attached" : "visible",
  });
  return project;
}

test("compact desktop keeps setup, project actions and last options reachable", { timeout: 155000 }, async (t) => {
  await checkCompact(t, await launch(t), open);
});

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
    // The sample has just opened. The menu event still belongs to the first
    // project even if the compositor has not sent a fresh focus notification.
    const source = reopened.url();
    const untouched = sample.url();
    await app.evaluate(({ BrowserWindow, Menu }, source) => {
      const owner = BrowserWindow.getAllWindows().find((win) => win.webContents.getURL() === source);
      if (!owner) throw Error("Missing first project");
      const item = Menu.getApplicationMenu().getMenuItemById("retry");
      item.click(item, owner, {});
    }, source);
    await reopened.waitForURL((next) => next.protocol === "http:" && next.href !== source && !next.search);
    await assert.rejects(fetch(source, { signal: AbortSignal.timeout(3000) }), TypeError);
    assert.equal(sample.url(), untouched);
    await sample.getByRole("slider", { name: "hinge", exact: true }).waitFor();
  },
);

test(
  "guided setup explains the digest, follows keyboard focus and tracks pending review",
  { timeout: 85000, skip: process.platform !== "win32" },
  async (t) => {
    const { app, page, home } = await launch(t, true);
    const { folder, write } = fixture(t);
    const digest = write({ runtime: fakeRuntime(folder) });
    await app.evaluate(({ dialog, BrowserWindow }, source) => {
      BrowserWindow.getAllWindows()[0].setSize(650, 530);
      dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [source] });
      dialog.showMessageBox = () =>
        new Promise((resolve) => {
          globalThis.cancelReview = () => resolve({ response: 0 });
        });
    }, folder);
    const button = (name) => page.getByRole("button", { name, exact: true });
    const inspect = button("Check requirements");
    const current = page.locator("#setup-steps [aria-current=step]");
    const entry = button("Set up from offline kit");
    const field = page.getByLabel(/SHA-256/);
    const audit = async (name) => {
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
      if (process.env.CADFORAI_SCREENSHOTS)
        await page.screenshot({
          path: join(process.env.CADFORAI_SCREENSHOTS, "setup-" + name + ".png"),
          fullPage: true,
        });
      // A native Electron window has no browser context for a second empty page.
      const review = await new AxeBuilder({ page }).setLegacyMode(true).analyze();
      for (const v of review.violations)
        t.diagnostic([name, v.id, v.impact, ...v.nodes.flatMap((n) => n.target)].join(" "));
      assert.deepEqual(
        review.violations.filter((v) => ["serious", "critical"].includes(v.impact)).map((v) => v.id),
        [],
      );
    };
    await entry.waitFor();
    await audit("start");
    await entry.press("Enter");
    await page.waitForFunction(() => document.activeElement?.id === "choose-kit");
    assert.equal(await current.innerText(), "Choose folder");
    await page.keyboard.press("Enter");
    await page.waitForFunction(() => document.activeElement?.id === "checksum");
    assert.equal(await current.innerText(), "Check package");
    const hint = page.locator("#checksum-hint");
    for (const [sample, explanation] of [
      [digest.slice(1), /63 of 64/],
      [digest + "a", /too long/],
      ["x" + digest.slice(1), /letters A/],
    ]) {
      await field.fill(sample);
      assert.match(await hint.innerText(), explanation);
      assert.equal(await field.getAttribute("aria-invalid"), "true");
      assert.ok(await inspect.isDisabled());
    }
    await audit("invalid");
    await field.fill(" " + digest.toUpperCase() + " ");
    assert.equal(await field.getAttribute("aria-invalid"), "false");
    assert.ok(await inspect.isEnabled());
    await page.keyboard.press("Tab");
    assert.ok(await inspect.evaluate((el) => document.activeElement === el));
    await page.keyboard.press("Enter");
    const install = button("Review installation…");
    await page.getByText(/Includes Python/).waitFor();
    assert.ok(await install.isEnabled());
    assert.equal(await current.innerText(), "Review installation");
    assert.ok(
      await install.evaluate(
        (el) => document.activeElement === el && el.getBoundingClientRect().bottom <= innerHeight + 1,
      ),
    );
    await page.emulateMedia({ colorScheme: "dark" });
    await audit("checked-dark");
    await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].setSize(990, 735));
    try {
      await install.click();
      await page
        .locator("#elapsed")
        .filter({ hasText: /0:0[1-9] elapsed/ })
        .waitFor();
      assert.ok((await field.isDisabled()) && (await install.isDisabled()) && (await entry.isDisabled()));
      await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].close());
      await page.getByText(/Please wait for the current operation/).waitFor();
      await audit("waiting");
    } finally {
      await app.evaluate(() => globalThis.cancelReview?.());
    }
    await page.locator("#setup-progress").waitFor({ state: "hidden" });
    await page.waitForFunction(() => !document.getElementById("checksum").disabled);
    assert.equal(await page.locator("#elapsed").textContent(), "");
    assert.ok(
      await page.locator("#requirements").isVisible(),
      "cancelling review keeps the verified summary",
    );
    assert.ok(!existsSync(join(home, "browser", "desktop")));
    assert.ok(await install.isEnabled(), "a cancelled review can be repeated");
    await field.fill("");
    assert.equal(await current.innerText(), "Check package");
    assert.ok(await install.isDisabled());
  },
);

test(
  "a second failed inspection clears the prior private Python choice",
  {
    timeout: 60000,
    skip: process.platform !== "win32",
  },
  async (t) => {
    const { app, page, home } = await launch(t, true);
    const { folder, write } = fixture(t);
    const digest = write({ runtime: fakeRuntime(folder) });
    await app.evaluate(({ dialog }, dir) => {
      dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [dir] });
    }, folder);
    await page.getByText("Install or upgrade from an offline package").click();
    await page.getByText("Choose wheel folder…").click();
    await page.getByLabel(/SHA-256/).fill(digest);
    const inspect = page.getByRole("button", { name: "Check requirements" });
    await inspect.click();
    await page.locator("#requirements").waitFor();
    const review = page.getByRole("button", { name: "Review installation…" });
    assert.ok(await review.isEnabled());
    const interpreter = join(folder, "python-runtime", "python.exe");
    const original = readFileSync(interpreter);
    writeFileSync(interpreter, "changed");
    await inspect.click();
    await page.getByText(/E_SETUP_MANIFEST/).waitFor();
    await page.waitForFunction(() => !document.getElementById("checksum").disabled);
    assert.ok(await review.isDisabled(), "a failed recheck must discard the previous approval state");
    assert.ok(await page.locator("#requirements").isHidden());
    assert.ok(await page.locator("#interpreter").isVisible());
    assert.ok(!existsSync(join(home, "browser", "desktop")));
    writeFileSync(interpreter, original);
    await inspect.click();
    await page.locator("#requirements").waitFor();
    assert.ok(await review.isEnabled());
  },
);

test(
  "copied setup diagnostics identify the latest failed check without private inputs",
  { timeout: 60000 },
  async (t) => {
    const { app, page } = await launch(t, true);
    const { folder } = fixture(t);
    await app.evaluate(({ dialog, clipboard }, dir) => {
      dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [dir] });
      clipboard.writeText = (value) => {
        globalThis.latestReport = value;
      };
    }, folder);
    const checksum = "f".repeat(64);
    await page.getByText("Install or upgrade from an offline package").click();
    await page.getByText("Choose wheel folder…").click();
    await page.getByLabel(/SHA-256/).fill(checksum);
    await page.getByRole("button", { name: "Check requirements" }).click();
    await page.getByText(/E_SETUP_MANIFEST/).waitFor();
    await page.getByRole("button", { name: "Copy diagnostics" }).click();
    await page.getByText(/Diagnostics copied/).waitFor();
    const report = await app.evaluate(() => globalThis.latestReport);
    assert.match(report, /Last issue: E_SETUP_MANIFEST/);
    assert.ok(!report.includes(checksum) && !report.includes(folder));
  },
);

test(
  "recovery presents safe offline choices and requires a trusted digest",
  { timeout: 60000 },
  async (t) => {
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
  },
);

test(
  "review the app's included Python without choosing a system interpreter",
  {
    timeout: 60000,
    skip: process.platform !== "win32",
  },
  async (t) => {
    const { app, page, home } = await launch(t, true);
    const { folder, write } = fixture(t);
    const runtime = fakeRuntime(folder);
    const digest = write({ runtime });
    await app.evaluate(({ BrowserWindow, dialog }, path) => {
      BrowserWindow.getAllWindows()[0].setSize(650, 530);
      globalThis.reviews = [];
      dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [path] });
      dialog.showMessageBox = async (options) => {
        globalThis.reviews.push(options);
        return { response: 0 };
      };
    }, folder);
    await page.getByText("Install or upgrade from an offline package").click();
    await page.getByText("Choose wheel folder…").click();
    const field = page.getByLabel(/SHA-256/);
    await field.fill(digest);
    const install = page.getByRole("button", { name: "Review installation…" });
    assert.ok(await install.isDisabled());
    await page.getByRole("button", { name: "Check requirements" }).click();
    await page.getByText(/Includes Python 3\.14\.10/).waitFor();
    assert.ok(await page.locator("#interpreter").isHidden());
    assert.ok(await install.isEnabled());
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
    if (process.env.CADFORAI_SCREENSHOTS)
      await page.screenshot({
        path: join(process.env.CADFORAI_SCREENSHOTS, "private-python-review.png"),
        fullPage: true,
      });
    await install.click();
    await page.waitForFunction(() => !document.getElementById("checksum").disabled);
    const choices = await app.evaluate(() => globalThis.reviews);
    assert.equal(choices.length, 1);
    assert.match(choices[0].detail, /included Python 3\.14\.10/);
    assert.equal(choices[0].defaultId, 0);
    assert.ok(!existsSync(join(home, "browser", "desktop")));
    await field.fill("0".repeat(64));
    assert.ok(await install.isDisabled());
    assert.ok(await page.locator("#interpreter").isVisible());
    await field.fill(digest);
    writeFileSync(join(folder, "python-runtime", "python.exe"), "changed");
    await page.getByRole("button", { name: "Check requirements" }).click();
    await page.getByText(/E_SETUP_MANIFEST/).waitFor();
    assert.ok(await install.isDisabled());
    assert.ok(!existsSync(join(home, "browser", "desktop")));
  },
);

test(
  "inspect the offline kit before choosing Python and invalidate stale results",
  { timeout: 60000 },
  async (t) => {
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
      await page.screenshot({
        path: join(process.env.CADFORAI_SCREENSHOTS, "setup-check.png"),
        fullPage: true,
      });
    await field.fill(digest.slice(1));
    assert.ok(await result.isHidden());
    await field.fill(digest);
    writeFileSync(join(folder, engine), "x".repeat(engine.length));
    await inspect.click();
    await page.getByText(/E_SETUP_MANIFEST/).waitFor();
    assert.ok(await result.isHidden());
    assert.ok(!existsSync(join(home, "browser", "desktop")));
  },
);
