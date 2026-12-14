// Runs against a real CLI child with an isolated home, project, cache and browser context.
import assert from "node:assert/strict";
import { test } from "node:test";
import { execFileSync, spawn } from "node:child_process";
import { once } from "node:events";
import { mkdtempSync, mkdirSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { createInterface } from "node:readline";
import { chromium } from "playwright";
import { assertCentered } from "./centering.mjs";

test(
  "inspect, annotate, follow revisions and import on large and compact displays",
  { timeout: 180000 },
  async (t) => {
    const root = mkdtempSync(join(tmpdir(), "cad-web-"));
    const cwd = join(root, "Test hinge");
    mkdirSync(cwd);
    const win = process.platform === "win32";
    const cli =
      process.env.CADFORAI_COMMAND || resolve("../../.venv", win ? "Scripts/cadforai.exe" : "bin/cadforai");
    const env = {
      ...process.env,
      HOME: root,
      USERPROFILE: root,
      APPDATA: join(root, "roaming"),
      LOCALAPPDATA: join(root, "local"),
      XDG_CACHE_HOME: join(root, "cache"),
      XDG_STATE_HOME: join(root, "state"),
      XDG_CONFIG_HOME: join(root, "config"),
      XDG_DATA_HOME: join(root, "data"),
      CADFORAI_WORKSPACE: cwd,
      CADFORAI_ALLOW_PLUGINS: "0",
      CADFORAI_ALLOW_SCRIPTS: "0",
      CADFORAI_DAEMON: "off",
    };
    const opts = { env, cwd, windowsHide: true };
    const run = (...args) => JSON.parse(execFileSync(cli, args, { ...opts, timeout: 60000, encoding: "utf8" }));
    const save = (h) =>
      assert.equal(
        run("mesh.primitive", "shape=box", "size_mm=[22,18," + h + "]", "feature=foot", "save_as=foot").ok,
        true,
      );
    let browser, server;
    t.after(async () => {
      await browser?.close();
      if (server?.exitCode === null) {
        const ended = once(server, "exit");
        server.stdin.end();
        const timer = setTimeout(() => server.kill(), 15000);
        const [code] = await ended;
        clearTimeout(timer);
        assert.equal(code, 0);
      }
      rmSync(root, { recursive: true, force: true, maxRetries: 10, retryDelay: 200 });
    });
    server = spawn(cli, ["view", cwd, "--no-open", "--json", "--lifeline"], opts);
    const lines = createInterface({ input: server.stdout });
    const first = await Promise.race([
      once(lines, "line"),
      once(server, "exit").then(() => {
        throw Error("Engine exited during startup");
      }),
    ]);
    const { url } = JSON.parse(first[0]);
    browser = await chromium.launch({
      channel: process.env.CADFORAI_BROWSER || (win ? "msedge" : undefined),
      headless: true,
      args: ["--enable-unsafe-swiftshader"],
    });
    const page = await browser.newPage({
      viewport: { width: 1280, height: 780 },
      reducedMotion: "reduce",
      colorScheme: "light",
    });
    page.setDefaultTimeout(25000);
    const errors = [];
    page.on("pageerror", (err) => errors.push(err.message));
    const external = [];
    page.on("request", (r) => {
      if (/^https?:/.test(r.url()) && new URL(r.url()).origin !== new URL(url).origin)
        external.push(new URL(r.url()).origin);
    });
    const button = (name) => page.getByRole("button", { name, exact: true });
    const canvas = page.getByLabel("3D model");
    const text = (value) => page.getByText(value, { exact: true }).waitFor();
    await page.goto(url);
    await button("Create sample models here").click();
    await canvas.waitFor();
    await text("Watching");
    await button("Play hinge").waitFor();
    await button("Fit model to top view").click();
    await canvas.click();
    await button("Add a note").waitFor();
    await page.getByRole("slider", { name: "hinge", exact: true }).press("ArrowRight");
    await button("Add a note").waitFor({ state: "hidden" });
    await button("Play input").click();
    await button("Pause motion").click();
    await button("Reset pose").click();
    save(8);
    assert.equal(run("io.write", "model=foot", "path=foot.stl", "sidecar=false").ok, true);
    await button("foot mesh · 1 version").click();
    await text("8 mm");
    assert.equal(new URL(page.url()).search, "");
    await button("Connect an AI").click();
    await page.getByLabel("AI client", { exact: true }).selectOption("codex");
    const config = page.getByLabel("Client settings");
    await config.waitFor();
    assert.match(await config.inputValue(), /\[mcp_servers\.cad-for-ai\]/);
    await button("Check again").click();
    await button("Show diagnostics").click();
    await page.getByText(/protocol=1/).waitFor();
    await page.keyboard.press("Escape");
    await page.getByRole("dialog").waitFor({ state: "hidden" });
    await canvas.click();
    await button("Add a note").click();
    await page.getByLabel("Note text").fill("Confirm the dimensions.");
    await button("Save note").click();
    await button("Mark done").waitFor();
    const pick = run("viewer.selection").data;
    assert.equal(pick.verified, true);
    assert.equal(pick.model, "foot@v1");
    const id = run("viewer.notes").data.notes.rows[0][0];
    assert.equal(
      run("viewer.notes", "answer=" + JSON.stringify([id]), "reply=Checked the test part.", "done=false").ok,
      true,
    );
    await text("Checked the test part.");
    await button("Details").click();
    save(6);
    const menu = page.getByLabel("Model revision");
    await menu.waitFor();
    await text("6 mm");
    await menu.selectOption("1");
    await text("8 mm");
    save(4);
    await menu.locator("option").filter({ hasText: "v3" }).waitFor({ state: "attached" });
    assert.equal(await menu.inputValue(), "1");
    await button("Follow latest").click();
    await text("4 mm");
    await page.getByLabel("Compare with").selectOption("1");
    await text("v3 minus v1");
    await text("-1,584 mm³");
    await button("v1").click();
    await button("v3").click();
    await button("Overlay").click();
    await button("Close comparison").click();
    await button("Section (S)").click();
    await page.getByLabel("Section axis").selectOption("x");
    await button("Flip").click();
    await button("Analyze").click();
    await text("72 mm²");
    await text("44 mm");
    for (const [width, height] of [
      [1280, 780],
      [660, 628],
      [390, 726],
    ]) {
      await page.setViewportSize({ width, height });
      await page.getByRole("toolbar").waitFor();
      for (const control of [
        menu,
        button("Fit model"),
        button("Flip"),
        button("Analyze"),
        page.getByLabel("Section axis"),
        button("Measure (M)"),
        button("Grid (G)"),
        button("Close inspector"),
      ]) {
        const unobscured = await control.evaluate((el) => {
          const r = el.getBoundingClientRect();
          return (
            r.left >= 0 &&
            r.right <= innerWidth &&
            r.top >= 0 &&
            r.bottom <= innerHeight &&
            el.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2))
          );
        });
        assert.equal(unobscured, true, "Occluded control on " + width + "px: " + control);
      }
    }
    await button("Close section").click();
    await button("Orthographic projection").click();
    await button("Fit model").click();
    await page.setViewportSize({ width: 1280, height: 780 });
    const chooser = page.waitForEvent("filechooser");
    await button("Open model").click();
    await (await chooser).setFiles(join(cwd, "foot.stl"));
    await text("Unitless file. Confirm dimensions in millimeters.");
    assert.equal(await button("Pin note (P)").isDisabled(), true);
    await text("8 mm");
    await assertCentered(page, canvas, button);
    await button("Save to project").click();
    assert.equal(await button("Save model").isDisabled(), true);
    await page.getByLabel("New model name").fill("second_foot");
    await button("Save model").click();
    await text("Shared workspace");
    await page.getByRole("heading", { name: "second_foot", exact: true }).waitFor();
    assert.equal(run("measure.bbox", "model=second_foot@v1").ok, true);
    await button("Project panel").click();
    await button("foot.stl").click();
    await text("Read-only preview");
    await text("8 mm");
    assert.equal(run("io.write", "model=foot@v3", "path=foot.stl", "sidecar=false").ok, true);
    await text("4 mm");
    await button("Section (S)").click();
    await button("Analyze").click();
    await text("72 mm²");
    assert.deepEqual(errors, []);
    assert.deepEqual(external, []);
  },
);
