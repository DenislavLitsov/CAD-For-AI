import assert from "node:assert/strict";
import { join } from "node:path";
import { test } from "node:test";

export function testAccessories(openViewer) {
  test(
    "generated hinged box moves in the viewer and the flat print opens on the bed",
    { timeout: 150000 },
    async (t) => {
      const { page, run, text, button, canvas, errors, external } =
        await openViewer(t);
      const capture = async (name) => {
        if (process.env.CADFORAI_SCREENSHOTS)
          await page.screenshot({
            path: join(
              process.env.CADFORAI_SCREENSHOTS,
              "clamshell-" + name + ".png",
            ),
          });
      };
      await text("Watching");
      const made = run(
        "gen.hinge_box",
        "inner_mm=[50,30,20]",
        "save_as=clamshell",
        "feature=case",
      );
      assert.ok(made.ok);
      assert.equal(made.models.assembly, "clamshell-assembly@v1");
      const tree = page.getByRole("complementary", {
        name: "Project contents",
      });
      const rows = tree.locator(".model-row .row");
      try {
        await rows.filter({ hasText: /clamshell[ -]assembly\s*asm/i }).click();
        const joint = page.getByRole("slider", {
          name: "lid_open",
          exact: true,
        });
        await joint.waitFor();
        assert.equal(await tree.locator(".model-row .row:visible").count(), 4);
        const construction = tree.locator(".construction-steps");
        assert.equal(await construction.evaluate((el) => el.open), false);
        assert.equal(await joint.inputValue(), "0");
        await button("Fit model").click();
        await page.waitForTimeout(500);
        const first = await canvas.screenshot();
        await capture("closed");
        await joint.press("End");
        assert.equal(await joint.inputValue(), "180");
        await button("Fit model").click();
        await page.waitForTimeout(500);
        const second = await canvas.screenshot();
        assert.ok(!first.equals(second));
        await capture("open");
        await button("Reset pose").click();
        assert.equal(await joint.inputValue(), "0");
        await rows.filter({ hasText: /clamshell\s*mesh/i }).click();
        await joint.waitFor({ state: "hidden" });
        await button("Prepare print bed").click();
        await text("Layout fits");
        await page
          .getByLabel("Bed printer", { exact: true })
          .click({ trial: true });
        await capture("bed");
        await button("Close print bed").click();
        assert.deepEqual(errors, []);
        assert.deepEqual(external, []);
      } catch (error) {
        await capture("failure");
        t.diagnostic(
          JSON.stringify({ models: await rows.allTextContents(), errors }),
        );
        throw error;
      }
    },
  );
}
