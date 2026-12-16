import assert from "node:assert/strict";
import { test } from "node:test";
import { join } from "node:path";
import { PNG } from "pngjs";
import AxeBuilder from "@axe-core/playwright";

async function capture(page, name) {
  if (process.env.CADFORAI_SCREENSHOTS)
    await page.screenshot({ path: join(process.env.CADFORAI_SCREENSHOTS, "look-" + name + ".png") });
}

// A browser can add a solid text backplate even when the reported CSS
// foreground and background have good contrast. Check the glyph area itself.
async function legible(page, label) {
  const clip = await label.evaluate((el) => {
    const range = document.createRange();
    range.selectNodeContents(el);
    const { x, y, width, height } = range.getBoundingClientRect();
    return { x, y, width, height };
  });
  const frame = PNG.sync.read(await page.screenshot({ clip }));
  const buckets = new Uint32Array(256);
  for (let i = 0; i < frame.data.length; i += 4) {
    const y = 0.2126 * frame.data[i] + 0.7152 * frame.data[i + 1] + 0.0722 * frame.data[i + 2];
    buckets[Math.round(y)]++;
  }
  const total = frame.width * frame.height;
  const dark = buckets.slice(0, 100).reduce((a, b) => a + b, 0) / total;
  const light = buckets.slice(180).reduce((a, b) => a + b, 0) / total;
  assert.ok(
    dark > 0.025 && light > 0.025,
    "forced-colour glyphs disappeared: " + JSON.stringify({ dark, light }),
  );
}

