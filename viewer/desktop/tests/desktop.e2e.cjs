// Launch the real shell with isolated Chromium and CAD state. Requires a built viewer/web.
const test = require("node:test");
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const { createServer } = require("node:http");
const { mkdtempSync, mkdirSync, rmSync, existsSync, readFileSync, writeFileSync } = require("node:fs");
const { tmpdir } = require("node:os");
const { join, resolve } = require("node:path");
const { _electron } = require("playwright");
const { command, environment } = require("../out/main/engine");
const { graphicsArgs } = require("./graphics.cjs");

test(
  "desktop signs in, renders a solid, shares a pin and closes its loopback engine",
  { timeout: 150000 },
  async (t) => {
    const executablePath = require("electron");
    const home = mkdtempSync(join(tmpdir(), "cad-desktop-"));
    const project = join(home, "Test project & design");
    const storage = join(home, "browser");
    mkdirSync(project);
    const client = join(home, ".cursor", "mcp.json");
    const original = '{"mcpServers":{"other":{"command":"test"}}}\n';
    mkdirSync(join(home, ".cursor"));
    writeFileSync(client, original);
    const env = {
      ...environment(),
      HOME: home,
      USERPROFILE: home,
      CODEX_HOME: join(home, ".codex"),
      COPILOT_HOME: join(home, ".copilot"),
      APPDATA: join(home, "roaming"),
      LOCALAPPDATA: join(home, "local"),
      XDG_CACHE_HOME: join(home, "cache"),
      XDG_CONFIG_HOME: join(home, "config"),
      XDG_DATA_HOME: join(home, "data"),
      XDG_STATE_HOME: join(home, "state"),
      CADFORAI_COMMAND: command(),
    };
    const call = (...args) =>
      JSON.parse(
        execFileSync(env.CADFORAI_COMMAND, args, {
          cwd: project,
          encoding: "utf8",
          windowsHide: true,
          timeout: 60000,
          env: { ...env, CADFORAI_WORKSPACE: project },
        }),
      );
    let app;
    t.after(async () => {
      if (app) await app.close();
      rmSync(home, { recursive: true, force: true, maxRetries: 8, retryDelay: 200 });
    });

    assert.equal(call("mesh.primitive", "shape=box", "size_mm=[10,20,30]", "feature=box", "--save", "sample").ok, true);
    app = await _electron.launch({
      executablePath,
      args: [...graphicsArgs(), "--user-data-dir=" + storage, resolve(__dirname, ".."), project],
      env,
      cwd: home,
      chromiumSandbox: true,
      timeout: 30000,
    });
    const page = await app.firstWindow();
    page.setDefaultTimeout(20000);
    await page.waitForURL(/^http:\/\/127\.0\.0\.1:\d+\/$/, { timeout: 30000 });
    const address = page.url();
    const canvas = page.getByLabel("3D model");
    await canvas.waitFor().catch(async (error) => {
      t.diagnostic(await page.locator("body").innerText());
      throw error;
    });
    await page.getByText("Watching", { exact: true }).waitFor();
    const prefs = await app.evaluate(({ BrowserWindow }) => {
      const win = BrowserWindow.getAllWindows()[0];
      const { sandbox, nodeIntegration, contextIsolation } = win.webContents.getLastWebPreferences();
      return { sandbox, nodeIntegration, contextIsolation };
    });
    assert.deepEqual(prefs, { sandbox: true, nodeIntegration: false, contextIsolation: true });
    assert.equal(await page.evaluate(() => typeof window.require), "undefined");
    assert.equal(await page.evaluate(() => window.open("/") === null), true);
    // Redirect only this test's native Save dialog to a private file. The shell still decides whether to allow it.
    const png = join(home, "view.png");
    await app.evaluate(({ BrowserWindow }, file) => {
      BrowserWindow.getAllWindows()[0].webContents.session.once("will-download", (event, item) => {
        if (!event.defaultPrevented && item.getSaveDialogOptions().defaultPath === "cad-view.png")
          item.setSavePath(file);
        else event.preventDefault();
      });
    }, png);
    await page.getByRole("button", { name: "Save PNG" }).click();
    const until = Date.now() + 10000;
    while (!existsSync(png) && Date.now() < until) await new Promise((resolve) => setTimeout(resolve, 100));
    assert.ok(existsSync(png), "Model PNG was not saved.");
    assert.equal(readFileSync(png).subarray(0, 8).toString("hex"), "89504e470d0a1a0a");
    assert.equal(
      await page.evaluate(async () => {
        const req = await fetch("/api/v1/hello", {
          headers: { "X-CadForAI-Session": sessionStorage["viewer-session"] },
        });
        return (await req.json()).app;
      }),
      "desktop",
    );
    const button = (name) => page.getByRole("button", { name, exact: true });
    const saveDownload = async (control, name) => {
      const path = join(home, name);
      await app.evaluate(({ BrowserWindow }, { path, name }) => {
        const session = BrowserWindow.getAllWindows()[0].webContents.session;
        session.once("will-download", (event, item) => {
          if (!event.defaultPrevented && item.getSaveDialogOptions().defaultPath === name)
            item.setSavePath(path);
          else event.preventDefault();
        });
      }, { path, name });
      await button(control).click();
      const deadline = Date.now() + 20000;
      while (!existsSync(path) && Date.now() < deadline) await new Promise((resolve) => setTimeout(resolve, 100));
      assert.ok(existsSync(path), name + " was not saved.");
      return readFileSync(path);
    };
    await button("Export").click();
    const stl = await saveDownload("Download STL", "cad-sample-v1.stl");
    assert.equal(stl.readUInt32LE(80), 12);
    await page.getByRole("radio", { name: /3MF/ }).check();
    const threeMf = await saveDownload("Download 3MF", "cad-sample-v1.3mf");
    assert.equal(threeMf.subarray(0, 2).toString(), "PK");
    await button("Done").click();
    await button("Slice").click();
    await page.getByText("Generic PLA preview", { exact: true }).waitFor();
    await page.locator('select[aria-label="Slicer"] option').filter({ hasText: "OrcaSlicer" }).waitFor({ state: "attached" });
    const slice = page.getByRole("button", { name: /^Slice with / });
    if (await slice.count()) {
      await slice.click();
      await button("Save G-code").waitFor({ timeout: 60000 });
      const toolpath = await saveDownload("Save G-code", "cad-sample-v1-preview.gcode");
      assert.match(toolpath.toString(), /^G1\s/m);
      await button("Done").click();
    } else await button("Close").click();
    await button("Delete model sample").click();
    await button("Cancel").click();
    await canvas.waitFor();
    await button("Connect an AI").click();
    await page.getByLabel("AI client", { exact: true }).selectOption("cursor");
    await button("Review setup").click();
    const target = page.locator("code.connect-path");
    assert.equal(resolve(await target.innerText()), client);
    assert.equal(readFileSync(client, "utf8"), original);
    await button("Save connection").click();
    await page.getByText(/Settings saved\./).waitFor();
    assert.equal(JSON.parse(readFileSync(client, "utf8")).mcpServers["cad-for-ai"].env.CADFORAI_ALLOW_SCRIPTS, "0");
    await button("Review removal").click();
    assert.equal(resolve(await target.innerText()), client);
    await button("Remove connection").click();
    await page.getByText(/Connection removed\./).waitFor();
    assert.equal(readFileSync(client, "utf8"), original);
    await page.keyboard.press("Escape");
    await canvas.click();
    await page.getByRole("button", { name: "Add a note" }).click();
    await page.getByLabel("Note text").fill("Confirm this face");
    await page.getByRole("button", { name: "Save note" }).click();
    await page.getByRole("button", { name: "Mark done" }).waitFor();
    const notes = call("viewer.notes");
    assert.equal(notes.data.open_count, 1);
    assert.equal(notes.data.notes.rows[0][5], "Confirm this face");
    await page.getByRole("button", { name: "Mark done" }).click();
    await page.getByRole("button", { name: "Reopen" }).waitFor();
    assert.equal(call("viewer.notes").data.open_count, 0);
    assert.equal(app.windows().length, 1);
    assert.ok(existsSync(storage));

    // The Electron session also protects requests outside the renderer's HTML policy.
    let visits = 0;
    const foreign = createServer((_request, reply) => {
      visits++;
      reply.end("not the CAD engine");
    });
    await new Promise((resolve) => foreign.listen(0, "127.0.0.1", resolve));
    try {
      const denied = await app.evaluate(async ({ BrowserWindow }, otherPort) => {
        const { session } = BrowserWindow.getAllWindows()[0].webContents;
        try {
          await session.fetch("http://127.0.0.1:" + otherPort + "/");
          return false;
        } catch {
          return true;
        }
      }, foreign.address().port);
      assert.ok(denied);
      assert.equal(visits, 0);
    } finally {
      foreign.close();
    }

    // Invoke the native File menu's retry action and check that its fresh login restores the model.
    await app.evaluate(({ BrowserWindow, Menu }) => {
      const item = Menu.getApplicationMenu().getMenuItemById("retry");
      item.click(item, BrowserWindow.getAllWindows()[0], {});
    });
    await page.waitForURL((url) => url.protocol === "http:" && url.href !== address && !url.search);
    await canvas.waitFor();
    const retried = page.url();
    await assert.rejects(fetch(address, { signal: AbortSignal.timeout(3000) }), TypeError);
    // Stub the native dialogs, including an unsuccessful first choice, then exercise the real probe.
    await app.evaluate(({ BrowserWindow, Menu, dialog }) => {
      const file = process.env.CADFORAI_COMMAND;
      delete process.env.CADFORAI_COMMAND;
      let candidate = file + ".missing";
      dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [candidate] });
      dialog.showMessageBox = async (options) => {
        if (options.buttons?.[1] === "Choose Another Engine…" && candidate !== file) {
          if (!options.detail.includes("E_ENGINE_MISSING") || options.detail.includes(candidate))
            throw Error("unsafe or unclear pairing error");
          candidate = file;
          return { response: 1 };
        }
        if (
          options.buttons?.[1] !== "Test and pair" ||
          !options.detail.startsWith(candidate) ||
          options.defaultId !== 0
        )
          throw Error(options.message);
        return { response: 1 };
      };
      BrowserWindow.getAllWindows()[0].focus();
      Menu.getApplicationMenu().getMenuItemById("choose-engine").click();
    });
    await page.waitForURL((url) => url.protocol === "http:" && url.href !== retried && !url.search, { timeout: 75000 });
    await canvas.waitFor();
    const paired = JSON.parse(readFileSync(join(storage, "engine.json"), "utf8"));
    assert.equal(paired.executable, env.CADFORAI_COMMAND);
    assert.match(paired.sha256, /^[a-f0-9]{64}$/);
    const reconnected = page.url();

    const report = await app.evaluate(
      ({ Menu, dialog }) =>
        new Promise((resolve) => {
          dialog.showMessageBox = async (options) => {
            resolve(options);
            return { response: 0 };
          };
          Menu.getApplicationMenu().getMenuItemById("check-engine").click();
        }),
    );
    assert.equal(report.type, "info");
    assert.match(report.detail, /temporary STL/);
    assert.equal(page.url(), reconnected);
    assert.deepEqual(JSON.parse(readFileSync(join(storage, "engine.json"), "utf8")), paired);

    // A bad project must not leak the path or disturb the healthy session.
    const pending = app.waitForEvent("window");
    await app.evaluate(
      ({ app }, target) => {
        app.emit("second-instance", {}, [], process.cwd(), { target });
      },
      join(home, "missing-private-project.stl"),
    );
    const failed = await pending;
    await failed.getByText("E_PROJECT_OPEN", { exact: true }).waitFor({ timeout: 30000 });
    assert.doesNotMatch(await failed.locator("body").innerText(), /missing-private-project|\?t=/);
    await failed.close();
    assert.equal(page.url(), reconnected);
    await app.close();
    app = undefined;
    await assert.rejects(fetch(reconnected, { signal: AbortSignal.timeout(3000) }), TypeError);
  },
);
