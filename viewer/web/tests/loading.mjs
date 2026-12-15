import assert from "node:assert/strict";
import { test } from "node:test";
import { join } from "node:path";

// Delay delivery of a real engine response so a click can cancel it deterministically.
function hold(t, page, pattern) {
  let release, ready;
  const gate = new Promise((resolve) => {
    release = resolve;
  });
  const held = new Promise((resolve) => {
    ready = resolve;
  });
  t.after(() => release());
  return page
    .route(
      pattern,
      async (route) => {
        const response = await route.fetch();
        ready();
        await gate;
        await route.fulfill({ response }).catch(() => {});
      },
      { times: 1 },
    )
    .then(() => ({ release, held }));
}

export function testLoading(openViewer) {
  test(
    "cancel first display, a live replacement, local import and file output without stale actions",
    { timeout: 115000 },
    async (t) => {
      const { page, button, text, canvas, save, run, errors, external, cwd } = await openViewer(t);
      await text("Watching");
      const first = await hold(t, page, "**/api/v1/view");
      save(8);
      await first.held;
      await page.setViewportSize({ width: 320, height: 540 });
      await page.getByRole("progressbar", { name: "Building local display" }).waitFor();
      assert.ok(await page.locator(".loading").evaluate((el) => el.scrollWidth <= el.clientWidth + 1));
      if (process.env.CADFORAI_SCREENSHOTS)
        await page.screenshot({ path: join(process.env.CADFORAI_SCREENSHOTS, "loading-320.png") });
      await button("Cancel loading").click();
      await text("Loading cancelled.");
      assert.ok(await button("Export").isDisabled());
      await button("Retry").click();
      first.release();
      await page.setViewportSize({ width: 1280, height: 780 });
      await text("8 mm");
      const saved = page.waitForResponse(
        (r) => r.url().endsWith("/selection") && r.request().method() === "PUT",
      );
      await canvas.click();
      assert.ok((await saved).ok());
      assert.equal(run("viewer.selection").data.model, "foot@v1");

      const next = await hold(t, page, "**/api/v1/view");
      save(14);
      await next.held;
      await text("Showing v1 while preparing v2…");
      assert.ok(await button("Export").isDisabled());
      await button("Cancel loading").click();
      await text("Cancelled loading v2. Still showing v1.");
      next.release();
      await text("8 mm");
      assert.equal(await page.getByLabel("Model revision").inputValue(), "1");
      assert.ok(await button("Add a note").isVisible());
      assert.equal(run("viewer.selection").data.model, "foot@v1");
      await button("Retry update").click();
      await text("14 mm");
      assert.equal(await page.getByLabel("Model revision").inputValue(), "2");

      const read = await hold(t, page, "**/api/v1/upload?*");
      assert.ok(run("io.write", "model=foot@v1", "path=older.stl", "sidecar=false").ok);
      const chooser = page.waitForEvent("filechooser");
      await button("Open model").click();
      await (await chooser).setFiles(join(cwd, "older.stl"));
      await read.held;
      await button("Cancel import").click();
      read.release();
      await text("14 mm");
      const output = await hold(t, page, "**/api/v1/export");
      const downloads = [];
      page.on("download", (d) => downloads.push(d.suggestedFilename()));
      await button("Export").click();
      await button("Download STL").click();
      await output.held;
      await text("Cancel to stop this request");
      await button("Cancel").click();
      output.release();
      await button("Export").click();
      await button("Download STL").waitFor();
      await button("Close").click();
      await text("14 mm");
      assert.equal(await page.getByLabel("Model revision").inputValue(), "2");
      assert.deepEqual(downloads, []);
      assert.deepEqual(errors, []);
      assert.deepEqual(external, []);
    },
  );
}
