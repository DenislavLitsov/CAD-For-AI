// Opt-in measurements. Do not compare software rasterization to an interactive GPU budget.
import assert from "node:assert/strict";
import { test } from "node:test";
import { execFileSync } from "node:child_process";
import { existsSync } from "node:fs";
import { resolve } from "node:path";

function timings(values) {
  const sorted = [...values].sort((a, b) => a - b);
  const at = (p) => Math.round(sorted[Math.ceil(sorted.length * p) - 1] * 10) / 10;
  return { samples: values.length, median_ms: at(0.5), p95_ms: at(0.95), max_ms: at(1) };
}

async function memory(browser, tab) {
  const { processInfo } = await browser.send("SystemInfo.getProcessInfo");
  const { metrics } = await tab.send("Performance.getMetrics");
  const data = Object.fromEntries(metrics.map(({ name, value }) => [name, value]));
  const stats = { jsHeapMiB: Math.round(data.JSHeapUsedSize / 2 ** 20), nodes: data.Nodes };
  const python = resolve("../../.venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
  if (existsSync(python)) {
    // Limit inspection to processes in this test's browser instance. Shared RSS can be counted more than once.
    const pids = processInfo.map((p) => String(p.id));
    const source = [
      "import psutil,sys,json",
      "rss = private = missing = 0",
      "for arg in sys.argv[1:]:",
      "    try: info = psutil.Process(int(arg)).memory_info()",
      "    except psutil.Error: continue",
      "    rss += info.rss",
      "    private += getattr(info, 'private', 0)",
      "    missing += int(not hasattr(info, 'private'))",
      "print(json.dumps(dict(rssMiB=round(rss/2**20), privateMiB=round(private/2**20) if not missing else None)))",
    ].join("\n");
    Object.assign(
      stats,
      JSON.parse(
        execFileSync(python, ["-I", "-c", source, ...pids], { encoding: "utf8", windowsHide: true }),
      ),
    );
  }
  return stats;
}

async function twoFrames(page) {
  await page.evaluate(
    () => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(() => done()))),
  );
}

// Count frames which issued an actual large triangle draw. A page may call
// requestAnimationFrame while the renderer has nothing to redraw.
function observeDisplay() {
  window.cadFrames = [];
  for (const [method, index] of [
    ["drawElements", 1],
    ["drawArrays", 2],
  ]) {
    const original = WebGL2RenderingContext.prototype[method];
    WebGL2RenderingContext.prototype[method] = function (...args) {
      if (args[0] === this.TRIANGLES && args[index] >= 2_500_000) {
        const time = document.timeline.currentTime;
        if (time != null && window.cadFrames.at(-1) !== time) window.cadFrames.push(time);
      }
      return original.apply(this, args);
    };
  }
}

async function orbit(page, x, y) {
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.evaluate(() => {
    window.cadFrames.length = 0;
  });
  for (let k = 1; k <= 32; ++k) await page.mouse.move(x + k * 5, y + 24 * Math.sin(k / 5));
  await page.mouse.up();
  const frames = await page.evaluate(() => {
    const all = window.cadFrames;
    return all.slice(1).map((t, i) => t - all[i]);
  });
  assert.ok(frames.length > 3, "missing orbit frame samples");
  return timings(frames);
}

async function idle(page, browser) {
  const cpu = async () =>
    (await browser.send("SystemInfo.getProcessInfo")).processInfo.reduce((sum, p) => sum + p.cpuTime, 0);
  // A slow comparison can finish well after the camera settles. It draws
  // the changed faces once and clears them when the summary expires. Allow
  // that real work to complete before sampling an untouched, static scene.
  await page.getByRole("region", { name: "Recent changes" }).waitFor({ state: "detached", timeout: 120000 });
  await twoFrames(page);
  await page.waitForFunction(() => {
    const last = window.cadFrames.at(-1) ?? 0;
    return performance.now() - last > 650;
  });
  const start = performance.now(),
    before = await cpu();
  const draws = await page.evaluate(async () => {
    const count = window.cadFrames.length;
    await new Promise((resolve) => setTimeout(resolve, 2000));
    return window.cadFrames.length - count;
  });
  const delta = Math.max(0, (await cpu()) - before);
  return { draws, browserCpuPctOfOneCore: Math.round((delta * 1000000) / (performance.now() - start)) / 10 };
}

