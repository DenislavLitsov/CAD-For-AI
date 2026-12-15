import assert from "node:assert/strict";
import { join } from "node:path";
import { test } from "node:test";

export function testKeyboardHelp(openViewer) {
  test("keyboard help and view cube controls", { timeout: 90000 }, async (t) => {
    const { page, text, save, button, canvas, errors, external } = await openViewer(t);
    const dialog = page.getByRole("dialog", { name: "Keyboard shortcuts" });
    const menu = dialog.getByLabel("Model orientation");
    const trigger = button("Keyboard shortcuts");
    const press = (key) => page.keyboard.press(key);
    const snapshot = async (label) => {
      if (process.env.CADFORAI_SCREENSHOTS)
        await page.screenshot({
          path: join(process.env.CADFORAI_SCREENSHOTS, "shortcuts-" + label + ".png"),
        });
    };
    await text("Watching");
    await trigger.click();
    assert.ok(await menu.isDisabled());
    await press("Escape");
    save(8);
    await text("8 mm");
    await canvas.focus();
    await press("?");
    await dialog.waitFor();
    assert.equal(await menu.locator("option").count(), 26);
    await snapshot("desktop");
    await press("s");
    await press("Tab");
    assert.ok(await menu.evaluate((el) => el === document.activeElement));
    await press("Home");
    await press("Tab");
    await press("Enter");
    await dialog.waitFor({ state: "hidden" });
    assert.ok(await canvas.evaluate((el) => el === document.activeElement));
    assert.equal(await button("Close section").count(), 0);
    await press("Tab");
    const focused = () => page.evaluate(() => document.activeElement.getAttribute("aria-label"));
    assert.equal(await focused(), "Fit model to front view");
    await press("ArrowRight");
    assert.equal(await focused(), "Fit model to front right view");
    await press("ArrowUp");
    assert.equal(await focused(), "Fit model to top front right view");
    await press("Enter");
    assert.ok(await canvas.evaluate((el) => el === document.activeElement));
    await button("Projects").click();
    await page.getByRole("checkbox", { name: "Single-key shortcuts" }).uncheck();
    await page.locator(".projects-prefs input:not(:checked):enabled").waitFor();
    await press("Escape");
    await page.getByRole("dialog").waitFor({ state: "hidden" });
    await press("?");
    assert.ok(!(await dialog.isVisible()));
    await page.setViewportSize({ width: 320, height: 540 });
    await trigger.click();
    await dialog.getByText(/Single-key shortcuts are off/).waitFor();
    const notices = dialog.getByText("Third-party notices", { exact: true });
    await notices.click();
    const licenses = dialog.getByRole("region", { name: "Bundled viewer licenses" });
    await licenses.waitFor();
    const bundled = await licenses.innerText();
    for (const name of [
      "@fontsource-variable/inter",
      "@fontsource-variable/geist-mono",
      "camera-controls",
      "lucide-react",
      "react-dom",
      "react",
      "scheduler",
      "three",
    ])
      assert.ok(bundled.includes("## " + name + " - "), name);
    await licenses.focus();
    await licenses.press("End");
    assert.ok(await licenses.evaluate((el) => el.scrollWidth <= el.clientWidth + 1));
    await notices.click();
    assert.ok(await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth + 1));
    await menu.selectOption({ label: "Bottom back left" });
    await snapshot("phone");
    await button("Fit view").click();
    await dialog.waitFor({ state: "hidden" });
    await button("Fit model to bottom view").waitFor();
    assert.deepEqual(errors, []);
    assert.deepEqual(external, []);
  });
}
