import assert from "node:assert/strict";
import { test } from "node:test";
import { join } from "node:path";
import AxeBuilder from "@axe-core/playwright";
import { visualReview } from "./visual.mjs";

export function testAccessibility(openViewer) {
  for (const colorScheme of ["light", "dark"]) {
    test("accessibility review in " + colorScheme + " mode", { timeout: 175000 }, async (t) => {
      const { page, button, canvas, save, run, errors, external, text, root } = await openViewer(
        t,
        false,
        undefined,
        {
          colorScheme,
        },
      );
      const visuals = visualReview(page, root, colorScheme);
      const failures = [],
        issues = new Set();
      async function inspect(name) {
        await page.evaluate(async () => {
          await document.fonts.ready;
          await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
        });
        if (process.env.CADFORAI_SCREENSHOTS)
          await page.screenshot({
            path: join(process.env.CADFORAI_SCREENSHOTS, "audit-" + colorScheme + "-" + name + ".png"),
          });
        const result = await new AxeBuilder({ page }).analyze();
        await visuals?.scene(name);
        for (const issue of result.violations) {
          for (const node of issue.nodes) {
            const key = [issue.id, ...node.target].join(" ");
            if (issues.has(key)) continue;
            issues.add(key);
            t.diagnostic([name, issue.impact, key, node.failureSummary?.slice(0, 250)].join(" "));
            if (["serious", "critical"].includes(issue.impact)) failures.push(key);
          }
        }
      }
      await text("Watching");
      await inspect("empty");
      save(8);
      await text("8 mm");
      assert.ok(
        await page.evaluate(async () => {
          const loaded = await Promise.all(
            ['14px "Inter Variable"', '13px "Geist Mono Variable"'].map((f) =>
              document.fonts.load(f, "Valve Шарнір"),
            ),
          );
          return loaded.every(
            (matches) => matches.length >= 2 && matches.every((entry) => entry.status === "loaded"),
          );
        }),
      );
      await inspect("model");
      if (visuals) {
        await button("Command palette").click();
        await page.getByRole("combobox", { name: "Find a command" }).fill("Fit");
        await visuals.scene("search");
        await page.keyboard.press("Escape");
        await button("Saved views").click();
        await page.getByLabel("View name").fill("Overview");
        await text("No views saved in this project.");
        await visuals.scene("camera");
        await button("Close saved views").click();
        await button("Orthographic projection").click();
        await visuals.scene("ortho");
        await button("X-ray (X)").click();
        await visuals.scene("xray");
        await button("X-ray (X)").click();
        await button("Section (S)").click();
        const axis = page.getByLabel("Section axis");
        for (const plane of ["x", "y", "z", "box"]) {
          await axis.selectOption(plane);
          await visuals.scene("section-" + plane);
        }
        await button("Close section").click();
        await button("Orthographic projection").click();
        await button("Home view").click();
      }
      await button("Projects").click();
      const projects = page.getByRole("dialog", { name: "Projects" });
      await projects.getByRole("button", { name: "New project", exact: true }).click();
      await inspect("projects");
      await projects.getByRole("button", { name: "Running viewers" }).click();
      await text("This viewer");
      await inspect("viewers");
      await page.keyboard.press("Escape");
      await button("Close projects").click();
      if (!(await button("Connect an AI").isVisible())) await button("Project panel").click();
      await button("Connect an AI").click();
      await page.getByLabel("AI client", { exact: true }).waitFor();
      await inspect("connect");
      await page.setViewportSize({ width: 720, height: 800 });
      assert.ok(await button("Close connection guide").isVisible());
      await button("Close connection guide").click();
      await page.setViewportSize({ width: 1280, height: 780 });
      await button("Keyboard shortcuts").click();
      await inspect("keyboard");
      await button("Close keyboard shortcuts").click();
      await button("Export").click();
      await button("Download STL").waitFor();
      await inspect("export");
      await button("Close dialog").click();
      await button("Slice").click();
      await page.getByLabel("Slicer", { exact: true }).waitFor();
      await inspect("slice");
      await button("Close dialog").click();
      await button("Prepare print bed").click();
      await text("Layout fits");
      await inspect("bed");
      await button("New printer").click();
      await page.getByLabel("Printer name", { exact: true }).fill("Trial");
      await inspect("printer");
      await button("Close printer setup").click();
      await page.keyboard.press("Escape");
      await page.getByRole("dialog", { name: "Print bed" }).waitFor({ state: "hidden" });
      await canvas.click();
      if (visuals) {
        await button("Add a note").waitFor();
        // The signed click can finish before the source measurements arrive.
        // Compare the completed inspector at both widths, including its accessible text.
        await button("Focus foot.top").waitFor();
        await visuals.scene("selection");
        await page.getByRole("navigation").getByRole("button", { name: "Checks", exact: true }).click();
        await visuals.scene("checks");
        await button("Details").click();
        if (!(await button("Delete model foot").isVisible())) await button("Project panel").click();
        await button("Delete model foot").click();
        await visuals.scene("trash");
        await page.keyboard.press("Escape");
      }
      await button("Add a note").click();
      await page.getByLabel("Note text").fill("Check this face.");
      await inspect("note");
      await button("Save note").click();
      await page.getByText("Check this face.", { exact: true }).first().waitFor();
      await visuals?.scene("saved-note");
      const measured = run("measure.distance", "a=foot@v1::foot.top", "b=foot@v1::foot.bottom");
      assert.ok(measured.ok && run("viewer.focus", "result=" + measured.id).ok);
      const card = page.getByRole("region", { name: "AI callout" });
      await card.getByText(measured.id, { exact: true }).waitFor();
      await inspect("callout");
      await card.getByRole("button", { name: "Show", exact: true }).click();
      await card.waitFor({ state: "hidden" });
      await button("Show dimension").waitFor();
      await page.locator(".viewport-distance").waitFor();
      await inspect("dimension");
      save(11);
      await button("Revision previews").click();
      await page.locator(".revision-gallery img").nth(1).waitFor();
      await inspect("revisions");
      await button("Close revision previews").click();
      await page.setViewportSize({ width: 390, height: 780 });
      await page.emulateMedia({ contrast: "more", reducedMotion: "reduce" });
      await inspect("compact");
      assert.deepEqual(errors, []);
      assert.deepEqual(external, []);
      assert.deepEqual(failures, []);
      visuals?.finish(t);
    });
  }
}
