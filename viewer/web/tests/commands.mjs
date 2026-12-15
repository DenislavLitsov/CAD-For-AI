import assert from "node:assert/strict";
import { join } from "node:path";
import { test } from "node:test";

export function testCommands(openViewer) {
  test(
    "command palette opens tools, faces and pinned revisions without losing keyboard focus",
    { timeout: 105000 },
    async (t) => {
      const { button, text, save, page, canvas, errors, external } = await openViewer(t);
      const palette = page.getByRole("dialog", { name: "Command palette" });
      const input = palette.getByRole("combobox");
      const search = async (term) => {
        await page.keyboard.press("Control+k");
        await palette.waitFor();
        assert.ok(await input.evaluate((el) => el === document.activeElement));
        await input.fill(term);
      };
      await text("Watching");
      save(8);
      await text("8 mm");
      await search("unavailable command");
      await palette.getByText(/No matches/).waitFor();
      await input.press("Enter");
      assert.ok(await palette.isVisible());
      await input.fill("view");
      const before = await input.getAttribute("aria-activedescendant");
      await input.press("ArrowDown");
      assert.notEqual(await input.getAttribute("aria-activedescendant"), before);
      await input.press("ArrowUp");
      assert.equal(await input.getAttribute("aria-activedescendant"), before);
      await input.fill("foot.top");
      await palette.getByRole("option", { name: /foot.top/ }).waitFor();
      await input.press("Enter");
      await canvas.click();
      await button("Fit selection").click();
      await canvas.press(".");
      await search("3mf");
      await input.press("Enter");
      await button("Download STL").waitFor();
      await button("Close").click();
      await button("Command palette").click();
      await input.fill("plate");
      await input.press("Enter");
      await page.getByText("Layout fits", { exact: true }).waitFor();
      await button("Close print bed").click();
      save(14);
      await text("14 mm");
      await search("foot@v1");
      await input.press("Enter");
      await text("8 mm");
      assert.equal(await page.getByLabel("Model revision").inputValue(), "1");
      await canvas.focus();
      await page.keyboard.press("/");
      await input.fill("fit");
      for (const width of [320, 390, 660, 1280]) {
        await page.setViewportSize({ width, height: width === 320 ? 540 : 720 });
        assert.ok(
          await palette.evaluate(
            (el) => el.scrollWidth <= el.clientWidth + 1 && el.scrollHeight <= el.clientHeight + 1,
          ),
        );
        if (process.env.CADFORAI_SCREENSHOTS && [320, 1280].includes(width))
          await page.screenshot({
            path: join(process.env.CADFORAI_SCREENSHOTS, "palette-" + width + ".png"),
          });
      }
      await input.press("Escape");
      await palette.waitFor({ state: "hidden" });
      await button("Command palette").click();
      await input.fill("grid");
      await input.press("Enter");
      assert.equal(await button("Grid (G)").getAttribute("aria-pressed"), "false");
      assert.deepEqual(errors, []);
      assert.deepEqual(external, []);
    },
  );
  test("mouse presets persist and use the selected drag button", { timeout: 90000 }, async (t) => {
    const { button, page, canvas, text, save, errors, external } = await openViewer(t);
    await text("Watching");
    save(8);
    await text("8 mm");
    const menu = page.getByLabel("Mouse controls", { exact: true });
    async function setMouse(mode) {
      await button("Keyboard shortcuts").click();
      const saved = page.waitForResponse(
        (r) => r.url().endsWith("/api/v1/prefs") && r.request().method() === "PUT",
      );
      await menu.selectOption(mode);
      assert.equal((await saved).status(), 200);
      await button("Close keyboard shortcuts").click();
    }
    const rotation = async () => {
      // The stage calls drawCube during its next render. Home can return before
      // that render even with reduced motion. Hidden faces retain their old CSS.
      await page.evaluate(
        () => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))),
      );
      // Panning can change an exactly axial coefficient by ~1e-16. Compare the
      // named faces and their numeric projections, including every translation.
      const faces = await page.locator(".orientation .vc-face").evaluateAll((els) =>
        els
          .filter((el) => getComputedStyle(el).visibility === "visible")
          .map((el) => {
            const matrix = new DOMMatrixReadOnly(getComputedStyle(el).transform);
            return [el.textContent, ...matrix.toFloat64Array()];
          }),
      );
      assert.ok(faces.length > 0);
      return faces;
    };
    function sameRotation(actual, expected) {
      return (
        actual.length === expected.length &&
        actual.every(
          (face, i) =>
            face[0] === expected[i][0] &&
            face.slice(1).every((n, j) => Math.abs(n - expected[i][j + 1]) < 1e-8),
        )
      );
    }
    async function drag(b) {
      const box = await canvas.boundingBox();
      await page.mouse.move(box.x + box.width * 0.5, box.y + box.height * 0.47);
      await page.mouse.down({ button: b });
      await page.mouse.move(box.x + box.width * 0.64, box.y + box.height * 0.6, { steps: 10 });
      await page.mouse.up({ button: b });
    }
    await setMouse("pan");
    await page.reload();
    await text("8 mm");
    await button("Keyboard shortcuts").click();
    assert.equal(await menu.inputValue(), "pan");
    await button("Close keyboard shortcuts").click();
    const original = await rotation();
    await drag("left");
    assert.ok(sameRotation(await rotation(), original), "left drag should pan without rotating");
    await drag("right");
    assert.ok(!sameRotation(await rotation(), original), "right drag should rotate");
    await setMouse("middle");
    await button("Home view").click();
    const same = await rotation();
    assert.ok(sameRotation(same, original), "Home should restore the original view");
    await drag("left");
    assert.ok(
      sameRotation(await rotation(), same),
      "left drag should preserve the middle-button preset orientation",
    );
    await drag("middle");
    assert.ok(!sameRotation(await rotation(), same), "middle drag should rotate");
    await setMouse("orbit");
    await button("Home view").click();
    await canvas.click();
    await button("Fit selection").waitFor();
    assert.deepEqual(errors, []);
    assert.deepEqual(external, []);
  });
}
