import assert from "node:assert/strict";
import { test } from "node:test";
import { execFileSync } from "node:child_process";
import { appendFileSync, mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

async function capture(page, name) {
  if (process.env.CADFORAI_SCREENSHOTS)
    await page.screenshot({ path: join(process.env.CADFORAI_SCREENSHOTS, "review-" + name + ".png") });
}

// A visible button can still be covered by the cube, another notice or an
// inspector. Check all edges and the actual click target after each resize.
async function reachable(page) {
  await page.evaluate(
    () => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))),
  );
  const issues = await page.locator(".review-notices button:visible").evaluateAll((buttons) => {
    const bad = [];
    for (const button of buttons) {
      const r = button.getBoundingClientRect();
      const clipped =
        r.width < 24 ||
        r.height < 24 ||
        r.top < 0 ||
        r.left < 0 ||
        r.right > innerWidth + 0.5 ||
        r.bottom > innerHeight + 0.5;
      const hidden = [0.15, 0.5, 0.85].some(
        (x) => !button.contains(document.elementFromPoint(r.left + x * r.width, r.top + r.height / 2)),
      );
      if (clipped || hidden)
        bad.push([button.getAttribute("aria-label") || button.textContent, r.toJSON(), clipped, hidden]);
    }
    return bad;
  });
  assert.deepEqual(issues, []);
}

