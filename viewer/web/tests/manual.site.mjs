// Test only a generated public manual. Use a disposable browser and a mock clipboard.
import assert from "node:assert/strict";
import { once } from "node:events";
import { readFileSync, realpathSync } from "node:fs";
import { createServer } from "node:http";
import { extname, join, relative, resolve, isAbsolute } from "node:path";
import { test } from "node:test";
import { pathToFileURL } from "node:url";
import { runInNewContext } from "node:vm";
import { chromium, firefox, webkit } from "playwright";
import AxeBuilder from "@axe-core/playwright";

const source = process.env.CADFORAI_DOCS_SITE || resolve("../../site");
assert.ok(isAbsolute(source), "CADFORAI_DOCS_SITE must point to an absolute, generated site folder");
const directory = realpathSync(source);
const types = {
  ".html": "text/html; charset=utf-8",
  ".css": "text/css",
  ".js": "text/javascript",
  ".svg": "image/svg+xml",
  ".xml": "text/xml",
  ".json": "application/json",
  ".md": "text/markdown",
};
const topics = JSON.parse(readFileSync(join(directory, "reference", "topics.json"), "utf8"));
const read = (file) => readFileSync(join(directory, file), "utf8");

test("numeric suffixes keep distinct search keys, including on a second load", () => {
  const patch = readFileSync(new URL("../../../tools/manual/token-set.js", import.meta.url), "utf8");
  const prototype = {
    toString() {
      return "ambiguous";
    },
  };
  const self = { lunr: { TokenSet: { prototype } } };
  runInNewContext(patch, { self });
  const key = (edges, final = false) => prototype.toString.call({ edges, final });
  const shared = { 0: { id: 123 }, 4: { id: 56 } };
  assert.notEqual(key({ 0: { id: 123456 } }), key(shared));
  assert.notEqual(key(shared), key(shared, true));
  assert.equal(key({ b: { id: 3 }, a: { id: 1 } }), key({ a: { id: 1 }, b: { id: 3 } }));
  const first = prototype.toString;
  runInNewContext(patch, { self });
  assert.equal(prototype.toString, first);
});

// Exercise the real packaged worker. Testing all exact queries through the
// worker complements a smaller number of interactive searches and clicks.
async function checkRanking(page, t) {
  const catalog = JSON.parse(read("reference/catalog.json"));
  const byName = [...catalog.implemented, ...catalog.reserved].map(({ name }) => [
    name,
    "ops/" + name + ".html",
  ]);
  const tasks = [
    ["how to install", "quickstart.html"],
    ["MCP setup", "connect.html"],
    ["thin walls", "ops/measure.thickness.html"],
    ["compare revisions", "ops/model.diff.html"],
    ["export STL", "ops/io.write.html"],
    ["check gcode", "ops/gcode.fill.html"],
    ["wall thickness", "ops/measure.thickness.html"],
    ["mass", "ops/measure.mass.html"],
    ["3 axis milling", "ops/check.cnc.html"],
    ["five axis", "ops/check.cnc5.html"],
    ["hinged enclosure", "ops/gen.hinge_box.html"],
    ["hinge pins", "ops/print.pip_hinge.html"],
    ["split model", "ops/print.split_for_bed.html"],
    ["four bar", "ops/asm.solve.html"],
    ["natural frequencies", "ops/fe.modal.html"],
    ["laser cutting cost", "ops/cost.sheet.html"],
    ["PCB outline", "ops/ecad.board_outline.html"],
    ["routing a tube", "ops/route.pipe.html"],
    ["USDZ", "ops/io.usd.html"],
    ["support blocker", "ops/print.support_blocker.html"],
    ["lathe", "ops/check.turning.html"],
    ["heat map", "ops/view.heatmap.html"],
    ["cable clip", "ops/gen.cable_clip.html"],
    ["timing pulley", "ops/std.pulley.html"],
    ["slice with OrcaSlicer", "ops/slice.run.html"],
  ];
  await page.waitForFunction(() => window.__index?.docs?.length > 0);
  const misses = await page.evaluate(
    async (queries) => {
      const config = JSON.parse(document.getElementById("__config").textContent);
      const worker = new Worker(config.search);
      const send = (packet) =>
        new Promise((resolve, reject) => {
          worker.onmessage = (event) => resolve(event.data);
          worker.onerror = (event) => reject(new Error(event.message));
          worker.postMessage(packet);
        });
      const misses = [];
      try {
        await send({ type: 0, data: { ...window.__index, options: { suggest: true } } });
        for (const [term, expected] of queries) {
          const reply = await send({ type: 2, data: term });
          const first = reply.data.items[0]?.[0]?.location?.split("#")[0];
          if (first !== expected) misses.push({ term, first, expected });
        }
      } finally {
        worker.terminate();
      }
      return misses;
    },
    [...byName, ...tasks],
  );
  assert.deepEqual(misses, []);
  t.diagnostic(byName.length + " exact names and " + tasks.length + " task queries matched the first result");
}

