// Runs against a real CLI child with an isolated home, project, cache and browser context.
import assert from "node:assert/strict";
import { test } from "node:test";
import { execFileSync, spawn } from "node:child_process";
import { once } from "node:events";
import { existsSync, mkdtempSync, mkdirSync, rmSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { createInterface } from "node:readline";
import { PNG } from "pngjs";
import { chromium } from "playwright";
import { assertCentered } from "./centering.mjs";

async function openViewer(t, home = false, beforeLoad) {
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
    CODEX_HOME: join(root, ".codex"),
    COPILOT_HOME: join(root, ".copilot"),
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
  server = spawn(cli, ["view", home ? "--home" : cwd, "--no-open", "--json", "--lifeline"], opts);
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
  const context = await browser.newContext({
    viewport: { width: 1280, height: 780 },
    reducedMotion: "reduce",
    colorScheme: "light",
  });
  const page = await context.newPage();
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
  if (beforeLoad) await page.addInitScript(beforeLoad);
  await page.goto(url);
  return { root, cwd, page, button, canvas, text, save, run, errors, external, opts, cli };
}

test("export STL and 3MF, slice locally and restore a deleted model", { timeout: 180000 }, async (t) => {
  const { root, page, button, text, save, errors, external } = await openViewer(t);
  const shot = async (label) => {
    if (process.env.CADFORAI_SCREENSHOTS)
      await page.screenshot({ path: join(process.env.CADFORAI_SCREENSHOTS, label + ".png") });
  };
  await text("Watching");
  assert.ok(await button("Export").isDisabled());
  save(8);
  await text("8 mm");
  await button("Export").click();
  const dialog = page.getByRole("dialog");
  await shot("output-stl");
  async function download(control, filename) {
    const pending = page.waitForEvent("download");
    await button(control).click();
    const result = await pending;
    assert.equal(result.suggestedFilename(), filename);
    await result.saveAs(join(root, filename));
    return readFileSync(join(root, filename));
  }
  const stl = await download("Download STL", "cad-foot-v1.stl");
  assert.equal(stl.readUInt32LE(80), 12);
  await page.getByRole("radio", { name: /3MF/ }).check();
  const mf = await download("Download 3MF", "cad-foot-v1.3mf");
  assert.equal(mf.subarray(0, 2).toString(), "PK");
  await button("Done").click();
  for (const width of [320, 390, 660, 1024, 1280]) {
    await page.setViewportSize({ width, height: width === 320 ? 540 : 780 });
    for (const action of ["Export", "Slice", "Inspector", "Open model"]) {
      const box = await button(action).boundingBox();
      assert.ok(box && box.x >= 0 && box.x + box.width <= width, action + " header at " + width);
    }
    await button("Slice").click();
    await page
      .locator('select[aria-label="Slicer"] option')
      .filter({ hasText: "OrcaSlicer" })
      .waitFor({ state: "attached" });
    assert.ok(await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth + 1));
    if (width === 320 || width === 1280) await shot("slice-at-" + width);
    if (width !== 1280) await button("Close").click();
  }
  const slicer = page.getByLabel("Slicer", { exact: true });
  const engines = await slicer
    .locator("option:enabled")
    .evaluateAll((rows) => rows.map((row) => row.value).filter(Boolean));
  if (engines.length) {
    for (const id of engines) {
      await slicer.selectOption(id);
      await page.getByRole("button", { name: /^Slice with / }).click();
      await button("Save G-code").waitFor({ timeout: 90000 });
      await text("Slice complete");
      await shot("slice-" + id);
      const code = await download("Save G-code", "cad-foot-v1-preview.gcode");
      assert.match(code.toString(), /^G1\s/m);
      assert.match(code.toString(), id === "orca" ? /OrcaSlicer/i : /PrusaSlicer/i);
    }
    await button("Done").click();
  } else {
    assert.ok(await slicer.isDisabled());
    await page.getByText(/Install OrcaSlicer or PrusaSlicer/).waitFor();
    await button("Close").click();
  }
  if (!(await button("Delete model foot").isVisible())) await button("Project panel").click();
  await button("Delete model foot").click();
  await button("Cancel").click();
  await button("Delete model foot").click();
  await shot("trash-confirm");
  save(12);
  await button("Move to Trash").click();
  await dialog.getByRole("alert").waitFor();
  await button("Cancel").click();
  await text("12 mm");
  await button("Delete model foot").click();
  await button("Move to Trash").click();
  await text("Trash (1)");
  await text("Inspect a model");
  assert.ok(await button("Slice").isDisabled());
  assert.equal(await button("Create sample models here").count(), 0);
  await page.reload();
  await text("Watching");
  await page.getByText("Trash (1)", { exact: true }).click();
  await button("Restore model foot").click();
  await button("Restore model").click();
  await text("12 mm");
  await button("foot mesh · 2 versions").waitFor();
  assert.deepEqual(errors, []);
  assert.deepEqual(external, []);
});

