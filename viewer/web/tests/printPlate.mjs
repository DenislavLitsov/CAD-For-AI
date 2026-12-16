import assert from "node:assert/strict";
import { test } from "node:test";
import { join } from "node:path";
import { existsSync, readFileSync, writeFileSync } from "node:fs";

function plateControls(page) {
  const dialog = page.getByRole("dialog", { name: "Print bed", exact: true });
  const canvas = dialog.getByLabel("Interactive print bed");
  const field = (name) => dialog.getByLabel(name, { exact: true });
  const button = (name) => dialog.getByRole("button", { name, exact: true });
  const shot = async (label) => {
    if (process.env.CADFORAI_SCREENSHOTS)
      await page.screenshot({ path: join(process.env.CADFORAI_SCREENSHOTS, "bed-" + label + ".png") });
  };
  const check = async () => {
    try {
      await dialog.getByText("Layout fits", { exact: true }).waitFor({ timeout: 15000 });
    } catch (e) {
      await shot("problem");
      throw Error(String(e) + "\n" + (await dialog.innerText()));
    }
  };
  async function visible(control) {
    await control.evaluate((el) => el.scrollIntoView({ block: "center", inline: "nearest" }));
    assert.ok(
      await control.evaluate((el) => {
        const b = el.getBoundingClientRect();
        return (
          b.width > 2 &&
          b.height > 2 &&
          b.left >= -1 &&
          b.right <= innerWidth + 1 &&
          el.contains(document.elementFromPoint(b.x + b.width / 2, b.y + b.height / 2))
        );
      }),
      (await control.getAttribute("aria-label")) || (await control.innerText()),
    );
  }
  return { dialog, canvas, field, button, check, shot, visible };
}