export function testLiveReview(openViewer) {
  test(
    "a real MCP client edits only the face picked on screen and answers the matching note",
    { timeout: 202000 },
    async (t) => {
      const { page, root, cli, opts, button, canvas, run, text, external, errors } = await openViewer(t);
      const second = join(root, "Another project");
      mkdirSync(second);
      const other = { ...opts, cwd: second, env: { ...opts.env, CADFORAI_WORKSPACE: second } };
      const invoke = (program, args, config) =>
        JSON.parse(execFileSync(program, args, { ...config, encoding: "utf8", timeout: 85000 }));
      const model = ["part.primitive", "shape=box", "size_mm=[22,18,8]", "feature=foundation", "save_as=pad"];
      const python = join(dirname(cli), process.platform === "win32" ? "python.exe" : "python");
      const agent = (scenario, config = opts) =>
        invoke(
          python,
          ["-I", "-X", "utf8", fileURLToPath(new URL("./selected_face.py", import.meta.url)), cli, scenario],
          config,
        );
      await text("Watching");
      const original = invoke(cli, model, other);
      assert.equal(original.models.out, "pad@v1");
      assert.equal(run(...model).models.out, "pad@v1");
      await text("8 mm");
      let reloads = 0;
      page.on("load", () => reloads++);
      await page.locator('.vc-cell[data-key="0,0,1"]:visible').first().click();
      await canvas.click();
      await button("Add a note").click();
      await page.getByLabel("Note text").fill("Raise this face outward by 0.2 mm and check the new volume.");
      await button("Save note").click();
      await button("Reply").waitFor();
      await capture(page, "human-pick");
      assert.equal(agent("other", other).result, "no selection");
      const result = agent("edit");
      assert.equal(result.picked, "pad@v1::foundation.top");
      assert.equal(result.model, "pad@v2");
      assert.equal(result.reply, "pad@v2 is 8.2 mm high. Volume 3247.2 mm³. One closed body.");
      await text(result.reply);
      await page.waitForFunction(
        () => document.querySelector('select[aria-label="Model revision"]')?.value === "2",
      );
      await capture(page, "mcp-reply");
      assert.equal(agent("stale").result, "stale revision");
      await button("Details").click();
      await text("8.2 mm");
      assert.equal(run("measure.summary", "model=pad@v1").data.volume_mm3, 3168);
      assert.equal(run("measure.summary", "model=pad").data.volume_mm3, 3247.2);
      assert.equal(invoke(cli, ["measure.summary", "model=pad"], other).data.volume_mm3, 3168);
      assert.equal(invoke(cli, ["model.history", "model=pad"], other).data.versions.rows.length, 1);
      assert.equal(reloads, 0);
      assert.deepEqual(errors, []);
      assert.deepEqual(external, []);
    },
  );

  test(
    "new saves can be added as pinned references without switching models or losing a note",
    { timeout: 125000 },
    async (t) => {
      const { page, save, text, run, button, canvas, errors, external } = await openViewer(t);
      await text("Watching");
      save(8);
      await text("8 mm");
      await canvas.click();
      await button("Add a note").click();
      const draft = page.getByLabel("Note text");
      await draft.fill("Keep the pending note on foot v1");
      const saveOther = (name, x) =>
        assert.equal(
          run("model.transform", "model=foot@v1", "translate_mm=[" + x + ",0,0]", "save_as=" + name).ok,
          true,
        );
      saveOther("matching_lid", 34);
      const add = button("Add to view");
      await add.waitFor();
      await reachable(page);
      await capture(page, "add");
      const primary = page.locator('.model-row .chosen[title="foot"]');
      await primary.waitFor();
      await page.locator('.model-row [title="matching_lid"] .unseen-revision').waitFor();
      const saved = button("matching lid mesh · 1 version");
      assert.equal(await saved.getAttribute("aria-description"), "New · v1");
      let asked = false;
      page.once("dialog", async (dialog) => {
        asked = true;
        await dialog.dismiss();
      });
      await page.locator(".change-notice").getByRole("button", { name: "Show", exact: true }).click();
      assert.equal(asked, true);
      assert.equal(await draft.inputValue(), "Keep the pending note on foot v1");
      await add.click();
      const layers = page.locator(".reference-layers");
      await layers.locator("summary").filter({ hasText: "Reference models (1)" }).click();
      await button("Hide matching_lid@v1").waitFor();
      await page.locator('.model-row [title="matching_lid"] .unseen-revision').waitFor({ state: "detached" });
      assert.equal(await saved.getAttribute("aria-description"), null);
      assert.equal(await draft.inputValue(), "Keep the pending note on foot v1");
      assert.equal(await primary.count(), 1);
      saveOther("matching_lid", 60);
      await page.locator(".change-notice").getByText("Updated · matching_lid v2", { exact: true }).waitFor();
      await button("Dismiss update").click();
      const mark = page.locator('.model-row [title="matching_lid"] .unseen-revision');
      assert.equal(await mark.innerText(), "Updated");
      assert.equal(
        await button("matching lid mesh · 2 versions").getAttribute("aria-description"),
        "Updated · v2",
      );
      await button("Hide matching_lid@v1").click();
      await button("Show matching_lid@v1").click();
      await capture(page, "reference");
      await button("Remove matching_lid@v1").click();
      assert.equal(await draft.inputValue(), "Keep the pending note on foot v1");
      await draft.fill("");
      await page.locator('.model-row [title="matching_lid"]').click();
      await page.waitForFunction(
        () => document.querySelector('select[aria-label="Model revision"]')?.value === "2",
      );
      await mark.waitFor({ state: "detached" });
      await button("Close inspector").click();
      await button("Close project").click();
      saveOther("large_replacement_frame_for_the_mounting_plate", 80);
      await add.waitFor();
      await add.focus();
      // Exercise the real ten-second notice lifetime while using the keyboard.
      await page.waitForTimeout(10400);
      assert.equal(await add.evaluate((el) => document.activeElement === el), true);
      for (const width of [320, 390, 720, 1280]) {
        await page.setViewportSize({ width, height: width === 320 ? 540 : 780 });
        await reachable(page);
        const label = page.locator(".notice-revision");
        assert.match(await label.textContent(), / v1$/);
        assert.ok(await label.evaluate((el) => el.scrollWidth <= el.clientWidth + 1));
        await capture(page, "notice-" + width);
      }
      await page.locator(".change-notice").getByRole("button", { name: "Show", exact: true }).click();
      await button("Project panel").click();
      await page
        .locator('.model-row .chosen[title="large_replacement_frame_for_the_mounting_plate"]')
        .waitFor();
      assert.deepEqual(errors, []);
      assert.deepEqual(external, []);
    },
  );

  test(
    "offscreen panning and a moved live revision offer recovery in both projections",
    { timeout: 110000 },
    async (t) => {
      const { page, save, text, run, button, canvas, errors, external } = await openViewer(t);
      await text("Watching");
      save(8);
      await text("8 mm");
      await button("Close inspector").click();
      await button("Close project").click();
      const fit = button("Bring model into view");
      const pan = async (distance) => {
        const r = await canvas.boundingBox();
        const x = r.x + r.width * 0.5,
          y = r.y + r.height * 0.5;
        await page.mouse.move(x - distance / 2, y);
        await page.mouse.down({ button: "right" });
        await page.mouse.move(x + distance / 2, y, { steps: 10 });
        await page.mouse.up({ button: "right" });
      };
      for (const mode of ["perspective", "orthographic"]) {
        if (mode === "orthographic") await button("Orthographic projection").click();
        assert.equal(await fit.count(), 0);
        await pan(860);
        await pan(860);
        await fit.waitFor();
        await reachable(page);
        await capture(page, "outside-" + mode);
        await fit.click();
        await fit.waitFor({ state: "detached" });
        assert.equal(await canvas.evaluate((el) => document.activeElement === el), true);
      }
      // A slight pan marks the camera as manually chosen. Keep that view when
      // the new revision arrives hundreds of millimetres away.
      await pan(24);
      assert.equal(
        run("model.transform", "model=foot@v1", "translate_mm=[500,0,0]", "save_as=foot").ok,
        true,
      );
      await fit.waitFor();
      await page.locator(".live-diff").waitFor();
      await reachable(page);
      await capture(page, "live-moved");
      await page.setViewportSize({ width: 320, height: 540 });
      await reachable(page);
      await capture(page, "live-moved-small");
      await page.setViewportSize({ width: 1280, height: 780 });
      await fit.focus();
      await page.keyboard.press("Enter");
      await fit.waitFor({ state: "detached" });
      await canvas.click();
      await button("Add a note").waitFor();
      assert.deepEqual(errors, []);
      assert.deepEqual(external, []);
    },
  );

  test(
    "an agent activity indicator ends on disconnect and stays quiet for local viewer calls",
    { timeout: 60000 },
    async (t) => {
      const { page, save, text, button, cwd, external, errors } = await openViewer(t);
      await text("Watching");
      save(8);
      await text("8 mm");
      // Deterministic reports in the disposable workspace, observed over the
      // actual event stream. No heartbeat will ever arrive for this test actor.
      const event = (ev, via, call, extra = {}) =>
        appendFileSync(
          join(cwd, ".cadforai", "events.jsonl"),
          JSON.stringify({
            ev,
            by: { pid: 2147483646, via, client: "Test agent" },
            t: Date.now() / 1000,
            op: "part.fillet",
            call,
            ...extra,
          }) + "\n",
        );
      const active = page.locator(".activity-button.agent-working");
      event("start", "viewer", "local-1");
      await page.locator(".activity-button.working").waitFor();
      assert.equal(await active.count(), 0);
      event("end", "viewer", "local-1", { ok: true });
      event("start", "mcp", "gone-1");
      await active.waitFor();
      assert.match(await active.getAttribute("aria-label"), /Test agent · Rounding edges/);
      assert.equal(await active.locator("svg").evaluate((el) => getComputedStyle(el).animationName), "none");
      await page.emulateMedia({ reducedMotion: "no-preference" });
      assert.equal(
        await active.locator("svg").evaluate((el) => getComputedStyle(el).animationName),
        "agent-pulse",
      );
      await capture(page, "working");
      await active.waitFor({ state: "detached", timeout: 14000 });
      await page.locator(".activity-button").click();
      await text("Test agent stopped before the operation finished");
      await button("Close activity").click();
      assert.deepEqual(errors, []);
      assert.deepEqual(external, []);
    },
  );
}