test(
  "choose one assembly part for export, remove it and recover its prior revision",
  { timeout: 130000 },
  async (t) => {
    const { page, button, errors, external } = await openViewer(t);
    await button("Create sample models here").click();
    await button("Isolate hinge_pin").click();
    await button("Export").click();
    const geometry = page.getByLabel("Geometry", { exact: true });
    assert.equal(await geometry.inputValue(), "hinge_pin");
    await geometry.selectOption("lid");
    const file = page.waitForEvent("download");
    await button("Download STL").click();
    assert.equal((await file).suggestedFilename(), "cad-gearbox-v1-lid.stl");
    await button("Done").click();
    await button("Show all parts (4 hidden)").click();
    await button("Remove part lid").click();
    const dialog = page.getByRole("dialog");
    await dialog.getByText(/attached joints.*hinge/).waitFor();
    if (process.env.CADFORAI_SCREENSHOTS)
      await page.screenshot({ path: join(process.env.CADFORAI_SCREENSHOTS, "remove-lid.png") });
    await dialog.getByRole("button", { name: "Remove part", exact: true }).click();
    await button("gearbox asm · 2 versions").waitFor();
    await button("Isolate hinge_pin").waitFor();
    assert.equal(await button("Remove part lid").count(), 0);
    assert.equal(await button("Play hinge").count(), 0);
    const versions = page.getByLabel("Model revision");
    await versions.selectOption("1");
    await button("Play hinge").waitFor();
    assert.ok(await button("Remove part lid").isDisabled());
    await button("Restore as new revision").click();
    await button("Restore revision").click();
    await button("gearbox asm · 3 versions").waitFor();
    await button("Play hinge").waitFor();
    assert.equal(await versions.inputValue(), "3");
    assert.ok(await button("Remove part lid").isEnabled());
    assert.deepEqual(errors, []);
    assert.deepEqual(external, []);
  },
);

test(
  "a large assembly permits orbit during preview and enables picks only on the detailed model",
  { timeout: 110000 },
  async (t) => {
    const { page, button, text, canvas, run, errors, external } = await openViewer(t);
    await text("Watching");
    let release;
    const refinement = new Promise((resolve) => {
      release = resolve;
    });
    t.after(() => release());
    await page.route("**/api/v1/view", async (route) => {
      const data = route.request().postDataJSON();
      if (data.model === "array" && !data.progressive) await refinement;
      await route.continue();
    });
    const parts = {},
      placements = {};
    for (let i = 0; i < 24; i++) {
      const key = "piece" + i;
      parts[key] = "fixture:cube";
      placements[key] = [
        [1, 0, 0, 14 * (i % 6)],
        [0, 1, 0, 14 * Math.floor(i / 6)],
        [0, 0, 1, 0],
        [0, 0, 0, 1],
      ];
    }
    assert.ok(
      run(
        "asm.create",
        "parts=" + JSON.stringify(parts),
        "placements=" + JSON.stringify(placements),
        "save_as=array",
      ).ok,
    );
    await text("Preview · Loading detail…");
    await canvas.waitFor();
    assert.ok(await button("Export").isDisabled());
    assert.equal(await page.getByRole("toolbar").count(), 0);
    const box = await canvas.boundingBox();
    const x = box.x + box.width / 2,
      y = box.y + box.height / 2;
    await page.mouse.move(x, y);
    await page.mouse.down();
    await page.mouse.move(x + 55, y - 25, { steps: 10 });
    release();
    await page.mouse.up();
    await page.getByRole("toolbar").waitFor();
    assert.ok(await button("Export").isEnabled());
    await button("Isolate piece23").waitFor();
    assert.deepEqual(errors, []);
    assert.deepEqual(external, []);
  },
);

