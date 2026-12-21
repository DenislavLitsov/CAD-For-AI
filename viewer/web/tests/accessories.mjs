import assert from "node:assert/strict";
import { join } from "node:path";
import { test } from "node:test";

export function testAccessories(openViewer) {
  test(
    "ball joint exposes three independent pose controls and reopens the saved position",
    { timeout: 125000 },
    async (t) => {
      const { page, run, text, button, canvas, errors, external } =
        await openViewer(t);
      await text("Watching");
      const added = run(
        "asm.add_joint",
        "asm=fixture:asm_free_lid",
        "name=pivot",
        "kind=ball",
        "parent=base",
        "child=lid",
        "origin_mm=[0,0,10]",
        "save_as=articulated",
      );
      assert.equal(added.data.dof, 3);
      const slider = (name) =>
        page.getByRole("slider", { name: "pivot." + name, exact: true });
      const set = async (name, value) => {
        const field = page.getByLabel("pivot." + name + " position", {
          exact: true,
        });
        await field.fill(String(value));
        await field.press("Enter");
        assert.equal(Number(await slider(name).inputValue()), value);
      };
      await slider("rx").waitFor();
      await slider("ry").waitFor();
      await slider("rz").waitFor();
      await page.waitForTimeout(350);
      const start = await canvas.screenshot();
      await set("rx", 25);
      await set("ry", -40);
      await set("rz", 55);
      assert.equal(await slider("rx").inputValue(), "25");
      await page.waitForTimeout(350);
      assert.ok(!start.equals(await canvas.screenshot()));
      if (process.env.CADFORAI_SCREENSHOTS)
        await page.screenshot({
          path: join(process.env.CADFORAI_SCREENSHOTS, "ball-joint.png"),
        });
      await button("Reset pose").click();
      for (const axis of ["rx", "ry", "rz"])
        assert.equal(Number(await slider(axis).inputValue()), 0);
      assert.ok(
        run(
          "asm.pose",
          "asm=articulated@v1",
          'pose={"pivot.rx":25,"pivot.ry":-40,"pivot.rz":55}',
          "save_as=articulated",
        ).ok,
      );
      await page
        .getByLabel("Model revision", { exact: true })
        .locator('option[value="2"]')
        .waitFor({ state: "attached" });
      await page.waitForFunction(
        () =>
          document.querySelector('[aria-label="pivot.ry"]')?.value === "-40",
      );
      assert.equal(await slider("rz").inputValue(), "55");
      await set("ry", 0);
      await button("Reset pose").click();
      assert.equal(await slider("ry").inputValue(), "-40");
      assert.deepEqual(errors, []);
      assert.deepEqual(external, []);
    },
  );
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
