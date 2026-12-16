// An isolated component test. Render a known square under a private DOM overlay and inspect actual PNG bytes.
// The browser's clipboard is stubbed so these tests never touch the user's clipboard.
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";
import { PNG } from "pngjs";
import { build } from "vite";

const fixture = `
import * as T from "three";
import { createElement } from "react";
import { createRoot } from "react-dom/client";
import { Stage } from "./viewport/scene.ts";
import { ExportImage } from "./ExportImage.tsx";
import "./style.css";
import "../../prototype/css/tokens.css";

const stage = new Stage(document.querySelector("canvas"), document.querySelector("#cube"));
window.stage = stage;
createRoot(document.querySelector("#export")).render(createElement(ExportImage, {stage}));
window.populate = () => {
  const block = new T.Mesh(new T.BoxGeometry(20, 20, 20), new T.MeshBasicMaterial({ color: 0xfd100f }));
  stage.focus.add(block);
  stage.pieces.push({ object: block, name: "block", offset: new T.Vector3(), faces: [] });
  stage.view("front", false);
  stage.projection();
};
Object.defineProperty(navigator, "clipboard", {value: {
  async write([item]) {
    const png = await item.getType("image/png");
    window.image = Array.from(new Uint8Array(await png.arrayBuffer()));
  }
}});
`;

async function mount(page) {
  // Bundle in memory. Do not start a development server or overwrite the packaged viewer.
  const root = fileURLToPath(new URL("../", import.meta.url));
  const entry = join(root, "src/snapshot-test.ts").replaceAll("\\", "/");
  const [output] = await build({
    root,
    configFile: false,
    logLevel: "silent",
    define: { "process.env.NODE_ENV": JSON.stringify("production") },
    plugins: [
      {
        name: "snapshot-fixture",
        resolveId(id) {
          if (id.endsWith("snapshot-test.ts")) return entry;
        },
        load(id) {
          if (id.endsWith("snapshot-test.ts")) return fixture;
        },
      },
    ],
    build: { write: false, lib: { entry, name: "Preview", formats: ["es"] } },
  });
  const script = output.output.find((f) => f.type === "chunk").code;
  const css = output.output.find((f) => f.fileName.endsWith(".css")).source;
  await page.route("**/*", (route) =>
    route.fulfill({
      contentType: "text/html",
      body: `<!doctype html><html><head><style>${css}</style></head>
      <body><section class="stage" style="width:900px;height:300px">
      <canvas></canvas><div style="background:#ff00ff;position:absolute;inset:20px">Private review text</div></section>
      <div id="cube"></div><aside class="inspector" id="export" style="width:275px"></aside></body></html>`,
    }),
  );
  await page.goto("http://127.0.0.1/export");
  await page.addScriptTag({ type: "module", content: script });
}

function square(frame, width, height) {
  assert.deepEqual([frame.width, frame.height], [width, height]);
  let left = width,
    top = height,
    right = 0,
    bottom = 0,
    magenta = 0;
  for (let i = 0; i < width * height; i++) {
    const red = frame.data[4 * i],
      blue = frame.data[4 * i + 2];
    if (red > 249 && blue < 35) {
      const x = i % width,
        y = Math.floor(i / width);
      left = Math.min(x, left);
      right = Math.max(x, right);
      top = Math.min(y, top);
      bottom = Math.max(y, bottom);
    }
    if (red > 245 && blue > 245 && frame.data[4 * i + 1] < 10) magenta++;
  }
  assert.ok(right - left > 12 && Math.abs(right - left - (bottom - top)) < 3, "missing or distorted model");
  assert.ok(
    Math.abs(right + left + 1 - width) < 3 && Math.abs(bottom + top + 1 - height) < 3,
    "model off center",
  );
  assert.equal(magenta, 0, "private page content leaked");
  assert.equal(frame.data[3], 255, "background is transparent");
}

function sameView(saved, copied) {
  square(copied, saved.width, saved.height);
  for (let i = 0; i < saved.data.length; i += 4) {
    for (let channel = 0; channel < 4; channel++) {
      const difference = Math.abs(saved.data[i + channel] - copied.data[i + channel]);
      if (difference) {
        assert.fail(
          "Clipboard and download differ at pixel " + i / 4 + ", channel " + channel + " by " + difference,
        );
      }
    }
  }
}