test("a missing graphics context offers a retry without exposing or reusing the login code", async (t) => {
  const { page, button, text, errors } = await openViewer(t, false, () => {
    const original = HTMLCanvasElement.prototype.getContext;
    window.restoreTestGraphics = () => {
      HTMLCanvasElement.prototype.getContext = original;
    };
    HTMLCanvasElement.prototype.getContext = function (kind, ...args) {
      return kind.startsWith("webgl") ? null : original.call(this, kind, ...args);
    };
  });
  await text("WebGL 2 is unavailable");
  assert.equal(new URL(page.url()).search, "");
  const origin = await page.evaluate(() => performance.timeOrigin);
  await button("Retry 3D view").click();
  await page.getByRole("button", { name: "Retry 3D view", disabled: false }).waitFor();
  await page.evaluate(() => window.restoreTestGraphics());
  await button("Retry 3D view").click();
  await text("Watching");
  assert.equal(await page.evaluate(() => performance.timeOrigin), origin);
  assert.deepEqual(errors, []);
});

test(
  "a selected printing finding reaches the agent with its signed model revision and location",
  { timeout: 100000 },
  async (t) => {
    const { page, text, run, errors, external } = await openViewer(t);
    await text("Watching");
    assert.ok(run("mesh.primitive", "shape=sphere", "r_mm=6", "segments=24", "save_as=ball").ok);
    const report = run("check.fdm", "model=ball@v1");
    assert.ok(report.ok);
    await page.getByRole("toolbar").getByRole("button", { name: "Checks" }).click();
    await page.getByRole("button", { name: /check\.fdm/ }).click();
    const saved = page.waitForResponse(
      (r) =>
        r.url().endsWith("/api/v1/selection") &&
        r.request().method() === "PUT" &&
        r.request().postDataJSON().items?.[0]?.kind === "finding",
    );
    await page.getByRole("button", { name: "Finding A · FDM_OVERHANG", exact: true }).click();
    assert.equal((await saved).status(), 200);
    const pick = run("viewer.selection").data;
    assert.ok(pick.active && pick.latest && pick.verified);
    assert.equal(pick.model, "ball@v1");
    const [row] = pick.items.rows;
    assert.deepEqual(row.slice(0, 3), ["finding", report.id + "/A", "FDM_OVERHANG"]);
    assert.equal(row[5].length, 3);
    assert.ok(row[5].every(Number.isFinite));
    assert.deepEqual(errors, []);
    assert.deepEqual(external, []);
  },
);

test("open a folder or copy an isolated CAD preview from the startup screen", { timeout: 100000 }, async (t) => {
  const { page, cwd, run, save, button, text, errors, external } = await openViewer(t, true);
  const dialog = page.getByRole("dialog", { name: "Projects" });
  await dialog.waitFor();
  await text("Open a design or start a project");
  assert.equal(await dialog.getByRole("listitem").count(), 0);
  save(12);
  assert.equal(run("io.write", "model=foot", "path=foot.stl", "sidecar=false").ok, true);
  const original = readFileSync(join(cwd, "foot.stl"));
  await page.setViewportSize({ width: 390, height: 700 });
  await button("Open folder").click();
  await button("Browse").click();
  await button("Test hinge").click();
  const filter = page.getByLabel("Filter folders and models");
  await filter.fill("nothing matches");
  await text("No matches in this folder.");
  assert.ok(await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth));
  await filter.fill("foot");
  await button("Preview foot.stl").click();
  await dialog.waitFor({ state: "hidden" });
  await page.setViewportSize({ width: 1280, height: 780 });
  await page.getByRole("toolbar").waitFor();
  if (!(await button("Close inspector").isVisible())) await button("Inspector").click();
  await text("Read-only preview");
  if (process.env.CADFORAI_SCREENSHOTS)
    await page.screenshot({ path: join(process.env.CADFORAI_SCREENSHOTS, "home-preview.png") });
  await button("Copy into a new project").click();
  await page.getByLabel("New project name").fill("Foot copy");
  await button("Create and open").click();
  await page.locator("header .folder").filter({ hasText: "Foot copy" }).waitFor();
  await text("12 mm");
  await text("Shared workspace");
  assert.deepEqual(readFileSync(join(cwd, "foot.stl")), original);
  await button("Projects").click();
  await button("Open folder").click();
  await button("Browse").click();
  await button("Home folder").click();
  await button("Test hinge").click();
  await button("Preview foot.stl").waitFor();
  const switching = page.waitForResponse((response) => response.url().endsWith("/api/v1/project"));
  await button("Open this folder").click();
  const response = await switching;
  assert.ok(response.ok(), "Failed to open project, status " + response.status());
  await page.locator("header .folder").filter({ hasText: "Test hinge" }).waitFor();
  await text("12 mm");
  assert.deepEqual(errors, []);
  assert.deepEqual(external, []);
});