export function testPrintPlate(openViewer) {
  test(
    "print bed warns for redo and renamed plates but closes cleanly after undo",
    { timeout: 80000 },
    async (t) => {
      const { page, button, save, text, errors, external } = await openViewer(t);
      const c = plateControls(page);
      const prompts = [];
      page.on("dialog", async (dialog) => {
        prompts.push([dialog.type(), dialog.message()]);
        await dialog.dismiss();
      });
      await text("Watching");
      save(8);
      await text("8 mm");
      await button("Prepare print bed").click();
      await c.check();
      const position = c.field("X centre in mm");
      const name = c.field("Plate name");
      const original = await name.inputValue();
      const close = c.button("Close print bed");
      const undo = c.button("Undo plate edit");
      const expected = ["confirm", "Discard your unsaved print layout?"];
      await position.fill("80");
      await c.check();
      await close.click();
      assert.deepEqual(prompts, [expected]);
      assert.equal(await position.inputValue(), "80");
      await undo.click();
      await c.check();
      await c.button("Redo plate edit").click();
      await c.check();
      await close.click();
      assert.deepEqual(prompts, [expected, expected]);
      await name.fill("renamed_plate");
      await undo.click();
      await c.check();
      assert.ok(await undo.isDisabled());
      assert.equal(await position.inputValue(), "110");
      assert.equal(await name.inputValue(), "renamed_plate");
      await close.click();
      assert.deepEqual(prompts, [expected, expected, expected]);
      await name.fill(original);
      await close.click();
      await c.dialog.waitFor({ state: "hidden" });
      assert.equal(prompts.length, 3);
      assert.deepEqual(errors, []);
      assert.deepEqual(external, []);
    },
  );

  test(
    "named project printer is reviewed, reused, matched to the saved bed and checked before slicing",
    { timeout: 155000 },
    async (t) => {
      const { page, save, button, cwd, text, errors, run, external } = await openViewer(t);
      const c = plateControls(page);
      const printer = page.getByRole("dialog", { name: "New project printer" });
      const path = join(cwd, "cadforai_profiles", "printer", "bed_studio.json");
      await text("Watching");
      save(8);
      await text("8 mm");
      await button("Prepare print bed").click();
      await c.check();
      await c.button("New printer").click();
      await printer.getByLabel("Printer name").fill("Studio");
      await printer.getByLabel("Printer width in mm").fill("180");
      await printer.getByLabel("Printer depth in mm").fill("170");
      await printer.getByLabel("Printer height in mm").fill("165");
      await printer.getByLabel("Printer nozzle").selectOption("0.6");
      await printer.getByText("printer:bed_studio", { exact: true }).waitFor();
      assert.equal(existsSync(path), false);
      for (const width of [320, 390, 660, 1280]) {
        await page.setViewportSize({ width, height: width === 320 ? 540 : 780 });
        assert.ok(await printer.evaluate((el) => el.scrollWidth <= el.clientWidth + 1));
        await c.visible(printer.getByLabel("Printer nozzle"));
        await c.visible(button("Save printer"));
        await c.visible(button("Close printer setup"));
        await c.shot("new-printer-" + width);
      }
      await button("Save printer").click();
      await printer.waitFor({ state: "hidden" });
      await c.check();
      const preset = JSON.parse(readFileSync(path, "utf8"));
      assert.deepEqual(preset.bed_mm, [180, 170, 165]);
      assert.equal(preset.nozzle_mm, 0.6);
      assert.equal(preset.inherits, null);
      assert.equal(await c.field("Bed printer").inputValue(), "bed_studio");
      assert.equal(await c.field("Bed depth in mm").inputValue(), "170");
      await c.button("Auto-arrange").click();
      await c.check();
      assert.equal(await c.field("X centre in mm").inputValue(), "90");
      assert.equal(await c.field("Y centre in mm").inputValue(), "85");
      await c.button("Save & slice").click();
      await text("Project PLA preview");
      const choose = page.getByLabel("Printer", { exact: true });
      assert.equal(await choose.inputValue(), "bed_studio");
      assert.equal(await page.getByLabel("Layer height", { exact: true }).inputValue(), "0.3");
      const detected = await page.getByLabel("Slicer", { exact: true }).inputValue();
      const slice = page.getByRole("button", { name: /^Slice with / });
      await choose.selectOption("fdm_generic_0.4");
      await page.getByText(/matching the saved plate volume/).waitFor();
      if (detected) assert.ok(await slice.isDisabled());
      await choose.selectOption("bed_studio");
      await c.shot("printer-selected");
      if (detected) {
        await slice.click();
        await button("Save G-code").waitFor({ timeout: 75000 });
        const pending = page.waitForEvent("download");
        await button("Save G-code").click();
        await (await pending).saveAs(join(cwd, "profile.gcode"));
        const g = run("gcode.read", "path=profile.gcode");
        assert.deepEqual(g.data.bounds_min_mm, [79, 76, 0]);
        assert.deepEqual(g.data.bounds_max_mm.slice(0, 2), [101, 94]);
        const code = readFileSync(join(cwd, "profile.gcode"), "utf8");
        assert.match(code, /0x0,180x0,180x170,0x170/);
        await button("Done").click();
      } else await button("Close").click();
      await button("Slice").click();
      await text("Project PLA preview");
      assert.equal(await choose.inputValue(), "bed_studio");
      await button("New printer").click();
      await printer.getByLabel("Printer name").fill("studio");
      await button("Save printer").click();
      await printer
        .getByRole("alert")
        .filter({ hasText: /already uses this name/ })
        .waitFor();
      await button("Close printer setup").click();
      if (detected) {
        writeFileSync(path, JSON.stringify({ ...preset, bed_mm: [140, 190, 230] }));
        await slice.click();
        await page
          .getByRole("alert")
          .filter({ hasText: /profile changed/ })
          .waitFor();
        assert.equal(await button("Save G-code").count(), 0);
      }
      await button("Close").click();
      assert.deepEqual(errors, []);
      assert.deepEqual(external, []);
    },
  );
  test("print bed revision conflict keeps the draft for saving as a copy", { timeout: 110000 }, async (t) => {
    const { page, button, text, run, errors, external } = await openViewer(t);
    await text("Watching");
    const create = (x) =>
      run(
        "print.plate",
        'models={"pin":"fixture:cube"}',
        'placements={"pin":{"at_mm":[' + x + ",50]}}",
        "save_as=tray",
      );
    assert.equal(create(25).models.out, "tray@v1");
    await button("Prepare print bed").click();
    const c = plateControls(page);
    await c.check();
    const x = c.field("X centre in mm");
    await x.fill("56");
    await c.check();
    assert.equal(create(40).models.out, "tray@v2");
    await c.dialog.getByText(/A newer plate exists/).waitFor();
    assert.equal(await x.inputValue(), "56");
    assert.ok(await c.button("Save revision").isDisabled());
    await c.field("Plate name").fill("tray_copy");
    await c.check();
    await c.button("Save plate").click();
    await c.dialog.waitFor({ state: "hidden" });
    await button("tray copy asm · 1 version").waitFor();
    for (const [model, centre] of [
      ["tray@v1", 25],
      ["tray@v2", 40],
      ["tray_copy@v1", 56],
    ]) {
      assert.equal(run("io.write", "model=" + model, "path=layout" + centre + ".stl", "sidecar=false").ok, true);
      assert.equal(run("io.read", "path=layout" + centre + ".stl", "units=mm").data.bbox_min_mm[0], centre - 5);
    }
    assert.deepEqual(errors, []);
    assert.deepEqual(external, []);
  });
  test(
    "print bed supports dragging, face selection, keyboard edits, collisions and reopening",
    { timeout: 140000 },
    async (t) => {
      const { page, button, text, save, run, cwd, external, errors } = await openViewer(t);
      const c = plateControls(page);
      await text("Watching");
      save(8);
      await text("8 mm");
      await button("Prepare print bed").click();
      await c.check();
      await c.shot("start");
      const x = c.field("X centre in mm");
      const y = c.field("Y centre in mm");
      assert.equal(await x.inputValue(), "110");
      const rect = await c.canvas.boundingBox();
      const cx = rect.x + rect.width / 2,
        cy = rect.y + rect.height / 2;
      await page.mouse.move(cx, cy);
      await page.mouse.down();
      await page.mouse.move(cx - 70, cy + 55, { steps: 10 });
      await page.mouse.up();
      await c.check();
      assert.ok(+(await x.inputValue()) < 100 && +(await y.inputValue()) < 100);
      await c.button("Undo plate edit").click();
      await c.check();
      assert.equal(await x.inputValue(), "110");
      await c.button("Redo plate edit").click();
      await c.check();
      assert.ok(+(await x.inputValue()) < 100);
      await c.button("Centre").click();
      await c.check();
      await c.button("Lay on face").click();
      await c.canvas.click();
      await c.check();
      assert.equal(Math.abs(+(await c.field("Rotate X in degrees").inputValue())), 180);
      await c.button("Reset").click();
      await c.check();
      await c.field("Flat face down").selectOption("foot.side[+x]");
      await c.check();
      await c.dialog.getByText("8 × 18 × 22 mm", { exact: true }).waitFor();
      await c.button("Reset").click();
      await c.check();
      await c.button("Duplicate part").click();
      await c.check();
      assert.equal(await c.field("Part on bed").inputValue(), "foot_2");
      await x.fill("115");
      await c.dialog
        .getByText(/overlap in the XY projection/)
        .first()
        .waitFor();
      assert.ok(await c.button("Save plate").isDisabled());
      await c.shot("overlap");
      await x.fill("-2");
      await c.dialog
        .getByText(/beyond the bed/)
        .first()
        .waitFor();
      await c.button("Auto-arrange").click();
      await c.check();
      await c.field("Part gap in mm").fill("8");
      await c.dialog
        .getByText(/apart. Allow 8/)
        .first()
        .waitFor();
      await c.button("Auto-arrange").click();
      await c.check();
      assert.equal(await x.inputValue(), "125");
      await c.button("Turn Z by 90 degrees").click();
      await c.check();
      await x.fill("68");
      await y.fill("40");
      await c.check();
      await c.button("3D").click();
      await c.button("Fit selected part").click();
      await c.shot("selected");
      await c.button("Fit bed").click();
      await c.shot("isometric");
      for (const [width, height] of [
        [320, 540],
        [390, 680],
        [660, 600],
        [1024, 610],
        [1280, 780],
      ]) {
        await page.setViewportSize({ width, height });
        await c.visible(c.button("Top"));
        await c.visible(c.field("Part on bed"));
        await c.visible(c.field("Flat face down"));
        await c.visible(c.field("Bed height in mm"));
        await c.visible(c.button("Auto-arrange"));
        await c.visible(c.button("Save & slice"));
        await c.visible(c.button("Save plate"));
        await c.visible(c.button("Close print bed"));
        assert.ok(
          await c.dialog.evaluate(
            (el) => el.scrollWidth <= el.clientWidth + 1 && el.scrollHeight <= el.clientHeight + 1,
          ),
          "plate overflow at " + width,
        );
        await c.shot("responsive-" + width);
      }
      await c.field("Plate name").fill("jig");
      await c.button("Save plate").click();
      await c.dialog.waitFor({ state: "hidden" });
      if ((await button("Project panel").getAttribute("aria-pressed")) === "false")
        await button("Project panel").click();
      await button("jig asm · 1 version").waitFor();
      await button("Prepare print bed").click();
      await c.check();
      await c.field("Part on bed").selectOption("foot_2");
      assert.equal(await x.inputValue(), "68");
      assert.equal(await y.inputValue(), "40");
      assert.equal(await c.field("Rotate Z in degrees").inputValue(), "90");
      await c.button("Remove from bed").click();
      await c.check();
      await c.button("Save revision").click();
      await button("jig asm · 2 versions").waitFor();
      const original = run("io.write", "model=jig@v1", "path=original.3mf", "sidecar=false");
      assert.equal(original.data.entities, 2);
      assert.equal(run("io.write", "model=jig@v2", "path=edited.3mf", "sidecar=false").data.entities, 1);
      assert.equal(run("measure.summary", "model=foot@v1").data.volume_mm3, 3168);
      assert.deepEqual(errors, []);
      assert.deepEqual(external, []);
    },
  );
  test(
    "print bed takes an assembly apart and handles parts added from another revision",
    { timeout: 145000 },
    async (t) => {
      const { page, button, sample, save, errors, external } = await openViewer(t);
      const c = plateControls(page);
      await sample();
      await button("Slice").click();
      await button("Arrange on print bed").click();
      await c.check();
      assert.equal(await c.field("Part on bed").locator("option").count(), 5);
      await c.field("Part on bed").selectOption("lid");
      await c.button("3D").click();
      await c.shot("gearbox");
      save(8);
      save(13);
      await c.button("Add part").click();
      const add = c.field("Model to add");
      await add.locator("option[value=foot]").waitFor({ state: "attached" });
      await add.selectOption("foot");
      await c.field("Revision to add").selectOption("1");
      await c.button("Add to bed").click();
      await c.button("Auto-arrange").click();
      await c.check();
      assert.equal(await c.field("Part on bed").locator("option").count(), 6);
      await c.dialog.getByText("foot@v1", { exact: true }).waitFor();
      await c.button("Save and export").click();
      await page.getByRole("dialog", { name: "Export model" }).waitFor();
      assert.match(
        await page.getByLabel("Geometry", { exact: true }).locator("option:checked").innerText(),
        /Entire plate \(6 parts\)/,
      );
      await button("Close").click();
      await button("gearbox asm · 1 version").click();
      assert.equal(await page.getByRole("slider", { name: "hinge", exact: true }).inputValue(), "65");
      assert.deepEqual(errors, []);
      assert.deepEqual(external, []);
    },
  );
  test(
    "print bed honours a plate prepared by an agent and slices the new pose",
    { timeout: 150000 },
    async (t) => {
      const { page, button, text, run, cwd, errors, external } = await openViewer(t);
      const c = plateControls(page);
      await text("Watching");
      const a = run(
        "print.plate",
        'models={"base":"fixture:cube","lid":"fixture:cube"}',
        'placements={"base":{"at_mm":[30,40]},"lid":{"at_mm":[60,40]}}',
        "save_as=agent_plate",
      );
      assert.equal(a.data.ready, true);
      await button("agent plate asm · 1 version").waitFor();
      await button("Prepare print bed").click();
      await c.check();
      await c.field("Part on bed").selectOption("lid");
      assert.equal(await c.field("X centre in mm").inputValue(), "60");
      await c.field("X centre in mm").fill("70");
      await c.check();
      await c.button("Save & slice").click();
      await text("Generic PLA preview");
      await page.getByText(/Whole plate keeps all saved positions/).waitFor();
      if (await page.getByLabel("Slicer", { exact: true }).inputValue()) {
        await page.getByRole("button", { name: /^Slice with / }).click();
        await button("Save G-code").waitFor({ timeout: 80000 });
        const pending = page.waitForEvent("download");
        await button("Save G-code").click();
        const file = await pending;
        await file.saveAs(join(cwd, "review.gcode"));
        const g = run("gcode.read", "path=review.gcode");
        assert.deepEqual(g.data.bounds_min_mm, [25, 35, 0]);
        assert.deepEqual(g.data.bounds_max_mm, [75, 45, 10]);
        await button("Inspect layers").click();
        await page.getByText("agent_plate@v2", { exact: true }).first().waitFor();
        await button("Save slice to project").click();
        await page.locator(".layer-handoff code").waitFor();
        await c.shot("toolpath");
        await button("Close layer review").click();
        await button("Done").click();
      } else await button("Close").click();
      await button("agent plate asm · 2 versions").waitFor();
      assert.deepEqual(errors, []);
      assert.deepEqual(external, []);
    },
  );
}