export function testAppearance(openViewer) {
  test(
    "signed views restore surface lighting and agent offers require Show",
    { timeout: 140000 },
    async (t) => {
      const { page, button, canvas, run, text, external, errors } = await openViewer(t);
      await text("Watching");
      const solid = run(
        "mesh.primitive",
        "shape=torus",
        "r_mm=15",
        "minor_r_mm=5",
        "segments=144",
        "feature=ring",
        "save_as=ring",
      );
      assert.ok(solid.ok);
      const look = page.getByLabel("Surface appearance", { exact: true });
      await look.waitFor();
      await button("Grid (G)").click();
      const ambient = page.getByRole("checkbox", { name: "Ambient occlusion", exact: true });
      await ambient.check();
      await look.selectOption("studio");
      await capture(page, "torus-studio");
      await look.selectOption("zebra");
      const angle = page.getByRole("slider", { name: "Light angle", exact: true });
      const stripes = page.getByRole("slider", { name: "Stripe density", exact: true });
      await angle.press("Home");
      await stripes.press("ArrowRight");
      await capture(page, "torus-zebra");
      await button("Saved views").click();
      const dialog = page.getByRole("dialog", { name: "Saved views" });
      await dialog.getByLabel("View name").fill("Surface continuity");
      await button("Save view").click();
      await dialog.getByText("Surface continuity", { exact: true }).waitFor();
      await dialog.locator("form").getByText(/Zebra stripes.*Ambient occlusion/).waitFor();
      await dialog.getByRole("article").getByText(/ring · v1 .*Zebra stripes.*Ambient occlusion/).waitFor();
      const id = run("viewer.views").data.views.rows[0][0];
      const record = run("viewer.views", "view_id=" + id, "--detail", "full").data.view;
      assert.deepEqual(record.appearance, { mode: "zebra", angle: -180, stripes: 9, ambient: true });
      await button("Close saved views").click();
      await button("Reset appearance").click();
      await ambient.uncheck();
      await button("Saved views").click();
      await button("Open view").click();
      const verify = async () => {
        await stripes.waitFor();
        assert.equal(await look.inputValue(), "zebra");
        assert.equal(await angle.inputValue(), "-180");
        assert.equal(await stripes.inputValue(), "9");
        assert.ok(await ambient.isChecked());
      };
      await verify();
      await button("Reset appearance").click();
      await ambient.uncheck();
      await look.selectOption("studio");
      await button("Fit model to top view").click();
      const top = button("Fit model to top view");
      const direction = () => top.evaluate((el) => getComputedStyle(el.closest(".vc-face")).transform);
      await page.getByRole("checkbox", { name: "Follow AI camera" }).check();
      const prior = await direction();
      const notice = "Review these highlights";
      assert.ok(run("viewer.focus", "view_id=" + id, "text=" + notice).data.queued);
      await text(notice);
      await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))));
      assert.notEqual(await direction(), prior, "opt-in follow should restore the saved camera");
      assert.equal(await look.inputValue(), "studio");
      assert.ok(!(await ambient.isChecked()));
      await page.locator(".focus-callout").getByRole("button", { name: "Show" }).click();
      await verify();
      await canvas.press("ArrowRight");
      await capture(page, "torus-replayed");
      await button("Reset appearance").click();
      assert.equal(await look.inputValue(), "cad");
      assert.deepEqual(errors, []);
      assert.deepEqual(external, []);
    },
  );

  test(
    "six face clicks per projection agree with the signed pick, CAD face and actual changed pixels",
    { timeout: 175000 },
    async (t) => {
      const { page, button, canvas, save, run, text, external, errors } = await openViewer(t);
      await text("Watching");
      save(8);
      await text("8 mm");
      const table = run("model.faces", "model=foot@v1", "--detail", "full").data.faces;
      const faces = table.rows.map((row) => Object.fromEntries(table.cols.map((name, i) => [name, row[i]])));
      assert.equal(faces.length, 6);
      const directions = {
        Front: [0, -1, 0],
        Right: [1, 0, 0],
        Top: [0, 0, 1],
        Back: [0, 1, 0],
        Left: [-1, 0, 0],
        Bottom: [0, 0, -1],
      };
      const look = page.getByLabel("Surface appearance", { exact: true });
      const frame = async () => {
        await page.mouse.move(2, 2);
        await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))));
        const snapshot = PNG.sync.read(
          await canvas.screenshot({ style: ".stage > :not(canvas){opacity:0!important}" }),
        );
        const i = 4 * (Math.floor(snapshot.height / 2) * snapshot.width + Math.floor(snapshot.width / 2));
        return Array.from(snapshot.data.subarray(i, i + 3));
      };
      for (const projection of ["perspective", "orthographic"]) {
        if (projection === "orthographic") await button("Orthographic projection").click();
        const names = new Set();
        for (const [label, direction] of Object.entries(directions)) {
          const face = faces.find((f) => f.dir.every((n, i) => n === direction[i]));
          assert.ok(face, label);
          await look.selectOption(["cad", "studio", "zebra"][names.size % 3]);
          await button("Keyboard shortcuts").click();
          await page.getByLabel("Model orientation").selectOption({ label });
          await button("Fit view").click();
          await page.waitForFunction(
            (key) =>
              [...document.querySelectorAll(".vc-cell.center")].some(
                (el) => el.dataset.key === key && getComputedStyle(el).visibility === "visible",
              ),
            direction.join(","),
          );
          const previous = await frame();
          const saved = page.waitForResponse(
            (r) => r.url().endsWith("/api/v1/selection") && r.request().method() === "PUT",
          );
          await canvas.click();
          assert.ok((await saved).ok());
          const current = await frame();
          const pick = run("viewer.selection", "--detail", "full").data;
          assert.ok(pick.active && pick.latest && pick.verified);
          const item = Object.fromEntries(pick.items.cols.map((key, i) => [key, pick.items.rows[0][i]]));
          assert.equal(item.ref, "foot@v1::" + face.ref, projection + " " + label);
          assert.equal(item.type, "plane");
          assert.equal(item.area_mm2, face.area_mm2);
          for (let i = 0; i < 3; i++)
            assert.ok(
              Math.abs(item.at_mm[i] - face.centroid_mm[i]) < 0.15,
              JSON.stringify({ label, projection, item, face }),
            );
          assert.ok(
            Math.max(...previous.map((n, i) => Math.abs(n - current[i]))) > 8,
            JSON.stringify({ label, projection, previous, current }),
          );
          names.add(item.ref);
        }
        assert.equal(names.size, 6);
      }
      await button("X-ray (X)").click();
      await canvas.press("1");
      await frame();
      const update = page.waitForResponse(
        (r) => r.url().endsWith("/api/v1/selection") && r.request().method() === "PUT",
      );
      await canvas.click();
      assert.ok((await update).ok());
      assert.equal(run("viewer.selection").data.items.rows[0][1], "foot@v1::foot.side[-y]");
      assert.deepEqual(errors, []);
      assert.deepEqual(external, []);
    },
  );

  test(
    "studio and zebra lighting follow normals, keep the same picks and restore CAD colours",
    { timeout: 140000 },
    async (t) => {
      const { page, canvas, button, text, run, errors, external } = await openViewer(t);
      const shaders = [];
      page.on("console", (m) => {
        if (m.type() === "error" && /WebGL|shader/i.test(m.text())) shaders.push(m.text().slice(0, 400));
      });
      await text("Watching");
      const save = (r) =>
        run("mesh.primitive", "shape=sphere", "r_mm=" + r, "segments=128", "feature=round", "save_as=sphere");
      assert.ok(save(14).ok);
      const look = page.getByLabel("Surface appearance", { exact: true });
      await look.waitFor();
      assert.equal(await look.inputValue(), "cad");
      await button("Grid (G)").click();
      await button("Edges (E)").click();
      let transfers = 0;
      page.on("request", (r) => {
        if (r.url().includes("/api/v1/blob/")) transfers++;
      });
      const frame = async (name) => {
        await page.mouse.move(2, 2);
        await page.evaluate(
          () => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))),
        );
        await capture(page, name);
        return PNG.sync.read(
          await canvas.screenshot({ style: ".stage > :not(canvas){opacity:0!important}" }),
        );
      };
      const delta = (a, b) => {
        assert.equal(a.width, b.width);
        assert.equal(a.height, b.height);
        let changed = 0;
        for (let i = 0; i < a.data.length; i += 4)
          if (
            Math.max(
              Math.abs(a.data[i] - b.data[i]),
              Math.abs(a.data[i + 1] - b.data[i + 1]),
              Math.abs(a.data[i + 2] - b.data[i + 2]),
            ) > 18
          )
            changed++;
        return changed;
      };
      const bands = (img) => {
        let dark = 0,
          transitions = 0;
        for (let y = 0; y < img.height; y++) {
          let last = false;
          for (let x = 0; x < img.width; x++) {
            const i = 4 * (y * img.width + x);
            const isDark = img.data[i] < 78 && img.data[i + 1] < 92;
            if (isDark) dark++;
            if (isDark !== last) transitions++;
            last = isDark;
          }
        }
        return { dark, transitions };
      };
      const base = await frame("cad");
      await look.selectOption("studio");
      const first = await frame("studio");
      assert.ok(delta(base, first) > 12000, "studio light should change the curved surface");
      const angle = page.getByRole("slider", { name: "Light angle", exact: true });
      await angle.press("End");
      assert.equal(await angle.inputValue(), "180");
      const turned = await frame("studio-turned");
      assert.ok(delta(first, turned) > 12000, "rotating lights should move highlights");
      await look.selectOption("zebra");
      const stripes = page.getByRole("slider", { name: "Stripe density", exact: true });
      await stripes.press("Home");
      const wide = await frame("zebra-wide");
      await stripes.press("End");
      const dense = await frame("zebra-fine");
      const a = bands(wide),
        b = bands(dense);
      t.diagnostic(JSON.stringify({ wide: a, dense: b }));
      assert.ok(a.dark > 10000 && b.dark > 10000 && b.transitions > 3 * a.transitions);
      assert.deepEqual(shaders, []);
      await button("X-ray (X)").click();
      await text("Turn off X-ray to see the surface lighting.");
      const xray = await frame("xray");
      assert.ok(bands(xray).dark < b.dark / 5, "X-ray must suspend stripes");
      await button("X-ray (X)").click();
      assert.ok(delta(dense, await frame("zebra-return")) < 100);
      await button("Reset appearance").click();
      assert.equal(await look.inputValue(), "cad");
      assert.ok(
        delta(base, await frame("reset")) < 100,
        "reset must restore the exact original camera and material",
      );
      await canvas.click();
      await button("Add a note").waitFor();
      const pick = run("viewer.selection").data;
      assert.ok(pick.verified && pick.active);
      const command = async (name) => {
        await page.keyboard.press("Control+k");
        await page.getByLabel("Find a command").fill(name);
        await page.keyboard.press("Enter");
      };
      await command("Zebra stripes");
      assert.equal(await look.inputValue(), "zebra");
      const chosen = await frame("selected");
      assert.ok(delta(base, chosen) > 15000, "the selected surface is still inspectable");
      assert.deepEqual(run("viewer.selection").data.items, pick.items);
      assert.equal(transfers, 0, "appearance must reuse the loaded geometry");
      await button("Section (S)").click();
      await capture(page, "zebra-cut");
      await button("Close section").click();
      await button("Orthographic projection").click();
      await command("Studio lighting");
      await look.scrollIntoViewIfNeeded();
      assert.equal(await look.inputValue(), "studio");
      await button("Dark theme").click();
      await look.selectOption("zebra");
      const audit = await new AxeBuilder({ page }).analyze();
      assert.deepEqual(
        audit.violations.filter((v) => ["serious", "critical"].includes(v.impact)).map((v) => v.id),
        [],
      );
      for (const width of [320, 390, 660, 1280]) {
        await page.setViewportSize({ width, height: width === 320 ? 540 : 780 });
        await look.scrollIntoViewIfNeeded();
        for (const field of [look, angle, stripes]) {
          await field.scrollIntoViewIfNeeded();
          assert.ok(
            await field.evaluate((el) => {
              const rect = el.getBoundingClientRect();
              return (
                rect.width >= 24 &&
                rect.height >= 24 &&
                rect.x >= 0 &&
                rect.right <= innerWidth &&
                el.contains(document.elementFromPoint(rect.x + rect.width / 2, rect.y + rect.height / 2))
              );
            }),
          );
        }
        await capture(page, "dark-" + width);
      }
      await button("Light theme").click();
      if (await button("Close project").isVisible()) await button("Close project").click();
      assert.ok(save(17).ok);
      await page.waitForFunction(
        () => document.querySelector('select[aria-label="Model revision"]')?.value === "2",
      );
      await look.waitFor();
      assert.equal(await look.inputValue(), "zebra");
      assert.equal(run("viewer.selection").data.latest, false);
      await button("Reset appearance").click();
      assert.equal(await angle.count(), 0);
      assert.deepEqual(shaders, []);
      assert.deepEqual(errors, []);
      assert.deepEqual(external, []);
    },
  );

  test(
    "forced colours preserve button states, keyboard focus and the view cube",
    { timeout: 99000 },
    async (t) => {
      const { page, save, text, button, canvas, errors, external } = await openViewer(t, false, undefined, {
        forcedColors: "active",
        contrast: "more",
      });
      await text("Watching");
      save(8);
      await text("8 mm");
      assert.ok(await page.evaluate(() => matchMedia("(forced-colors: active)").matches));
      const grid = button("Grid (G)");
      const appearance = async (el) =>
        el.evaluate((n) => {
          const s = getComputedStyle(n);
          return [s.color, s.backgroundColor, s.outlineStyle, s.outlineWidth, s.borderWidth, s.borderStyle];
        });
      const on = await appearance(grid);
      await canvas.focus();
      await page.keyboard.press("g");
      const off = await appearance(grid);
      await page.keyboard.press("g");
      const focus = await appearance(canvas);
      const cube = await appearance(page.locator(".vc-face:visible").first());
      t.diagnostic(JSON.stringify({ on, off, focus, cube }));
      await capture(page, "forced-wide");
      const details = page.getByRole("navigation").getByRole("button", { name: "Details", exact: true });
      const chosen = page.locator(".model-row .chosen b");
      const revision = page.locator(".model-row .chosen small");
      await legible(page, details);
      await legible(page, chosen);
      await legible(page, revision);
      await page.emulateMedia({ colorScheme: "dark", forcedColors: "active", contrast: "more" });
      await capture(page, "forced-dark");
      await legible(page, details);
      await legible(page, chosen);
      await legible(page, revision);
      for (const width of [320, 390, 660]) {
        await page.setViewportSize({ width, height: width === 320 ? 540 : 720 });
        if (await button("Close inspector").isVisible()) await button("Close inspector").click();
        await canvas.focus();
        await page.keyboard.press("?");
        const list = page.getByLabel("Model orientation");
        assert.equal(await list.locator("option").count(), 26);
        await list.selectOption({ index: 4 });
        await capture(page, "forced-keys-" + width);
        await page.keyboard.press("Escape");
        await capture(page, "forced-model-" + width);
      }
      assert.notDeepEqual(on, off, "selected tools must look different on the system palette");
      assert.notEqual(focus[2], "none", "canvas keyboard focus needs a visible outline");
      assert.ok(cube[2] !== "none" || cube[5] !== "none", "cube faces need a visible edge");
      assert.deepEqual(errors, []);
      assert.deepEqual(external, []);
    },
  );
}