test(
  "live MCP saves update the gearbox unless the user pinned an older revision",
  { timeout: 120000 },
  async (t) => {
    const { page, button, opts, cli, errors, external } = await openViewer(t);
    const python = join(dirname(cli), process.platform === "win32" ? "python.exe" : "python");
    if (!existsSync(python)) return t.skip("Requires the CAD virtual environment with the MCP extra");
    const client = fileURLToPath(new URL("./save_pose.py", import.meta.url));
    const savePose = (version, angle) =>
      execFileSync(python, [client, cli, String(version), String(angle)], {
        ...opts,
        timeout: 65000,
        encoding: "utf8",
      }).trim();
    await button("Create sample models here").click();
    const hinge = page.getByRole("slider", { name: "hinge", exact: true });
    assert.equal(await hinge.inputValue(), "65");
    let reloads = 0;
    page.on("load", () => reloads++);
    const revision = page.getByLabel("Model revision");
    const observed = (version, angle) =>
      page.waitForFunction(
        ([v, a]) =>
          document.querySelector('select[aria-label="Model revision"]')?.value === v &&
          document.querySelector('input[aria-label="hinge"]')?.value === a,
        [String(version), String(angle)],
      );
    const filter = page.getByLabel("Selection filter");
    const spread = page.getByRole("slider", { name: "Explode" });
    await filter.selectOption("part");
    await button("Isolate hinge_pin").click();
    await spread.press("ArrowRight");
    const saved = savePose(1, 30);
    if (saved === "missing-mcp") return t.skip("Install the MCP extra to exercise live saves");
    assert.equal(saved, "gearbox@v2");
    await observed(2, 30);
    await button("Show all parts (4 hidden)").waitFor();
    assert.equal(await filter.inputValue(), "part");
    assert.equal(await spread.inputValue(), "0.01");
    await button("Workspace activity").click();
    const activity = page.getByRole("dialog", { name: "Workspace activity" });
    await activity.getByText("Saved gearbox v2", { exact: true }).waitFor();
    await activity.getByText("asm.pose", { exact: true }).waitFor();
    await button("Close activity").click();
    await revision.selectOption("1");
    await observed(1, 65);
    assert.equal(savePose(2, 85), "gearbox@v3");
    await revision.locator("option").filter({ hasText: "v3" }).waitFor({ state: "attached" });
    await observed(1, 65);
    await button("Follow latest").click();
    await observed(3, 85);
    assert.equal(reloads, 0);
    assert.deepEqual(errors, []);
    assert.deepEqual(external, []);
  },
);

