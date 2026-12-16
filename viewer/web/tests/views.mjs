import assert from "node:assert/strict";
import { test } from "node:test";
import { join } from "node:path";
import { PNG } from "pngjs";

export function testSavedViews(openViewer) {
  test("a dropped view read recovers once and a lost save response never repeats the edit", async (t) => {
    const { page, button, save, run, text, errors, external } = await openViewer(t);
    await text("Watching");
    save(8);
    await text("8 mm");
    const dialog = page.getByRole("dialog", { name: "Saved views" });
    const route = "**/api/v1/views";
    let reads = 0, writes = 0;
    await page.route(route, async (intercept) => {
      if (intercept.request().method() === "GET") {
        if (++reads === 1) return intercept.abort("connectionreset");
        return intercept.continue();
      }
      writes++;
      const result = await intercept.fetch();
      assert.equal(result.status(), 200);
      return intercept.abort("connectionreset");
    });
    await button("Saved views").click();
    await text("No views saved in this project.");
    assert.equal(reads, 2);
    await dialog.getByLabel("View name").fill("Save once");
    await button("Save view").click();
    await dialog.getByRole("alert").filter({ hasText: "Check the current state" }).waitFor();
    await dialog.getByText("Save once", { exact: true }).waitFor();
    assert.equal(writes, 1);
    assert.equal(reads, 3);
    assert.equal(run("viewer.views").data.count, 1);
    await button("Close saved views").click();
    await page.unroute(route);
    let rejected = 0;
    await page.route(route, (intercept) => {
      rejected++;
      return intercept.fulfill({ status: 409, json: { error: { msg: "Refresh required" } } });
    });
    await button("Saved views").click();
    await dialog.getByRole("alert").filter({ hasText: "Refresh required" }).waitFor();
    assert.equal(rejected, 1);
    await button("Close saved views").click();
    assert.deepEqual(errors, []);
    assert.deepEqual(external, []);
  });

  test(
    "saved camera views restore the signed revision, pose, display and zoom with explicit consent",
    { timeout: 155000 },
    async (t) => {
      const { page, button, canvas, save, run, sample, text, errors, external } = await openViewer(t);
      const dialog = page.getByRole("dialog", { name: "Saved views" });
      const hinge = page.getByRole("slider", { name: "hinge", exact: true });
      const capture = async (name, viaKey = false) => {
        if (viaKey) await page.keyboard.press("v");
        else await button("Saved views").click();
        await dialog.getByLabel("View name").fill(name);
        await button("Save view").click();
        await dialog.getByText(name, { exact: true }).waitFor();
      };
      const snapshot = async (label) => {
        if (process.env.CADFORAI_SCREENSHOTS)
          await page.screenshot({ path: join(process.env.CADFORAI_SCREENSHOTS, "view-" + label + ".png") });
      };
      const image = async (label) => {
        await page.mouse.move(3, 3);
        await page.evaluate(
          () => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(() => done()))),
        );
        return PNG.sync.read(
          await canvas.screenshot(
            process.env.CADFORAI_SCREENSHOTS
              ? { path: join(process.env.CADFORAI_SCREENSHOTS, "camera-" + label + ".png") }
              : {},
          ),
        );
      };
      await sample();
      await hinge.press("End");
      await button("wheel").click();
      await page.getByLabel("Explode", { exact: true }).press("ArrowRight");
      await button("Orthographic projection").click();
      await button("Fit model").click();
      await canvas.press("ArrowLeft");
      await button("Section (S)").click();
      await page.getByLabel("Section axis").selectOption("y");
      await page.getByLabel("Section position").press("ArrowRight");
      const before = await image("before");
      await capture("Lid fully open");
      await snapshot("saved");
      const stored = run("viewer.views").data.views.rows[0];
      assert.deepEqual(stored.slice(1, 4), ["Lid fully open", "gearbox@v1", true]);
      const id = stored[0];
      const view = run("viewer.views", "view_id=" + id).data.view;
      assert.equal(view.pose.hinge, 110);
      assert.equal(view.flags.axis, "y");
      assert.equal(view.flags.section, true);
      assert.equal(view.hidden[0], "wheel");
      assert.equal(view.explode, 0.01);
      assert.ok(view.camera.ortho && view.camera.zoom > 0);
      await button("Close saved views").click();
      await button("Close section").click();
      await button("Reset pose").click();
      await button("wheel").click();
      await button("Orthographic projection").click();
      await button("Home view").click();
      assert.equal(await hinge.inputValue(), "65");
      await button("Saved views").click();
      await button("Open view").click();
      await dialog.waitFor({ state: "hidden" });
      await page.locator('input[aria-label="hinge"][value="110"]').waitFor();
      assert.equal(await button("wheel").getAttribute("aria-pressed"), "false");
      assert.equal(await button("Orthographic projection").getAttribute("aria-pressed"), "true");
      assert.equal(await page.getByLabel("Section axis").inputValue(), "y");
      const after = await image("after");
      assert.equal(before.width, after.width);
      assert.equal(before.height, after.height);
      let different = 0;
      for (let i = 0; i < before.data.length; i += 4)
        if (Math.abs(before.data[i] - after.data[i]) > 18) different++;
      assert.ok(different / (before.width * before.height) < 0.016, "restored pixels differ: " + different);
      await snapshot("restored");
      await button("Close section").click();
      save(8);
      await button("foot mesh · 1 version").click();
      await text("8 mm");
      await canvas.click();
      await button("Add a note").waitFor();
      const prior = run("viewer.selection").data;
      assert.equal(prior.model, "foot@v1");
      assert.ok(run("viewer.focus", "view_id=" + id, "text=Return to the recorded position").data.queued);
      await text("Return to the recorded position");
      await text("8 mm");
      await page.locator(".focus-callout").getByRole("button", { name: "Show" }).click();
      await page.locator('input[aria-label="hinge"][value="110"]').waitFor();
      assert.equal(run("viewer.selection").data.model, "foot@v1");
      await canvas.focus();
      await page.keyboard.press("v");
      await dialog.waitFor();
      await button("Delete view Lid fully open").click();
      await button("Confirm removal").click();
      await text("No views saved in this project.");
      assert.equal(run("viewer.views").data.count, 0);
      await button("Close saved views").click();
      assert.deepEqual(errors, []);
      assert.deepEqual(external, []);
    },
  );
  test("focus mode and saved views remain accessible on compact screens", { timeout: 85000 }, async (t) => {
    const { page, button, text, canvas, save, errors, external } = await openViewer(t);
    await text("Watching");
    save(8);
    await text("8 mm");
    const initial = (await canvas.boundingBox()).width;
    await button("Focus mode").click();
    await button("Exit focus mode").waitFor();
    assert.ok(!(await button("Export").isVisible()));
    assert.ok((await canvas.boundingBox()).width > initial);
    await page.keyboard.press("Escape");
    await button("Export").waitFor();
    for (const width of [320, 390, 660, 1280]) {
      await page.setViewportSize({ width, height: width === 320 ? 540 : 720 });
      for (const ctrl of [button("Saved views"), button("Focus mode"), button("Fit model")]) {
        assert.ok(
          await ctrl.evaluate((el) => {
            const rect = el.getBoundingClientRect();
            return (
              rect.width > 0 &&
              el.contains(document.elementFromPoint(rect.x + rect.width / 2, rect.y + rect.height / 2))
            );
          }),
        );
      }
      await button("Saved views").click();
      const dlg = page.getByRole("dialog", { name: "Saved views" });
      await dlg.getByLabel("View name").fill("Compact");
      assert.ok(await dlg.evaluate((el) => el.scrollWidth <= el.clientWidth + 1));
      if (width === 320 && process.env.CADFORAI_SCREENSHOTS)
        await page.screenshot({ path: join(process.env.CADFORAI_SCREENSHOTS, "view-phone.png") });
      await button("Close saved views").click();
      await canvas.focus();
      await page.keyboard.press("z");
      await button("Exit focus mode").click();
    }
    assert.deepEqual(errors, []);
    assert.deepEqual(external, []);
  });
}