export function testPerformance(openViewer) {
  if (process.env.CADFORAI_STRESS !== "1") return;
  test("measure large models and repeated live revisions", { timeout: 900000 }, async (t) => {
    const { page, run, errors, external, button, text, canvas, save } = await openViewer(
      t,
      false,
      observeDisplay,
      {
        viewport: { width: 1920, height: 1080 },
        deviceScaleFactor: 1,
      },
    );
    const report = (title, row) => t.diagnostic(title + " " + JSON.stringify(row));
    await text("Watching");
    const browser = await page.context().browser().newBrowserCDPSession();
    const tab = await page.context().newCDPSession(page);
    await tab.send("Performance.enable");
    const { gpu } = await browser.send("SystemInfo.getInfo");
    report("Graphics", { renderer: gpu.auxAttributes?.glRenderer, viewport: page.viewportSize() });
    const saveTimes = [],
      displayTimes = [];
    for (let height = 30; height < 51; height++) {
      const start = performance.now();
      save(height);
      const returned = performance.now();
      await text(height + " mm");
      await twoFrames(page);
      if (height === 30) {
        report("Cold save to two frames", { ms: Math.round(performance.now() - start) });
      } else {
        saveTimes.push(returned - start);
        displayTimes.push(performance.now() - returned);
      }
    }
    report("CLI save", timings(saveTimes));
    report("CLI return to dimensions plus two frames", timings(displayTimes));
    assert.equal(await page.getByLabel("Model revision").inputValue(), "21");
    report("Small model", await memory(browser, tab));

    for (const segments of [1002, 1414]) {
      const start = performance.now();
      const mesh = run(
        "mesh.primitive",
        "shape=sphere",
        "r_mm=32",
        "segments=" + segments,
        "feature=round",
        "save_as=foot",
      );
      assert.equal(mesh.data.tris, segments * (segments - 2));
      const returned = performance.now();
      await page
        .getByText(mesh.data.tris.toLocaleString("en-US"), { exact: true })
        .waitFor({ timeout: 180000 });
      await page.getByRole("toolbar").waitFor();
      await twoFrames(page);
      const ready = performance.now();
      const box = await canvas.boundingBox();
      const x = box.x + box.width / 2,
        y = box.y + box.height / 2;
      report("Detailed mesh", {
        triangles: mesh.data.tris,
        cliMs: Math.round(returned - start),
        displayMs: Math.round(ready - returned),
        ...(await memory(browser, tab)),
      });
      const status = page.locator("footer .status");
      const samples = [];
      for (let i = 0; i < 6; i++) {
        await page.mouse.move(box.x + 18, box.y + box.height - 80);
        await status.filter({ hasText: "Drag to orbit" }).waitFor();
        const then = performance.now();
        await page.mouse.move(x + i, y);
        await status.filter({ hasText: "surface" }).waitFor();
        samples.push(performance.now() - then);
      }
      report("Hover to visible label", timings(samples));
      report("Large mesh draw intervals", await orbit(page, x, y));
      await canvas.click();
      await button("Add a note").waitFor();
      const pick = run("viewer.selection");
      assert.equal(pick.data.verified, true);
      assert.match(pick.data.items.rows[0][1], /::round\.surface/);
      report("After picking", await memory(browser, tab));
      await button("Home view").click();
      await twoFrames(page);
      const resting = await idle(page, browser);
      report("Idle after orbit", resting);
      assert.equal(resting.draws, 0, "an idle view kept drawing the large mesh");
    }
    const picker = page.getByLabel("Model revision");
    const switches = [];
    let transfers = 0, workers = 0;
    page.on("worker", (worker) => {
      if (worker.url().includes("picking.worker")) workers++;
    });
    page.on("request", (request) => {
      if (request.url().endsWith(".glb")) transfers++;
    });
    for (let cycle = 1; cycle <= 12; ++cycle) {
      for (const [version, triangles] of [
        ["22", 1002000],
        ["23", 1996568],
      ]) {
        const before = performance.now();
        await picker.selectOption(version);
        await page.getByText(triangles.toLocaleString("en-US"), { exact: true }).waitFor({ timeout: 90000 });
        await page.getByRole("toolbar").waitFor();
        await twoFrames(page);
        switches.push(performance.now() - before);
      }
      report("Large model cycle " + cycle, { ...await memory(browser, tab), transfers, workers });
    }
    report("Switch between detailed revisions", timings(switches));
    assert.equal(transfers, 0, "the current model's two detailed revisions fit the geometry cache");
    assert.equal(workers, 0, "returning to these buffers should reuse the completed picking trees");
    await canvas.click();
    await button("Add a note").waitFor();
    assert.match(run("viewer.selection").data.items.rows[0][1], /^foot@v23::round\.surface/);
    await button("Follow latest").click();
    save(9);
    await text("9 mm");
    await twoFrames(page);
    report("Return to small model", await memory(browser, tab));
    assert.deepEqual(errors, []);
    assert.deepEqual(external, []);
  });
}