test("the sample lid swings about a visible stationary hinge pin", { timeout: 90000 }, async (t) => {
  const { page, button, canvas, errors, external } = await openViewer(t);
  await button("Create sample models here").click();
  const hinge = page.getByRole("slider", { name: "hinge", exact: true });
  const pin = button("hinge_pin");
  await pin.waitFor();
  assert.equal(await hinge.inputValue(), "65");
  assert.equal(await page.getByRole("slider", { name: "pin_mount" }).count(), 0);
  const shot = async (label) => {
    // The cube's hovered cell is also painted over the canvas screenshot.
    await page.mouse.move(2, 2);
    const data = await canvas.screenshot({
      path: process.env.CADFORAI_SCREENSHOTS && join(process.env.CADFORAI_SCREENSHOTS, label + ".png"),
    });
    return PNG.sync.read(data);
  };
  await shot("hinge-home");
  await button("Minimum hinge").click();
  assert.equal(await hinge.inputValue(), "0");
  await button("Maximum hinge").click();
  assert.equal(await hinge.inputValue(), "110");
  const field = page.getByRole("spinbutton", { name: "hinge position" });
  await field.fill("57.2");
  await field.press("Enter");
  assert.equal(await hinge.inputValue(), "57.2");
  await hinge.press("Shift+ArrowLeft");
  assert.equal(await hinge.inputValue(), "47.2");
  await button("Isolate hinge_pin").click();
  await button("Show all parts (4 hidden)").click();
  await button("Reset pose").click();
  await button("Grid (G)").click();
  await button("Orthographic projection").click();
  await hinge.press("End");
  await button("Fit model to front view").click();
  await page.waitForFunction(() => {
    const shown = [...document.querySelectorAll(".vc-cell.center")].filter(
      (el) => getComputedStyle(el).visibility === "visible",
    );
    return shown.length === 1 && shown[0].dataset.key === "0,-1,0";
  });
  const changes = (a, b) => {
    assert.deepEqual([a.width, a.height], [b.width, b.height]);
    const changed = [];
    for (let i = 0; i < a.data.length; i += 4) {
      if (Math.abs(a.data[i] - b.data[i]) > 25 || Math.abs(a.data[i + 2] - b.data[i + 2]) > 25)
        changed.push(i / 4);
    }
    return changed;
  };
  // Keep the camera fixed. Hiding just the pin must uncover the same patch
  // of the bore at each limit, while the lid's silhouette moves substantially.
  const atLimit = async (key, angle) => {
    await hinge.press(key);
    assert.equal(await hinge.inputValue(), String(angle));
    const visible = await shot("hinge-" + angle);
    await pin.click();
    const pixels = changes(visible, await shot("hinge-no-pin-" + angle));
    await pin.click();
    assert.ok(pixels.length > 100, "pin head must be visible from the front");
    return { visible, pixels };
  };
  const open = await atLimit("End", 110);
  const closed = await atLimit("Home", 0);
  const mask = new Set(closed.pixels);
  assert.ok(open.pixels.filter((p) => mask.has(p)).length > 0.95 * Math.max(mask.size, open.pixels.length));
  assert.ok(changes(open.visible, closed.visible).length > 2000, "lid must move");
  await button("Play hinge").click();
  await page.waitForFunction(() => Number(document.querySelector('input[aria-label="hinge"]').value) > 10);
  await button("Pause motion").click();
  await button("Reset pose").click();
  assert.equal(await hinge.inputValue(), "65");
  const filter = page.getByLabel("Selection filter");
  await filter.selectOption("part");
  await filter.selectOption("face");
  await page.getByText(/Browse faces \(/).click();
  await page.getByLabel("Filter faces").fill("hinge_middle");
  const picked = "lid/hinge_middle.knuckle";
  await button("Select " + picked).click();
  await page.getByText("gearbox@v1::" + picked, { exact: true }).waitFor();
  await button("Focus on " + picked).click();
  await page.getByText("Ask your AI", { exact: true }).click();
  await page.getByLabel("Custom AI prompt").fill("Check this hinge.");
  assert.ok(await button("Copy prompt").isEnabled());
  if (process.env.CADFORAI_SCREENSHOTS)
    await page.screenshot({ path: join(process.env.CADFORAI_SCREENSHOTS, "hinge-focus.png") });
  assert.deepEqual(errors, []);
  assert.deepEqual(external, []);
});

test(
  "inspect, annotate, follow revisions and import on large and compact displays",
  { timeout: 180000 },
  async (t) => {
    const { cwd, page, button, canvas, text, save, run, errors, external } = await openViewer(t);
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
    page.once("dialog", (dialog) => dialog.dismiss());
    await button("gearbox asm · 1 version").click();
    assert.equal(await page.getByLabel("Note text").inputValue(), "Confirm the dimensions.");
    await button("Projects").click();
    await button("New project").click();
    await page.getByLabel("Project name").fill("Interrupted");
    page.once("dialog", (dialog) => dialog.dismiss());
    await button("Create project").click();
    await button("Close projects").click();
    assert.equal(await page.getByLabel("Note text").inputValue(), "Confirm the dimensions.");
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

test(
  "manage browser projects, thumbnails and display preferences across real workspace changes",
  { timeout: 150000 },
  async (t) => {
    const { root, cwd, page, button, text, save, run, errors, external } = await openViewer(t);
    const projects = button("Projects");
    const dialog = page.getByRole("dialog", { name: "Projects" });
    const theme = page.getByLabel("Theme", { exact: true });
    const keys = page.getByRole("checkbox", { name: "Single-key shortcuts" });
    const current = async (name) => {
      await page.locator("header .folder").filter({ hasText: name }).waitFor();
      await text("Watching");
      assert.equal(new URL(page.url()).search, "");
    };
    const exposed = async (control) => {
      await control.scrollIntoViewIfNeeded();
      assert.ok(
        await control.evaluate((el) => {
          const r = el.getBoundingClientRect();
          return (
            r.left >= 0 &&
            r.top >= 0 &&
            r.right <= innerWidth &&
            r.bottom <= innerHeight &&
            el.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2))
          );
        }),
        "Inaccessible control: " + control,
      );
    };
    await current("Test hinge");
    const previous = await page.context().newPage();
    await previous.goto(run("view", cwd, "--url", "--json").url);
    await previous.getByText("Watching", { exact: true }).waitFor();
    await page.bringToFront();
    const thumb = page.waitForResponse((r) => r.url().endsWith("/api/v1/thumbnail"));
    save(12);
    await text("12 mm");
    assert.equal((await thumb).status(), 200);
    const downloading = page.waitForEvent("download");
    await button("Save PNG").click();
    const download = await downloading;
    assert.equal(download.suggestedFilename(), "cad-view.png");
    const image = PNG.sync.read(readFileSync(await download.path()));
    assert.ok(image.width > 200 && image.height > 200);
    await projects.click();
    const preview = button("Open Test hinge").locator("img");
    await preview.waitFor();
    await preview.evaluate((el) => el.decode());
    assert.deepEqual(await preview.evaluate((el) => [el.naturalWidth, el.naturalHeight]), [320, 200]);
    await button("Pin Test hinge").click();
    await button("Unpin Test hinge").waitFor();
    await theme.selectOption("dark");
    await page.locator("html[data-theme=dark]").waitFor();
    await keys.uncheck();
    await page.locator(".projects-prefs input:not(:checked):enabled").waitFor();
    for (const [width, height] of [
      [1280, 780],
      [660, 500],
      [390, 680],
      [320, 568],
    ]) {
      await page.setViewportSize({ width, height });
      assert.ok(await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth));
      if (process.env.CADFORAI_SCREENSHOTS)
        await page.screenshot({ path: join(process.env.CADFORAI_SCREENSHOTS, "projects-" + width + ".png") });
      for (const control of [
        button("Close projects"),
        button("New project"),
        button("Open folder"),
        button("Open file"),
        button("Try the sample project"),
        button("Unpin Test hinge"),
        theme,
        keys,
      ])
        await exposed(control);
    }
    await button("New project").click();
    await page.getByLabel("Project name").fill("Desk hinge");
    await exposed(button("Create project"));
    await button("Create project").click();
    await page.setViewportSize({ width: 1280, height: 780 });
    await current("Desk hinge");
    await previous.bringToFront();
    await previous.getByRole("alert").filter({ hasText: "This tab is disconnected" }).waitFor();
    assert.equal(await previous.locator("header .folder").innerText(), "Test hinge");
    await previous.close();
    await text("Inspect a model");
    await page.locator("html[data-theme=dark]").waitFor();
    const desk = join(root, "CAD_For_AI", "Desk hinge");
    assert.deepEqual(JSON.parse(readFileSync(join(desk, "cadforai.json"), "utf8")), { cadforai: 1 });
    await projects.click();
    assert.equal(await keys.isChecked(), false);
    assert.equal(await theme.inputValue(), "dark");
    await button("New project").click();
    await page.getByLabel("Project name").fill("Desk hinge");
    await button("Create project").click();
    await dialog.getByRole("alert").filter({ hasText: "already exists" }).waitFor();
    await button("Open Test hinge").click();
    await current("Test hinge");
    await text("12 mm");
    await page.keyboard.press("s");
    assert.equal(await button("Section").getAttribute("aria-pressed"), "false");
    await projects.click();
    await keys.check();
    await theme.selectOption("light");
    await page.locator("html[data-theme=light]").waitFor();
    await page.keyboard.press("Escape");
    await dialog.waitFor({ state: "hidden" });
    await page.keyboard.press("s");
    await button("Close section").click();
    await projects.click();
    await button("Open folder").click();
    await page.getByLabel("Folder path").fill(desk);
    await button("Open project").click();
    await current("Desk hinge");
    await projects.click();
    await button("Try the sample project").click();
    await current("Gearbox");
    await button("Play hinge").click();
    await button("Pause motion").click();
    await projects.click();
    await button("Remove Desk hinge from recents").click();
    await button("Open Desk hinge").waitFor({ state: "hidden" });
    await button("Clear recents").click();
    await button("Clear list").click();
    await text("Projects you open will appear here.");
    assert.equal(run("io.write", "model=foot", "path=foot.stl", "sidecar=false").ok, true);
    const chooser = page.waitForEvent("filechooser");
    await button("Open file").click();
    await (await chooser).setFiles(join(cwd, "foot.stl"));
    await text("12 mm");
    await text("Read-only preview");
    await projects.click();
    await text("Projects you open will appear here.");
    assert.deepEqual(errors, []);
    assert.deepEqual(external, []);
  },
);