test(
  "PNG export preserves framing, excludes page content and handles unavailable features",
  { timeout: 60000 },
  async (t) => {
    const browser = await chromium.launch({
      channel: process.env.CADFORAI_BROWSER || (process.platform === "win32" ? "msedge" : undefined),
      headless: true,
      args: ["--enable-unsafe-swiftshader"],
    });
    t.after(() => browser.close());
    const page = await browser.newPage({
      viewport: { width: 1280, height: 940 },
      deviceScaleFactor: 2,
      reducedMotion: "reduce",
    });
    page.setDefaultTimeout(8000);
    const errors = [];
    page.on("pageerror", (err) => errors.push(err.message));
    await mount(page);
    const save = page.getByRole("button", { name: "Save PNG" });
    const copy = page.getByRole("button", { name: "Copy image" });
    const status = (hasText) => page.getByRole("status").filter({ hasText }).waitFor();
    const settle = () =>
      page.evaluate(
        () => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r(true)))),
      );
    const camera = () => page.evaluate(() => window.stage.cameraState());
    const thumb = async () =>
      PNG.sync.read(
        Buffer.from((await page.evaluate(() => window.stage.thumbnail())).split(",")[1], "base64"),
      );
    await save.click();
    await status("Show a model");
    assert.equal(await page.evaluate(() => window.stage.thumbnail()), undefined);
    await page.evaluate(() => window.populate());
    await settle();
    for (const action of [copy, save]) {
      assert.ok(
        await action.evaluate((el) => {
          const box = el.getBoundingClientRect();
          return el.contains(document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2));
        }),
        "Export button must be unobscured in the narrow inspector",
      );
    }
    const before = await camera();
    // Reproduce a save during the reduced-resolution interval after a slow orbit frame.
    // Do this in the same browser task so the render loop cannot restore the buffer first.
    const resolution = await page.evaluate(async () => {
      const { stage } = window;
      stage.renderer.setPixelRatio(1);
      stage.restoreAt = performance.now() + 300;
      const before = stage.canvas.width;
      const image = await createImageBitmap(await stage.png());
      const size = [before, image.width, image.height];
      image.close();
      return size;
    });
    assert.deepEqual(resolution, [900, 1800, 600]);
    assert.deepEqual(await camera(), before);
    const got = page.waitForEvent("download");
    await save.press("Enter");
    const download = await got;
    await status("PNG download started.");
    assert.equal(download.suggestedFilename(), "cad-view.png");
    const frame = PNG.sync.read(await readFile(await download.path()));
    square(frame, 1800, 600);
    square(await thumb(), 320, 200);
    assert.deepEqual(await camera(), before);
    await copy.click();
    await status("Image copied.");
    const copied = await page.evaluate(() => window.image);
    sameView(frame, PNG.sync.read(Buffer.from(copied)));
    // Try both accelerated and read-back-oriented 2D surfaces as might
    // occur under memory pressure. Leave any explicit application choice alone.
    const differences = await page.evaluate(async () => {
      const original = HTMLCanvasElement.prototype.getContext;
      const probe = document.createElement("canvas");
      probe.width = window.stage.canvas.width;
      probe.height = window.stage.canvas.height;
      const pixels = probe.getContext("2d", { willReadFrequently: true });
      const trials = [];
      let first;
      try {
        for (const readback of [false, true, false, true]) {
          HTMLCanvasElement.prototype.getContext = function (kind, attrs) {
            return original.call(
              this,
              kind,
              kind === "2d" ? { willReadFrequently: readback, ...attrs } : attrs,
            );
          };
          const png = await createImageBitmap(await window.stage.png());
          pixels.drawImage(png, 0, 0);
          png.close();
          const next = pixels.getImageData(0, 0, probe.width, probe.height).data;
          if (!first) first = next;
          let max = 0,
            changed = 0,
            sample;
          for (let offset = 0; offset < next.length; offset += 4) {
            let diff = 0;
            for (let c = 0; c < 4; c++) diff = Math.max(diff, Math.abs(first[offset + c] - next[offset + c]));
            if (diff > 0) changed++;
            if (diff > max) {
              max = diff;
              sample = [
                offset / 4,
                Array.from(first.slice(offset, offset + 4)),
                Array.from(next.slice(offset, offset + 4)),
              ];
            }
          }
          trials.push({ readback, max, changed, sample });
        }
      } finally {
        HTMLCanvasElement.prototype.getContext = original;
      }
      return trials;
    });
    t.diagnostic("Repeated export differences " + JSON.stringify(differences));
    assert.ok(
      differences.every((d) => d.max === 0),
      "unchanged snapshots must have identical pixels",
    );
    await page.evaluate(() => {
      navigator.clipboard.write = async () => {
        throw new DOMException("refused", "NotAllowedError");
      };
    });
    await copy.click();
    await status("Clipboard unavailable. Use Save PNG instead.");
    assert.ok(await save.isEnabled());
    await page.evaluate(() => {
      document.querySelector(".stage").style.width = "360px";
      document.querySelector(".stage").style.height = "500px";
      document.documentElement.dataset.theme = "dark";
    });
    await settle();
    const small = await thumb();
    square(small, 320, 200);
    assert.ok(small.data[0] < 50, "missing dark background");
    await page.evaluate(() => {
      const stage = window.stage;
      stage.projection();
      stage.manualOrbit();
      stage.ctl.truck(3, 0, false);
    });
    await settle();
    const panned = await camera();
    assert.equal(panned.ortho, false);
    assert.ok(Math.abs(panned.target_mm[0]) > 1, "test camera is panned");
    const portrait = page.waitForEvent("download");
    await save.click();
    const rendered = PNG.sync.read(await readFile(await (await portrait).path()));
    assert.deepEqual([rendered.width, rendered.height], [720, 1000]);
    await thumb();
    assert.deepEqual(await camera(), panned);
    await page.evaluate(() => (window.stage.pieces[0].object.visible = false));
    assert.equal(await page.evaluate(() => window.stage.thumbnail()), undefined);
    await page.evaluate(() => {
      window.stage.pieces[0].object.visible = true;
      window.stage.renderer.forceContextLoss();
    });
    assert.equal(await page.evaluate(() => window.stage.thumbnail()), undefined);
    await save.click();
    await status("Show a model");
    assert.deepEqual(errors, []);
  },
);
