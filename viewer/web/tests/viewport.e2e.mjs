// A real solid with a through-hole exercises stencil winding, picking across
// clipping planes, and in-browser acceleration on over 100,000 triangles.
import { test } from "node:test";
import assert from "node:assert/strict";
import { once } from "node:events";
import { execFileSync, spawn } from "node:child_process";
import { mkdirSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { createInterface } from "node:readline";
import { chromium } from "playwright";
import { PNG } from "pngjs";

async function openViewer(t, gear, prepare) {
  const root = mkdtempSync(join(tmpdir(), "cad-section-"));
  const cwd = join(root, "project");
  mkdirSync(cwd);
  const win = process.platform === "win32";
  const cli =
    process.env.CADFORAI_COMMAND || resolve("../../.venv", win ? "Scripts/cadforai.exe" : "bin/cadforai");
  const env = {
    ...process.env,
    HOME: root,
    USERPROFILE: root,
    APPDATA: join(root, "config"),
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
  let server, browser;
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
  if (gear) {
    const result = run(
      "std.gear",
      "module_mm=1",
      "teeth=18",
      "width_mm=4",
      "bore_mm=5",
      "kernel=mesh",
      "save_as=gear",
    );
    assert.equal(result.ok, true);
  }
  prepare?.(run);
  const assets = process.env.CADFORAI_VIEWER_STATIC ? ["--static", process.env.CADFORAI_VIEWER_STATIC] : [];
  server = spawn(cli, ["view", cwd, "--no-open", "--lifeline", "--json", ...assets], opts);
  const lines = createInterface({ input: server.stdout });
  const [bootstrap] = await Promise.race([
    once(lines, "line"),
    once(server, "exit").then(() => {
      throw Error("Viewer exited before startup");
    }),
  ]);
  browser = await chromium.launch({
    channel: process.env.CADFORAI_BROWSER || (win ? "msedge" : undefined),
    headless: true,
    args: ["--enable-unsafe-swiftshader"],
  });
  const page = await browser.newPage({
    viewport: { width: 1360, height: 840 },
    reducedMotion: "reduce",
    colorScheme: "light",
  });
  const errors = [];
  page.on("pageerror", (err) => errors.push(err.message));
  page.on("response", (response) => {
    const path = new URL(response.url()).pathname;
    if (response.status() >= 400 && path !== "/favicon.ico") errors.push(path + " " + response.status());
  });
  page.on("console", (msg) => {
    if (msg.type() === "error" && !msg.text().startsWith("Failed to load resource")) errors.push(msg.text());
  });
  let tree = false;
  page.on("worker", (worker) => {
    if (worker.url().includes("picking.worker")) tree = true;
  });
  const button = (name) => page.getByRole("button", { name, exact: true });
  page.setDefaultTimeout(40000);
  await page.goto(JSON.parse(bootstrap).url);
  const canvas = page.getByLabel("3D model");
  if (gear) await canvas.waitFor();
  return { page, canvas, button, errors, run, indexBuilt: () => tree };
}

test("review added, removed, resized and moved faces on their own revisions", { timeout: 160000 }, async (t) => {
  const { page, canvas, button, errors, run } = await openViewer(t, false, (create) => {
    for (const height of [5, 9])
      assert.ok(
        create("mesh.primitive", "shape=box", `size_mm=[22,18,${height}]`, "feature=box", "save_as=shape").ok,
      );
    assert.ok(create("mesh.primitive", "shape=cylinder", "r_mm=6", "h_mm=8", "feature=pin", "save_as=shape").ok);
  });
  const text = (value) => page.getByText(value, { exact: true });
  const compare = page.getByLabel("Compare with");
  const pick = async (label) => {
    const saved = page.waitForResponse(
      (response) => response.url().endsWith("/api/v1/selection") && response.request().method() === "PUT",
    );
    await button(label).click();
    assert.equal((await saved).status(), 200);
  };
  await compare.selectOption("2");
  await text("v3 minus v2").waitFor();
  await text("Added faces").click();
  await pick("pin.top");
  await text("shape@v3::pin.top").waitFor();
  await text("Removed faces").click();
  await button("Blink revisions").click();
  await pick("box.top");
  await text("Red shows box.top on v2 only. Open v2 to select that face.").scrollIntoViewIfNeeded();
  await button("Blink revisions").waitFor();
  assert.equal(await button("v2").getAttribute("aria-pressed"), "true");
  await button("Add a note").waitFor({ state: "hidden" });
  if (process.env.CADFORAI_SCREENSHOTS)
    await page.screenshot({ path: join(process.env.CADFORAI_SCREENSHOTS, "removed-face.png") });
  const frame = PNG.sync.read(await canvas.screenshot());
  const center = 4 * (Math.floor(frame.height / 2) * frame.width + Math.floor(frame.width / 2));
  const [red, green, blue] = frame.data.subarray(center, center + 3);
  assert.ok(
    red > 150 && green < 90 && blue < 120,
    `The old top face must be centered and red, saw ${red},${green},${blue}`,
  );
  await canvas.click();
  const cleared = run("viewer.selection").data;
  assert.equal(cleared.active, false);
  assert.equal(cleared.model, "shape@v3");
  assert.equal(cleared.items.rows[0][1], "shape@v3::pin.top");
  await button("box.bottom").click();
  await pick("pin.wall");
  await text("shape@v3::pin.wall").waitFor();
  await button("Close comparison").click();
  await page.getByLabel("Model revision").selectOption("2");
  await compare.selectOption("1");
  await text("v2 minus v1").waitFor();
  await text("Resized faces").click();
  await pick("box.side[+y] · +88 mm²");
  await text("shape@v2::box.side[+y]").waitFor();
  await text("Moved faces").click();
  await pick("box.top · 2.0000 mm");
  await text("shape@v2::box.top").waitFor();
  // Reverse the comparison. The displayed revision is now the older one.
  await compare.selectOption("3");
  await text("v2 minus v3").waitFor();
  await text("Removed faces").click();
  await pick("pin.top");
  await text("Red shows pin.top on v3 only. Open v3 to select that face.").waitFor();
  assert.equal(await button("v3").getAttribute("aria-pressed"), "true");
  await text("Added faces").click();
  await pick("box.top");
  await text("shape@v2::box.top").waitFor();
  const final = run("viewer.selection").data;
  assert.ok(final.verified && final.active && !final.latest);
  assert.equal(final.items.rows[0][1], "shape@v2::box.top");
  await button("Close comparison").click();
  assert.deepEqual(errors, []);
});

test(
  "pick a section cap without selecting a hidden rear face, then inspect and compare points",
  { timeout: 140000 },
  async (t) => {
    const { page, canvas, button, errors, indexBuilt } = await openViewer(t, true);
    await button("Grid (G)").click();
    await button("Orthographic projection").click();
    await canvas.press("7");
    await button("Section (S)").click();
    await page.mouse.move(2, 2);
    const image = PNG.sync.read(await canvas.screenshot());
    const { width: w, height: h, data } = image;
    const y = Math.floor(h / 2),
      x = Math.floor(w / 2);
    const amber = (col) => {
      const i = 4 * (y * w + col);
      return data[i] > 150 && data[i] > data[i + 1] + 20 && data[i + 1] > data[i + 2] + 20;
    };
    const mask = Array.from({ length: w - x }, (_, i) => x + i).filter(amber);
    assert.ok(mask.length > 45, "No cross-section fill: " + errors.join("; "));
    assert.ok(mask[0] > x + 20 && !amber(x), "The bore should remain open");
    const sample = mask[Math.floor(mask.length / 2)];
    // Exercise a real reset with a stationary camera. No subsequent pointer
    // action should be needed to schedule a frame and redraw the stencil caps.
    const extension = await canvas.evaluateHandle((el) =>
      el.getContext("webgl2").getExtension("WEBGL_lose_context"),
    );
    await extension.evaluate((ext) => ext.loseContext());
    const recovery = page.getByRole("status").filter({ hasText: "Restoring the 3D view" });
    await recovery.waitFor();
    assert.equal(await canvas.getAttribute("aria-disabled"), "true");
    await extension.evaluate((ext) => ext.restoreContext());
    await extension.dispose();
    await recovery.waitFor({ state: "hidden" });
    assert.equal(await canvas.getAttribute("aria-disabled"), null);
    const restored = PNG.sync.read(await canvas.screenshot());
    assert.deepEqual([restored.width, restored.height], [w, h]);
    const row = (image) => image.data.subarray(4 * y * w, 4 * (y + 1) * w);
    const original = row(image),
      after = row(restored);
    let changes = 0;
    for (let i = 0; i < original.length; i++) if (Math.abs(original[i] - after[i]) > 4) changes++;
    assert.ok(changes < 16, "The cut face, hole and camera framing should survive a WebGL reset.");
    const click = (col) => canvas.click({ position: { x: col, y } });
    await click(sample);
    await page.getByText(/^Picked at .*?, 2 mm$/).waitFor();
    assert.ok(indexBuilt(), "A large mesh should build a picking index in a worker.");
    await button("Close section").click();
    await button("Measure (M)").click();
    await click(sample);
    await click(sample + 12);
    await page
      .getByText("Center distance", { exact: true })
      .waitFor()
      .catch(async (error) => {
        t.diagnostic(await page.locator("body").innerText());
        t.diagnostic(errors.join(" "));
        throw error;
      });
    await page.locator(".viewport-distance").waitFor();
    await button("Show nearest points").click();
    await button("Show centers").click();
    await button("Show picked points").click();
    await button("Select").click();
    await click(sample);
    await page
      .getByRole("button", { name: /^Focus .*\./ })
      .first()
      .click();
    await page.getByRole("button", { name: "Fit model", exact: true }).click();
    await button("Add a note").click();
    await page.getByLabel("Note text").fill("Check this face.");
    await button("Save note").click();
    const pin = page.locator(".viewport-pin.note button");
    await pin.waitFor();
    assert.match(await pin.getAttribute("aria-label"), /^Note \d+ · Check this face\.$/);
    const show = page.getByLabel("Show pins on the model");
    await show.uncheck();
    await pin.waitFor({ state: "hidden" });
    await show.check();
    await pin.waitFor();
    await button("Section (S)").click();
    await pin.waitFor({ state: "hidden" });
    await button("Close section").click();
    await button("Details").click();
    await pin.click();
    await button("Mark done").click();
    await pin.waitFor({ state: "hidden" });
    assert.deepEqual(errors, []);
  },
);

test(
  "a note stays attached to an exploded assembly and a pinned reference survives primary changes",
  { timeout: 160000 },
  async (t) => {
    const { page, canvas, button, errors } = await openViewer(t, false);
    await button("Create sample models here").click();
    const hinge = page.getByRole("slider", { name: "hinge", exact: true });
    await hinge.waitFor({ timeout: 75000 }).catch(async (e) => {
      t.diagnostic(await page.locator("body").innerText());
      t.diagnostic(errors.join(" "));
      throw e;
    });
    const height = page.locator("dt").filter({ hasText: "Z size" }).locator("+ dd");
    const posed = page.getByText("Posed dimensions · display mesh", { exact: true });
    assert.ok(parseFloat(await height.innerText()) > 60);
    await hinge.press("Home");
    await posed.waitFor();
    assert.equal(parseFloat(await height.innerText()), 13.5);
    await button("Section (S)").click();
    await button("Analyze").click();
    await page.getByText("Section · Z = 4.75 mm", { exact: true }).waitFor();
    await page.getByText("Section area", { exact: true }).waitFor();
    await button("Close section").click();
    await button("Fit model to top view").click();
    await canvas.click();
    await button("Add a note").click();
    await page.getByLabel("Note text").fill("Check closed lid.");
    await button("Save note").click();
    const pin = page.locator(".viewport-pin.note button");
    await pin.waitFor();
    await button("lid").click();
    await pin.waitFor({ state: "hidden" });
    await button("lid").click();
    await pin.waitFor();
    await button("Details").click();
    await hinge.press("ArrowRight");
    await pin.waitFor({ state: "hidden" });
    await hinge.press("Home");
    await pin.waitFor();
    // The lid explodes primarily along Z. Observe it from above and the side.
    await button("Home view").click();
    const explode = page.getByRole("slider", { name: "Explode", exact: true });
    const start = await pin.boundingBox();
    await explode.press("PageUp");
    assert.ok(+(await explode.inputValue()) > 0);
    assert.equal(parseFloat(await height.innerText()), 13.5);
    await page
      .waitForFunction(
        ({ x, y }) => {
          const b = document.querySelector(".viewport-pin.note button")?.getBoundingClientRect();
          return b?.width && Math.hypot(b.x - x, b.y - y) > 1;
        },
        start,
        { timeout: 5000 },
      )
      .catch(async (e) => {
        t.diagnostic(JSON.stringify({ start, end: await pin.boundingBox(), errors }));
        throw e;
      });
    await button("Details").click();
    await pin.press("Enter");
    await button("Mark done").waitFor();
    assert.equal(await explode.inputValue(), "0");
    await button("Mark done").click();
    await pin.waitFor({ state: "hidden" });

    const plate = page.getByRole("button", { name: /^plate .* · 2 versions$/ });
    const layers = page.locator("details.reference-layers");
    const showLayers = async () => {
      await layers.waitFor();
      if (!(await layers.evaluate((el) => el.open))) await layers.locator("summary").click();
    };
    await plate.click();
    await button("Previous revision").waitFor();
    await showLayers();
    await button("Add reference gearbox").click();
    const hide = button("Hide gearbox@v1");
    await page.getByText("gearbox@v1", { exact: true }).waitFor();
    await button("Grid (G)").click();
    await button("Home view").click();
    const pixels = async () => {
      await page.mouse.move(3, 3);
      return PNG.sync.read(await canvas.screenshot());
    };
    const shown = await pixels();
    await hide.click();
    await button("Show gearbox@v1").waitFor();
    const hidden = await pixels();
    assert.equal(hidden.width, shown.width);
    let changed = 0,
      ghost;
    for (let y = 155; y < shown.height - 90; y += 2)
      for (let x = 45; x < shown.width - 45; x += 2) {
        const i = 4 * (y * shown.width + x);
        if (hidden.data[i] - shown.data[i] > 22) {
          changed++;
          if (hidden.data[i] > 222 && hidden.data[i + 2] > 225) ghost = { x, y };
        }
      }
    assert.ok(changed > 600 && ghost, "Reference geometry must be visible beyond the primary model.");
    await button("Show gearbox@v1").click();
    await hide.waitFor();
    await canvas.click({ position: ghost });
    await button("Details").click();
    await page.getByText(/^Click a face to inspect it/).waitFor();
    // Becoming the main model suppresses the matching ghost without removing it.
    await button("gearbox asm · 1 version").click();
    await hinge.waitFor();
    await showLayers();
    await page.getByText("gearbox@v1 · Main", { exact: true }).waitFor();
    assert.ok(await hide.isDisabled());
    await plate.click();
    await button("Previous revision").waitFor();
    await showLayers();
    await button("Remove gearbox@v1").click();
    await page.getByText("Reference models (0)", { exact: true }).waitFor();
    assert.deepEqual(errors, []);
  },
);