async function loopback(t) {
  const server = createServer((request, response) => {
    try {
      const url = new URL(request.url, "http://127.0.0.1");
      const path = realpathSync(join(directory, decodeURIComponent(url.pathname)));
      const local = relative(directory, path);
      if (request.method !== "GET" || isAbsolute(local) || local.startsWith("..") || !types[extname(path)])
        throw Error();
      const content = readFileSync(path);
      response.writeHead(200, { "Content-Type": types[extname(path)] });
      response.end(content);
    } catch {
      response.writeHead(404);
      response.end();
    }
  });
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  t.after(() => new Promise((resolve) => server.close(resolve)));
  return "http://127.0.0.1:" + server.address().port + "/";
}

const modes = [
  [chromium, true],
  [chromium, false],
];
if (process.env.CADFORAI_CROSS_BROWSER === "1") modes.push([firefox, true], [webkit, true]);

for (const [type, offline] of modes) {
  const name = type.name() + (offline ? "-disk" : "-http");
  test("manual search, navigation and AI handoff " + name, { timeout: 160000 }, async (t) => {
    const browser = await type.launch(
      type === chromium
        ? {
            channel: process.env.CADFORAI_BROWSER || (process.platform === "win32" ? "msedge" : undefined),
          }
        : {},
    );
    t.after(() => browser.close());
    const base = offline ? pathToFileURL(directory + "/").href : await loopback(t);
    const context = await browser.newContext({
      viewport: { width: 1280, height: 840 },
      reducedMotion: "reduce",
    });
    if (offline) await context.setOffline(true);
    const page = await context.newPage();
    page.setDefaultTimeout(12000);
    const errors = [],
      external = [],
      failed = [];
    page.on("pageerror", (error) => errors.push(error.message.slice(0, 125)));
    page.on("console", (msg) => {
      if (msg.type() === "error") errors.push(msg.text().slice(0, 130));
    });
    page.on("requestfailed", (request) =>
      failed.push([new URL(request.url()).pathname.split("/").at(-1), request.failure()?.errorText]),
    );
    await context.route(/^https?:/, (route) => {
      if (!offline && route.request().url().startsWith(base)) return route.continue();
      external.push(new URL(route.request().url()).hostname);
      return route.abort();
    });
    await page.addInitScript(() => {
      window.copied = [];
      Object.defineProperty(navigator, "clipboard", {
        value: {
          writeText: async (text) => {
            if (window.decline) throw Error();
            window.copied.push(text);
          },
        },
      });
    });

    const actions = page.getByRole("group", { name: "Page actions" });
    const button = (name) => actions.getByRole("button", { name, exact: true });
    const capture = async (id) => {
      if (process.env.CADFORAI_SCREENSHOTS)
        await page.screenshot({
          path: join(process.env.CADFORAI_SCREENSHOTS, "manual-" + name + "-" + id + ".png"),
        });
    };
    const limits = async () => {
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
      for (const control of await actions.locator("a, button").all()) {
        await control.click({ trial: true });
        assert.ok(
          await control.evaluate((el) => {
            const r = el.getBoundingClientRect();
            return (
              r.left >= 0 &&
              r.right <= innerWidth + 1 &&
              r.height >= 24 &&
              r.bottom <= innerHeight + 1 &&
              el.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2))
            );
          }),
        );
      }
    };
    const checkCopy = async (topic) => {
      const source = topics[topic];
      assert.ok(source);
      await button("Copy for AI").click();
      await page.getByText(/Page copied as Markdown/).waitFor();
      const copied = await page.evaluate(() => window.copied.at(-1));
      assert.ok(copied === read(source), "Markdown differs from " + source);
      await button("Copy docs command").click();
      await page.getByText(/Command copied/).waitFor();
      assert.equal(await page.evaluate(() => window.copied.at(-1)), "cadforai docs " + topic);
      assert.equal(
        await page.locator('head link[rel="alternate"][type="text/markdown"]').getAttribute("href"),
        source.split("/").at(-1),
      );
    };
    const goHome = async ({ drawer = false, section } = {}) => {
      const logo = page.locator(drawer ? "a.md-nav__button.md-logo" : "a.md-header__button.md-logo");
      if (drawer) {
        await page.locator('.md-header__button[for="__drawer"]').click();
        // A guide opens its own section. Use its back arrow to reach the root menu.
        if (section) await page.locator("label.md-nav__title").filter({ hasText: section }).click();
        await logo.click({ trial: true });
        await capture("navigation-" + page.viewportSize().width);
      }
      // Check the file target even over HTTP, where a directory link can appear to work.
      assert.equal(await logo.evaluate((link) => link.href), base + "index.html");
      await logo.click();
      await page.waitForURL(base + "index.html");
      await page.locator('.cad-page-tools[data-topic="overview"]').waitFor();
      await limits();
    };
    const search = async (term) => {
      if (page.viewportSize().width < 960) await page.locator('.md-header__button[for="__search"]').click();
      const input = page.getByRole("textbox", { name: "Search", exact: true });
      await input.click();
      if (page.viewportSize().width >= 960) await input.fill(term);
      else await input.pressSequentially(term);
      const results = page.locator(".md-search-result__list");
      // Earlier keystrokes may already have the requested page as a secondary hit.
      // Wait until the exact name wins, then open the first result a reader sees.
      const match = results.locator("a").first();
      await page.waitForFunction(
        (term) => document.querySelector(".md-search-result__list a")?.href.includes(term + ".html"),
        term,
      );
      await capture("results-" + term);
      assert.ok(
        (await results.locator("a").first().getAttribute("href")).includes(term + ".html"),
        "first match for " + term,
      );
      await match.click();
      await page.waitForURL((u) => u.pathname.endsWith("/ops/" + term + ".html"));
      await page.getByRole("heading", { level: 1 }).filter({ hasText: term }).waitFor();
    };
    const audit = async (label) => {
      // axe loads linked style sheets with XMLHttpRequest, which file origins block.
      // Scan the identical pages over loopback and exercise offline controls separately.
      if (type !== chromium || offline) return;
      const report = await new AxeBuilder({ page }).setLegacyMode(true).analyze();
      for (const issue of report.violations)
        t.diagnostic(
          [
            label,
            issue.id,
            issue.impact,
            issue.nodes.length,
            issue.nodes[0].target,
            issue.nodes[0].failureSummary?.slice(0, 170),
          ].join(" "),
        );
      return report.violations
        .filter((issue) => ["serious", "critical"].includes(issue.impact))
        .map((issue) => issue.id);
    };

    try {
      await page.goto(base + "index.html");
      await actions.waitFor();
      await limits();
      await capture("overview");
      const violations = (await audit("overview")) || [];
      await checkCopy("overview");
      for (const operation of ["check.cnc", "check.cnc5", "fit.iso286", "sheet.jog"]) {
        await search(operation);
        await checkCopy(operation);
      }
      await search("gcode.fill");
      await limits();
      await capture("operation");
      await checkCopy("gcode.fill");
      await page.evaluate(() => {
        window.decline = true;
      });
      await button("Copy for AI").click();
      const fallback = page.getByRole("textbox", { name: "Page Markdown" });
      assert.ok((await fallback.inputValue()) === read(topics["gcode.fill"]));
      assert.ok(
        await fallback.evaluate(
          (el) => el === document.activeElement && !el.selectionStart && el.selectionEnd === el.value.length,
        ),
      );
      await button("Copy docs command").click();
      assert.equal(await page.getByLabel("Documentation command").inputValue(), "cadforai docs gcode.fill");
      await page.evaluate(() => {
        window.decline = false;
      });
      await button("Copy for AI").click();
      assert.ok(await fallback.isHidden());
      await goHome();
      await page.setViewportSize({ width: 390, height: 720 });
      await limits();
      await search("viewer.focus");
      await checkCopy("viewer.focus");
      await limits();
      await capture("phone");
      const wide = page.locator(".md-typeset__scrollwrap").first();
      await wide.scrollIntoViewIfNeeded();
      if (await wide.evaluate((el) => el.scrollWidth > el.clientWidth + 1)) {
        assert.equal(await wide.getAttribute("tabindex"), "0");
        await wide.press("ArrowRight");
        await page.waitForFunction(() => document.querySelector(".md-typeset__scrollwrap").scrollLeft > 0);
      }
      violations.push(...((await audit("phone")) || []));
      await goHome({ drawer: true });
      await page.setViewportSize({ width: 320, height: 500 });
      await page.goto(base + "agent-guide.html");
      await checkCopy("agent-guide");
      await limits();
      await capture("compact");
      if (offline && type === chromium) await checkRanking(page, t);
      const download = page.waitForEvent("download");
      await actions.getByRole("link", { name: "Download Markdown" }).click();
      const file = await download;
      assert.equal(file.suggestedFilename(), "agent-guide.md");
      assert.ok(readFileSync(await file.path(), "utf8") === read("agent-guide.md"));
      await goHome({ drawer: true, section: "Start here" });
      assert.deepEqual(external, []);
      assert.deepEqual(errors, []);
      assert.deepEqual(
        failed.filter(([file]) => file !== "agent-guide.md"),
        [],
      );
      assert.deepEqual(violations, []);
    } catch (error) {
      t.diagnostic(JSON.stringify({ errors, external, failed }));
      await capture("error").catch(() => {});
      throw error;
    }
  });
}
