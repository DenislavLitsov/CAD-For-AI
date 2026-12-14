import assert from "node:assert/strict";
import { PNG } from "pngjs";

// Exercise the visible cube controls, including paths around to the far side.
// The captured canvas contains the same overlaid controls as the user's view.
// Ignore those small rectangles and the pale background when finding the silhouette.
export function silhouette(image) {
  const { width, height, data } = PNG.sync.read(image);
  let minX = width,
    maxX = 0,
    minY = height,
    maxY = 0,
    count = 0;
  for (let y = 0; y < height; y++)
    for (let x = 0; x < width; x++) {
      if ((y < 180 && x > width - 158) || (y > height - 69 && Math.abs(x - width / 2) < 185)) continue;
      const i = 4 * (y * width + x);
      if (data[i] > 211 || data[i + 2] - data[i] < 8) continue;
      minX = Math.min(minX, x);
      maxX = Math.max(maxX, x);
      minY = Math.min(minY, y);
      maxY = Math.max(maxY, y);
      count++;
    }
  return {
    count,
    dx: (minX + maxX + 1 - width) / 2,
    dy: (minY + maxY + 1 - height) / 2,
    margins: [minX, width - maxX - 1, minY, height - maxY - 1],
  };
}

export async function assertCentered(page, canvas, button) {
  await button("Grid (G)").click();
  const cell = (direction) => page.locator('.vc-cell[data-key="' + direction.join(",") + '"]:visible').first();
  const coordinates = [-1, 0, 1];
  const check = async (key) => {
    const rect = await canvas.boundingBox();
    await page.mouse.move(rect.x + 4, rect.y + 4);
    const pixels = silhouette(await canvas.screenshot());
    const detail = key + " " + JSON.stringify(pixels);
    assert.ok(pixels.count > 3000, detail);
    assert.ok(Math.abs(pixels.dx) < 2.5 && Math.abs(pixels.dy) < 2.5, detail);
    assert.ok(Math.min(...pixels.margins) > 10, detail);
  };
  const home = [1, -1, 1];
  // Camera-controls applies setLookAt on the next animation frame. A stale
  // orientation can expose a different cell for the same shared edge.
  const settled = async (direction) => {
    const expected = direction
      .flatMap((sign, index) => {
        if (!sign) return [];
        const key = [0, 0, 0];
        key[index] = sign;
        return [key.join(",")];
      })
      .sort();
    await page.waitForFunction(
      (keys) => {
        const visible = [...document.querySelectorAll(".vc-cell.center")]
          .filter((el) => getComputedStyle(el).visibility === "visible")
          .map((el) => el.dataset.key)
          .sort();
        return visible.join("/") === keys.join("/");
      },
      expected,
      { timeout: 8000 },
    );
  };
  for (const projection of ["orthographic", "perspective"]) {
    if (projection === "perspective") await button("Orthographic projection").click();
    let total = 0;
    for (const x of coordinates)
      for (const y of coordinates)
        for (const z of coordinates) {
          const target = [x, y, z];
          if (!x && !y && !z) continue;
          await button("Home view").click();
          await settled(home);
          // If all target sides are hidden, rotate to a shared edge by keeping one home side.
          if (!target.some((n, i) => n === home[i])) {
            const via = [...target];
            const axis = via.findIndex((n) => !n);
            via[axis === -1 ? 0 : axis] = home[axis === -1 ? 0 : axis];
            await cell(via).click({ timeout: 5000 });
            await settled(via);
          }
          await cell(target).click({ timeout: 5000 });
          await settled(target);
          await check(projection + " " + target.join(","));
          total++;
        }
    assert.equal(total, 26);
    // A repeated click must also undo a pan when the camera is already aligned.
    const right = [1, 0, 0];
    await cell(right).click();
    await settled(right);
    const box = await canvas.boundingBox();
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    await page.mouse.down({ button: "right" });
    await page.mouse.move(box.x + box.width / 2 + 74, box.y + box.height / 2 - 35, { steps: 5 });
    await page.mouse.up({ button: "right" });
    await cell(right).click();
    await check("repeat right after pan");
    if (projection === "orthographic") {
      await page.setViewportSize({ width: 1000, height: 700 });
      await button("Close inspector").click();
      await cell([1, -1, 0]).click();
      await settled([1, -1, 0]);
      await cell([0, -1, 0]).click();
      await settled([0, -1, 0]);
      await check("front before showing inspector");
      await button("Inspector").click();
      await check("front after showing inspector");
      await page.setViewportSize({ width: 1280, height: 780 });
    }
  }
}
