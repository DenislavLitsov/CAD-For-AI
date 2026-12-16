import assert from "node:assert/strict";
import { test } from "node:test";
import { join } from "node:path";

const compactToWide = [
  [320, 540],
  [390, 680],
  [660, 376],
  [1024, 640],
  [1366, 768],
  [1920, 1080],
  [2055, 1402],
];
const shortLayouts = [
  [320, 360],
  [320, 420],
  [360, 420],
  [390, 400],
  [440, 400],
  [464, 398],
  [466, 398],
  [470, 398],
  [471, 398],
  [480, 398],
  [512, 414],
  [524, 416],
  [524, 476],
  [578, 400],
  [599, 390],
  [640, 452],
  [744, 532],
];
const revisionLayouts = [
  ...compactToWide,
  ...shortLayouts,
  [320, 480],
  [470, 660],
  [480, 640],
  [590, 470],
  [600, 360],
  [640, 390],
  [720, 800],
  [840, 600],
  [1100, 700],
  [1110, 750],
];

async function ready(page) {
  await page.evaluate(async () => {
    await document.fonts.ready;
    await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
  });
}

async function shot(page, name) {
  if (process.env.CADFORAI_SCREENSHOTS)
    await page.screenshot({
      path: join(process.env.CADFORAI_SCREENSHOTS, "controls-" + name + ".png"),
    });
}

// Use actual text metrics. A native select can be clickable while showing only
// the drop arrow, especially when an inspector leaves little room for the model.
async function inspect(control) {
  return control.evaluate((el) => {
    const rect = el.getBoundingClientRect();
    const style = getComputedStyle(el);
    const canvas = document.createElement("canvas").getContext("2d");
    canvas.font = style.fontWeight + " " + style.fontSize + " " + style.fontFamily;
    const label = el.selectedOptions?.[0]?.textContent?.trim() || el.innerText?.trim() || "";
    const width = Math.ceil(canvas.measureText(label).width);
    const indicator = el.closest(".revision-picker")?.querySelector("svg")?.getBoundingClientRect();
    const textWidth = parseFloat(style.paddingLeft) + width;
    const required =
      textWidth + (el instanceof HTMLSelectElement && !indicator ? 16 : parseFloat(style.paddingRight));
    const onScreen =
      rect.x >= -1 && rect.right <= innerWidth + 1 && rect.top >= -1 && rect.bottom <= innerHeight + 1;
    const clear = [0.1, 0.5, 0.9].every((f) =>
      el.contains(document.elementFromPoint(rect.x + rect.width * f, rect.top + rect.height / 2)),
    );
    return {
      name: el.getAttribute("aria-label") || label,
      label,
      width: rect.width,
      height: rect.height,
      required,
      indicatorClear:
        indicator &&
        ["none", "base-select"].includes(style.appearance) &&
        rect.x + textWidth <= indicator.left &&
        indicator.right <= rect.right &&
        indicator.width >= 12 &&
        el.contains(
          document.elementFromPoint(indicator.x + indicator.width / 2, indicator.y + indicator.height / 2),
        ),
      onScreen,
      clear,
      options: el.options?.length,
      longest:
        el.options &&
        Math.max(...Array.from(el.options, (item) => canvas.measureText(item.textContent).width + 24)),
      screen: innerWidth,
    };
  });
}
function checkControl(state, description) {
  const summary = description + " " + JSON.stringify(state);
  assert.ok(state.onScreen && state.clear, summary);
  assert.ok(state.width >= 24 && state.height >= 24, summary);
  assert.ok(state.width + 2 >= state.required, summary);
  if (state.options !== undefined) assert.ok(state.options > 0 && state.longest <= state.screen, summary);
}

