// Exercise both real windows at their minimum sizes, with an isolated home.
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const { isAbsolute, join, relative } = require("node:path");
const { command, environment } = require("../out/main/engine");

async function settle(page) {
  await page.evaluate(async () => {
    await document.fonts.ready;
    await new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)));
  });
}

async function compact(t, app, page) {
  const view = await app.browserWindow(page);
  const minimum = await view.evaluate((win) => {
    const [width, height] = win.getMinimumSize();
    if (win.isMaximized()) win.unmaximize();
    win.setSize(width, height);
    return { width, height, sandbox: win.webContents.getLastWebPreferences().sandbox };
  });
  assert.equal(minimum.sandbox, true);
  assert.ok(minimum.width <= 481 && minimum.height <= 461, JSON.stringify(minimum));
  await settle(page);
  const size = await page.evaluate(() => [innerWidth, innerHeight, screen.availWidth, screen.availHeight]);
  t.diagnostic("Content and available screen in DIP " + JSON.stringify(size));
  assert.ok(size[0] <= size[2] + 1 && size[1] <= size[3] + 1);
}

async function shot(page, name) {
  if (process.env.CADFORAI_SCREENSHOTS)
    await page.screenshot({
      path: join(process.env.CADFORAI_SCREENSHOTS, "desktop-compact-" + name + ".png"),
    });
}

async function reachable(item) {
  await item.evaluate((node) => node.scrollIntoView({ block: "center", inline: "nearest" }));
  await settle(item.page());
  const state = await item.evaluate((el) => {
    const b = el.getBoundingClientRect();
    const shown = b.left >= -1 && b.right <= innerWidth + 1 && b.top >= -1 && b.bottom <= innerHeight + 1;
    return {
      shown,
      hit: el.contains(document.elementFromPoint(b.x + b.width / 2, b.y + b.height / 2)),
      target: [b.width, b.height],
      overflow: document.documentElement.scrollWidth - innerWidth,
    };
  });
  assert.ok(state.shown && state.hit && state.overflow <= 1, JSON.stringify(state));
  assert.ok(state.target[0] >= 24 && state.target[1] >= 24, JSON.stringify(state));
}

async function lastOption(page, select, name, undo = false) {
  await reachable(select);
  await select.click();
  const drawn = await select.evaluate((el) => {
    if (!el.matches(":open")) throw Error("Menu did not open");
    return getComputedStyle(el).appearance === "base-select";
  });
  if (drawn && undo) await page.keyboard.press("Control+z");
  await page.keyboard.press("End");
  await settle(page);
  await shot(page, name);
  if (drawn) {
    const status = await select.evaluate((el) => {
      const option = el.options[el.options.length - 1];
      const rect = option.getBoundingClientRect();
      return {
        last: document.activeElement === option,
        hit: [rect.top + 3, rect.bottom - 3].every((y) =>
          option.contains(document.elementFromPoint(rect.x + rect.width / 2, y)),
        ),
        visible:
          rect.x >= -1 && rect.right <= innerWidth + 1 && rect.top >= -1 && rect.bottom <= innerHeight + 1,
      };
    });
    assert.ok(status.last && status.hit && status.visible, name + " " + JSON.stringify(status));
  }
  await page.keyboard.press("Enter");
  assert.ok(await select.evaluate((el) => el.selectedIndex === el.options.length - 1));
  return drawn;
}

async function checkCompact(t, { app, page, home }, open) {
  const node = (id) => page.locator("#" + id);
  const title = "Compact project";
  await compact(t, app, page);
  await node("new").click();
  await node("name").fill(title);
  await reachable(node("name"));
  assert.ok((await node("name").boundingBox()).width > 175);
  await reachable(node("cancel"));
  await shot(page, "new");
  await node("cancel").click();
  await node("manage").click();
  await page.locator("#package > summary").click();
  for (const id of ["choose-kit", "checksum", "inspect"]) await reachable(node(id));
  await node("checksum").fill("invalid");
  assert.equal(await node("checksum").getAttribute("aria-invalid"), "true");
  await shot(page, "engine");
  await node("connection-title").click();
  if (await lastOption(page, node("client"), "client", true))
    assert.equal(await node("checksum").inputValue(), "invalid");
  assert.equal(await node("client").inputValue(), "generic");
  await node("client-controls").waitFor();
  await node("slicer-title").click();
  const picker = page.locator("#slicer-list button").first();
  await picker.waitFor();
  await reachable(picker);
  await node("new").click();
  await node("name").fill(title);
  const parent = await node("parent").innerText();
  const inside = relative(home, parent);
  assert.ok(inside && !isAbsolute(inside) && !inside.startsWith(".."));
  const project = await open(app, page.getByRole("button", { name: "Create project", exact: true }));
  await compact(t, app, project);
  const button = (name) => project.getByRole("button", { name, exact: true });
  const field = (name) => project.getByLabel(name, { exact: true });
  const text = (value) => project.getByText(value, { exact: true }).waitFor();
  const folder = join(parent, title);
  const save = (height) => {
    const data = execFileSync(
      command(),
      ["mesh.primitive", "shape=box", "size_mm=[22,18," + height + "]", "save_as=foot"],
      {
        cwd: folder,
        env: {
          ...environment(),
          HOME: home,
          USERPROFILE: home,
          CADFORAI_WORKSPACE: folder,
          LOCALAPPDATA: join(home, "local"),
          APPDATA: join(home, "roaming"),
          XDG_DATA_HOME: join(home, "data"),
          XDG_CACHE_HOME: join(home, "cache"),
          XDG_CONFIG_HOME: join(home, "config"),
          XDG_STATE_HOME: join(home, "state"),
        },
        windowsHide: true,
        timeout: 60000,
        encoding: "utf8",
      },
    );
    assert.ok(JSON.parse(data).ok);
  };
  if (!(await button("Close inspector").isVisible())) await button("Inspector").click();
  save(8);
  await text("8 mm");
  save(11);
  await text("11 mm");
  await button("Previous revision").click();
  await text("8 mm");
  await reachable(button("Follow latest"));
  await reachable(field("Model revision"));
  await shot(project, "revisions");
  await button("Follow latest").click();
  await text("11 mm");
  await button("Keyboard shortcuts").click();
  await lastOption(project, field("Model orientation"), "corner");
  assert.equal(await field("Model orientation").evaluate((el) => el.selectedIndex), 25);
  await button("Fit view").click();
  await button("Prepare print bed").click();
  await text("Layout fits");
  const x = field("X centre in mm");
  await x.fill("80");
  if (await lastOption(project, field("Part on bed"), "bed", true)) assert.equal(await x.inputValue(), "80");
  await button("Undo plate edit").click();
  await text("Layout fits");
  assert.equal(await x.inputValue(), "110");
  await button("Close print bed").click();
  await button("Slice").click();
  await text("Generic PLA preview");
  await lastOption(project, field("Infill"), "infill");
  assert.equal(await field("Infill").inputValue(), "100");
  await button("Close dialog").click();
  await shot(project, "model");
}

module.exports = { checkCompact };
