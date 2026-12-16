// Optional, explicitly named local references. Do not copy test-output folders into a release.
import assert from "node:assert/strict";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { PNG } from "pngjs";

export function visualReview(page, root, theme) {
  const mode = process.env.CADFORAI_VISUAL;
  if (!mode) return;
  assert.ok(mode === "record" || mode === "compare", "Select record or compare");
  const name = process.env.CADFORAI_VISUAL_SET || "local";
  assert.match(name, /^[a-zA-Z0-9][a-zA-Z0-9_-]{0,62}$/);
  const base = resolve("../../dist/visual", name, theme);
  if (mode === "record") mkdirSync(base, { recursive: true });
  const failures = [];
  let count = 0;
  async function scene(label) {
    const original = page.viewportSize();
    for (const [width, height] of [
      [1280, 720],
      [720, 800],
    ]) {
      const id = label + "-" + width;
      await page.setViewportSize({ width, height });
      await page.mouse.move(2, 2);
      await page.evaluate(async () => {
        await document.fonts.ready;
        await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
      });
      // Allow the stationary contact pass to finish after a resize. The real browser
      // still has its ordinary camera, drawing and accessibility paths.
      await page.waitForTimeout(230);
      const image = await page.screenshot({
        animations: "disabled",
        caret: "hide",
        style:
          ".projects-path, #project-location bdi, .browser .path, .session-body small, .connect-client bdi, .connect-client textarea, .focus-result { visibility:hidden !important; }",
      });
      const ui = (await page.locator("body").ariaSnapshot())
        .replaceAll(root.replaceAll("\\", "/"), "<test-root>")
        .replaceAll(root.replaceAll("\\", "\\\\"), "<test-root>")
        .replaceAll(root, "<test-root>")
        .replace(/cad-web-[A-Za-z0-9]{6}/g, "cad-web-temp")
        .replace(/\br:[a-f0-9]{8,64}\b/g, "r:<result-id>")
        .replace(/\b[a-f0-9]{16,64}\b/g, "<id>")
        .replace(/0\.1\.0\.dev[\w.+-]+/g, "<version>")
        .replace(/\d+(\.\d+)?\s*ms\b/g, "<ms>");
      const file = join(base, id);
      if (mode === "record") {
        writeFileSync(file + ".png", image, { flag: "wx" });
        writeFileSync(file + ".aria.txt", ui, { flag: "wx" });
      } else {
        const expected = PNG.sync.read(readFileSync(file + ".png"));
        const actual = PNG.sync.read(image);
        assert.equal(actual.width, expected.width);
        assert.equal(actual.height, expected.height);
        let pixels = 0;
        for (let i = 0; i < actual.data.length; i += 4) {
          if ([0, 1, 2, 3].some((j) => Math.abs(actual.data[i + j] - expected.data[i + j]) > 51)) pixels++;
        }
        const ratio = pixels / (actual.width * actual.height);
        const accessibility = readFileSync(file + ".aria.txt", "utf8") !== ui;
        if (ratio > 0.002 || accessibility) {
          failures.push({ id, pixels, ratio, accessibility });
          const out = process.env.CADFORAI_SCREENSHOTS;
          if (out) {
            writeFileSync(join(out, theme + "-" + id + ".actual.png"), image);
            writeFileSync(join(out, theme + "-" + id + ".actual.aria.txt"), ui);
          }
        }
      }
      count++;
    }
    await page.setViewportSize(original);
  }
  return {
    scene,
    finish(t) {
      t.diagnostic(mode + " " + count + " local screenshot and accessibility tree pairs");
      assert.ok(count >= 24);
      assert.deepEqual(failures, []);
    },
  };
}