async function checkStage(page, tag) {
  const issues = await page.locator(".stage").evaluate((stage) => {
    const box = stage.getBoundingClientRect();
    const issues = [];
    for (const control of stage.querySelectorAll(
      ".toolbar button:enabled, .orientation .float button:enabled, .cut :is(button,input,select):enabled",
    )) {
      const b = control.getBoundingClientRect();
      const shown =
        b.left >= box.left - 1 &&
        b.right <= box.right + 1 &&
        b.top >= box.top - 1 &&
        b.bottom <= box.bottom + 1;
      if (
        !shown ||
        ![0.1, 0.5, 0.9].every((f) =>
          control.contains(document.elementFromPoint(b.x + b.width * f, b.y + b.height / 2)),
        )
      )
        issues.push(control.getAttribute("aria-label") || control.textContent);
    }
    const view = stage.querySelector('canvas[aria-label="3D model"]');
    const b = view.getBoundingClientRect();
    if (document.elementFromPoint(b.x + b.width / 2, b.y + b.height / 2) !== view)
      issues.push("centre of model");
    return issues;
  });
  assert.deepEqual(issues, [], tag + " " + JSON.stringify(issues));
}

// Platform popups live outside the document. For a browser-drawn list we can
// also check the actual option at the pointer, without scrolling it ourselves.
async function checkMenu(field, end = false) {
  const result = await field.evaluate((el, end) => {
    const state = {
      name: el.getAttribute("aria-label"),
      open: el.matches(":open"),
      anchored: getComputedStyle(el).appearance === "base-select",
      supported:
        !matchMedia("(pointer: coarse)").matches &&
        !matchMedia("(forced-colors: active)").matches &&
        CSS.supports(
          "(appearance: base-select) and selector(select::picker(select)) and (width: anchor-size(width))",
        ),
    };
    if (!state.anchored) return state;
    const option = document.activeElement;
    if (!(option instanceof HTMLOptionElement) || !el.contains(option)) return state;
    const b = option.getBoundingClientRect();
    const last = Array.from(el.options)
      .filter((item) => item.matches(":enabled"))
      .at(-1);
    return {
      ...state,
      option: option.textContent,
      reached: !end || option === last,
      visible:
        b.x >= -1 &&
        b.right <= innerWidth + 1 &&
        b.y >= -1 &&
        b.bottom <= innerHeight + 1 &&
        option.scrollWidth <= option.clientWidth + 1 &&
        [b.top + 3, b.bottom - 3].every((y) =>
          option.contains(document.elementFromPoint(b.x + b.width / 2, y)),
        ),
    };
  }, end);
  assert.ok(result.open, JSON.stringify(result));
  assert.equal(result.anchored, result.supported, JSON.stringify(result));
  if (result.anchored) assert.ok(result.reached && result.visible, JSON.stringify(result));
  return result.anchored;
}

