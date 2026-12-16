import assert from "node:assert/strict";
import { test } from "node:test";
import { mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";

export function testBackgroundJobs(openViewer) {
  test(
    "background progress updates and a real CLI result stay visible in Activity",
    { timeout: 97000 },
    async (t) => {
      const { cwd, run, errors, external, button, page, text, save, canvas } = await openViewer(t);
      await text("Watching");
      save(8);
      await text("8 mm");
      await canvas.click();
      await button("Add a note").click();
      const draft = page.getByLabel("Note text");
      await draft.fill("Keep while jobs change");

      // A controlled report keeps intermediate states on screen long enough for accessible control tests.
      const folder = join(cwd, ".cadforai", "jobs", "j-a22b1c05");
      mkdirSync(folder, { recursive: true });
      const report = (state, progress, extra = {}) =>
        writeFileSync(
          join(folder, "status.json"),
          JSON.stringify({
            id: "j:a22b1c05",
            op: "measure.thickness",
            state,
            progress,
            updated: Date.now() / 1000,
            current: "private parameters",
            ...extra,
          }),
        );
      report("queued", 0);
      const activity = page.getByRole("button", { name: /^Workspace activity/ });
      await page.locator(".activity-button").filter({ hasText: "Queued" }).waitFor();
      assert.match(await activity.getAttribute("aria-label"), /Queued/);
      await activity.click();
      const dialog = page.getByRole("dialog", { name: "Workspace activity" });
      const jobs = dialog.getByRole("region", { name: "Recent background jobs" });
      const bar = jobs.getByRole("progressbar", { name: "Progress of j:a22b1c05" });
      await bar.waitFor();
      assert.equal(await bar.getAttribute("value"), null);
      report("running", 0.38);
      await jobs.getByText("Running · 38%").waitFor();
      assert.equal(await bar.getAttribute("value"), "0.38");
      await page.evaluate(() => {
        Object.defineProperty(navigator, "clipboard", {
          configurable: true,
          value: {
            writeText: async (value) => {
              window.copiedJob = value;
            },
          },
        });
      });
      for (const width of [320, 390, 1280]) {
        await page.setViewportSize({ width, height: width === 320 ? 540 : 780 });
        const copy = button("Copy job ID j:a22b1c05");
        await copy.click();
        assert.equal(await page.evaluate(() => window.copiedJob), "j:a22b1c05");
        assert.ok(await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth + 1));
        if (process.env.CADFORAI_SCREENSHOTS)
          await page.screenshot({ path: join(process.env.CADFORAI_SCREENSHOTS, "job-" + width + ".png") });
      }
      report("cancelled", 0.38, { error: { code: "E_CANCELLED", msg: "private details" } });
      await bar.waitFor({ state: "hidden" });
      await jobs.getByText("Cancelled", { exact: true }).waitFor();
      await jobs.getByText(/E_CANCELLED/).waitFor();
      assert.doesNotMatch(await jobs.innerText(), /private/);
      await button("Close activity").click();
      assert.equal(await draft.inputValue(), "Keep while jobs change");

      // Real detached runner, command and result. The automatic job refresh also works after a reload.
      const launched = run("measure.summary", "model=fixture:cube", "--job");
      assert.match(launched.job, /^j:[a-f0-9]+$/);
      const complete = run("job", "wait", launched.job, "--timeout", "45");
      assert.equal(complete.data.volume_mm3, 1000);
      await activity.click();
      await button("Copy result ID " + complete.id).click();
      assert.equal(await page.evaluate(() => window.copiedJob), complete.id);
      await jobs.getByText("Finished", { exact: true }).waitFor();
      await button("Close activity").click();
      assert.equal(await draft.inputValue(), "Keep while jobs change");
      await draft.fill("");
      await page.reload();
      await text("Watching");
      await activity.click();
      await button("Copy job ID " + launched.job).waitFor();
      await button("Copy result ID " + complete.id).waitFor();
      await button("Close activity").click();
      assert.deepEqual(errors, []);
      assert.deepEqual(external, []);
    },
  );
}