export function testControls(openViewer, browsers) {
  for (const type of browsers) {
    test(
      "revision controls keep the label and Follow latest usable in " + type.name(),
      { timeout: 140000 },
      async (t) => {
        const { page, button, save, text, errors, external } = await openViewer(
          t,
          false,
          undefined,
          {},
          type,
        );
        await text("Watching");
        save(8);
        await text("8 mm");
        save(11);
        await text("11 mm");
        const revision = page.getByLabel("Model revision", { exact: true });
        const timeline = page.locator(".timeline");
        await revision.waitFor();
        const names = ["Previous revision", "Next revision", "Revision previews"];
        for (const pin of [false, true]) {
          if (pin) {
            await button("Previous revision").click();
            await text("8 mm");
            await button("Follow latest").waitFor();
          }
          for (const [width, height] of revisionLayouts) {
            await page.setViewportSize({ width, height });
            await ready(page);
            const tag = [type.name(), pin ? "pinned" : "latest", width, height].join("-");
            if (width === 320 || width === 600 || width === 1100) await shot(page, tag);
            await checkStage(page, tag);
            const state = await inspect(revision);
            checkControl(state, tag);
            assert.ok(state.indicatorClear, tag + " " + JSON.stringify(state));
            assert.equal(state.label, "v" + (pin ? 1 : 2) + " mesh.primitive", tag);
            assert.equal(await revision.getAttribute("title"), state.label);
            assert.ok(await timeline.evaluate((el) => el.scrollWidth <= el.clientWidth + 1), tag);
            for (const name of pin ? [...names, "Follow latest"] : names) {
              const item = button(name);
              if (!(await item.isDisabled())) checkControl(await inspect(item), tag);
            }
            assert.ok(
              await timeline.evaluate((el) => {
                const box = el.getBoundingClientRect();
                const stage = el.closest(".stage");
                return [...stage.querySelectorAll(".orientation,.toolbar,.live-diff,.change-notice")].every(
                  (other) => {
                    const b = other.getBoundingClientRect();
                    return (
                      Math.min(box.right, b.right) - Math.max(box.left, b.left) <= 1 ||
                      Math.min(box.bottom, b.bottom) - Math.max(box.top, b.top) <= 1
                    );
                  },
                );
              }),
              "Timeline overlaps controls at " + tag,
            );
          }
        }
        await page.setViewportSize({ width: 600, height: 360 });
        if (!(await button("Close inspector").isVisible())) await button("Inspector").click();
        await ready(page);
        assert.ok(await page.locator(".stage").evaluate((el) => el.clientWidth < 350));
        checkControl(await inspect(revision), "with inspector open");
        const bounds = await revision.boundingBox();
        await revision.click({
          position: { x: bounds.width - 9, y: bounds.height / 2 },
        });
        if (type.name() === "chromium") {
          await checkMenu(revision);
          await shot(page, "revision-menu");
        }
        await page.keyboard.press("ArrowDown");
        if (await revision.evaluate((el) => el.matches(":open"))) await page.keyboard.press("Enter");
        await text("11 mm");
        await revision.selectOption("1");
        await text("8 mm");
        await button("Next revision").click();
        await text("11 mm");
        await button("Previous revision").click();
        await text("8 mm");
        await button("Follow latest").click();
        await text("11 mm");
        save(14);
        await text("14 mm");
        assert.equal(await revision.inputValue(), "3");
        if (type.name() === "chromium") {
          await page.emulateMedia({ forcedColors: "active" });
          await ready(page);
          await revision.click();
          assert.equal(await checkMenu(revision), false);
          await page.keyboard.press("Escape");
          assert.equal(await revision.inputValue(), "3");
        }
        assert.deepEqual(errors, []);
        assert.deepEqual(external, []);
      },
    );
  }

  test(
    "short windows keep cube, section controls and the middle of the model reachable",
    { timeout: 125000 },
    async (t) => {
      const { page, button, save, text, errors, external } = await openViewer(t);
      await text("Watching");
      save(8);
      await text("8 mm");
      save(11);
      await text("11 mm");
      await button("Previous revision").click();
      await text("8 mm");
      await button("Section (S)").click();
      const axis = page.getByLabel("Section axis", { exact: true });
      for (const choice of ["z", "box"]) {
        await axis.selectOption(choice);
        if (choice === "box") await text("Section box");
        for (const [width, height] of shortLayouts) {
          await page.setViewportSize({ width, height });
          await ready(page);
          const tag = [choice, width, height].join("-");
          if (width === 320 || width === 480) await shot(page, "section-" + tag);
          await checkStage(page, tag);
          checkControl(await inspect(axis), tag);
          checkControl(await inspect(button("Follow latest")), tag);
        }
      }
      await page.setViewportSize({ width: 320, height: 360 });
      await button("Adjust limits").click();
      const min = page.getByLabel("X minimum in mm", { exact: true });
      await min.evaluate((el) => el.scrollIntoView({ block: "center" }));
      await ready(page);
      checkControl(await inspect(min), "inspector under a short section");
      await button("Reset box").click();
      await button("Close section").click();
      for (const name of ["Edges (E)", "Grid (G)"]) {
        const toggle = button(name);
        const before = await toggle.getAttribute("aria-pressed");
        await toggle.click();
        assert.notEqual(await toggle.getAttribute("aria-pressed"), before);
      }
      await page.getByRole("toolbar").getByRole("button", { name: "Checks", exact: true }).click();
      assert.equal(
        await page
          .getByRole("navigation")
          .getByRole("button", { name: "Checks", exact: true })
          .getAttribute("aria-pressed"),
        "true",
      );
      assert.deepEqual(errors, []);
      assert.deepEqual(external, []);
    },
  );

  test(
    "dialog and inspector dropdowns stay reachable in narrow and wide layouts",
    { timeout: 240000 },
    async (t) => {
      const { page, button, save, text, errors, external } = await openViewer(t);
      const wide = { width: 1366, height: 768 };
      const dialog = (name) => page.getByRole("dialog", { name, exact: true });
      const field = (name) => page.getByLabel(name, { exact: true });
      await text("Watching");
      save(8);
      await text("8 mm");
      save(11);
      await text("11 mm");
      let count = 0;
      let opened = 0;
      async function check(group, scope, labels) {
        for (const [width, height] of compactToWide) {
          await page.setViewportSize({ width, height });
          await ready(page);
          if (scope === inspectorPanel && !(await scope.isVisible())) await button("Inspector").click();
          await scope.waitFor();
          const tag = [group, width, height].join("-");
          assert.ok(await scope.evaluate((el) => el.scrollWidth <= el.clientWidth + 1), tag);
          for (const label of labels) {
            const el = scope.getByLabel(label, { exact: true });
            await el.evaluate((node) => node.scrollIntoView({ block: "center", inline: "nearest" }));
            await ready(page);
            const state = await inspect(el);
            checkControl(state, tag + " " + label);
            if (await el.isDisabled()) {
              assert.equal(label, "Slicer", tag + " " + label);
              assert.equal(state.label, "No supported slicer found");
            } else {
              const original = await el.inputValue();
              await el.click();
              const anchored = await checkMenu(el);
              if (width === 320 || width === 660) await shot(page, tag + "-" + label.replaceAll(" ", "-"));
              if (anchored && width === 660) {
                await page.keyboard.press("End");
                await ready(page);
                await checkMenu(el, true);
              }
              await page.keyboard.press("Escape");
              assert.ok(await el.isVisible(), tag + " " + label);
              assert.ok(!(await el.evaluate((node) => node.matches(":open"))));
              assert.ok(await el.evaluate((node) => document.activeElement === node));
              assert.equal(await el.inputValue(), original);
              opened++;
            }
            count++;
          }
          if (width === 320 || width === 660) await shot(page, tag);
        }
        await page.setViewportSize(wide);
        await ready(page);
      }
      const inspectorPanel = page.locator("aside.inspector");
      await button("Slice").click();
      await text("Generic PLA preview");
      const slice = dialog("Slice model");
      const fields = [
        "Slicer",
        "Printer",
        "Material",
        "Process preset",
        "Layer height",
        "Infill",
        "Infill pattern",
      ];
      await check("slice", slice, fields);
      const material = field("Material");
      if (await material.evaluate((el) => getComputedStyle(el).appearance === "base-select")) {
        await material.click();
        await material.locator('option[value="petg"]').click();
      } else {
        await material.selectOption("petg");
      }
      await field("Process preset").selectOption("strong");
      await slice.getByText("Walls, shells, supports and brim").click();
      await field("Generate supports").check();
      await check("advanced", slice, [...fields, "Wall count", "Outer brim", "Top layers", "Bottom layers"]);
      await field("Wall count").selectOption("3");
      assert.equal(await field("Material").inputValue(), "petg");
      assert.equal(await field("Wall count").inputValue(), "3");
      await button("Close dialog").click();
      await slice.waitFor({ state: "hidden" });

      await button("Prepare print bed").click();
      await text("Layout fits");
      const bed = dialog("Print bed");
      await check("plate", bed, ["Part on bed", "Flat face down", "Bed printer"]);
      await bed.getByRole("button", { name: "Add part", exact: true }).click();
      await check("bed-source", bed, ["Model to add", "Revision to add"]);
      await field("Revision to add").selectOption("1");
      assert.equal(await field("Revision to add").inputValue(), "1");
      await bed.getByRole("button", { name: "Hide", exact: true }).click();
      const position = field("X centre in mm");
      const part = field("Part on bed");
      if (await part.evaluate((el) => getComputedStyle(el).appearance === "base-select")) {
        const centre = await position.inputValue();
        await position.fill("80");
        await part.click();
        for (const key of ["Control+z", "Control+Shift+z", "Control+y", "Meta+z"]) {
          await page.keyboard.press(key);
          await checkMenu(part);
          assert.equal(await position.inputValue(), "80", key);
        }
        await page.keyboard.press("Escape");
        await button("Undo plate edit").click();
        assert.equal(await position.inputValue(), centre);
      }
      await bed.getByRole("button", { name: "New printer", exact: true }).click();
      await check("printer", dialog("New project printer"), ["Printer nozzle"]);
      await field("Printer nozzle").selectOption("0.6");
      assert.equal(await field("Printer nozzle").inputValue(), "0.6");
      await button("Close printer setup").click();
      await button("Close print bed").click();
      await button("Keyboard shortcuts").click();
      await check("keyboard", dialog("Keyboard shortcuts"), ["Model orientation", "Mouse controls"]);
      await page.setViewportSize({ width: 660, height: 376 });
      const direction = field("Model orientation");
      await direction.click();
      await page.keyboard.press("End");
      await ready(page);
      await checkMenu(direction, true);
      await shot(page, "last-cube-direction");
      await page.keyboard.press("Enter");
      assert.equal(await direction.evaluate((node) => node.options.length), 26);
      assert.equal(await direction.evaluate((node) => node.selectedIndex), 25);
      await button("Fit view").click();
      await page.setViewportSize(wide);
      await button("Section (S)").click();
      await check("section", page.locator(".cut"), ["Section axis"]);
      await button("Close section").click();
      const display = ["Compare with", "Surface appearance", "Selection filter"];
      await check("inspector", inspectorPanel, display);
      const grid = button("Grid (G)");
      const gridState = await grid.getAttribute("aria-pressed");
      assert.notEqual(gridState, null);
      const filter = field("Selection filter");
      if (await filter.evaluate((el) => getComputedStyle(el).appearance === "base-select")) {
        await filter.click();
        await page.keyboard.press("g");
        await page.keyboard.press("Escape");
        assert.equal(await grid.getAttribute("aria-pressed"), gridState);
        assert.ok(await inspectorPanel.isVisible());
      }
      await field("Surface appearance").selectOption("zebra");
      await field("Selection filter").selectOption("face");
      await check("inspector-zebra", inspectorPanel, display);
      assert.equal(await field("Surface appearance").inputValue(), "zebra");
      assert.equal(await field("Selection filter").inputValue(), "face");
      if (!(await button("Connect an AI").isVisible())) await button("Project panel").click();
      await button("Connect an AI").click();
      await field("AI client").waitFor();
      await check("client", dialog("Connect an AI"), ["AI client"]);
      await field("AI client").selectOption("vscode");
      assert.equal(await field("AI client").inputValue(), "vscode");
      await button("Close connection guide").click();
      t.diagnostic(count + " control and viewport combinations checked, " + opened + " menus opened");
      assert.equal(count, 238);
      assert.ok(opened === count || opened === count - 2 * compactToWide.length);
      assert.deepEqual(errors, []);
      assert.deepEqual(external, []);
    },
  );
}
