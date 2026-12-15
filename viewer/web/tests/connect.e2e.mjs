// Real browser and local viewer. All client settings are disposable stand-ins.
import assert from "node:assert/strict";
import { test } from "node:test";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdtempSync, mkdirSync, readFileSync, realpathSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";
import { build } from "vite";

test("review connection changes, stale previews and read-only fallbacks", { timeout: 150000 }, async (t) => {
  const web = fileURLToPath(new URL("../", import.meta.url));
  const win = process.platform === "win32";
  const cli =
    process.env.CADFORAI_COMMAND ||
    resolve(web, "../../.venv", win ? "Scripts/cadforai.exe" : "bin/cadforai");
  const home = realpathSync(mkdtempSync(join(tmpdir(), "cad-connect-")));
  const project = join(home, "Test project");
  const assets = join(home, "web");
  const client = join(home, ".cursor", "mcp.json");
  const original = '{"mcpServers":{"other":{"token":"confidential-test-value"}}}\r\n';
  let browser, server;
  t.after(async () => {
    await browser?.close();
    if (server?.exitCode === null) {
      const done = once(server, "exit");
      server.stdin.end();
      const timer = setTimeout(() => server.kill(), 10000);
      await done;
      clearTimeout(timer);
    }
    assert.equal(dirname(home), realpathSync(tmpdir()));
    rmSync(home, { recursive: true, force: true, maxRetries: 10, retryDelay: 200 });
  });
  mkdirSync(project);
  mkdirSync(dirname(client));
  writeFileSync(client, original);
  await build({ root: web, logLevel: "error", build: { outDir: assets, emptyOutDir: false } });
  const env = {
    ...process.env,
    HOME: home,
    USERPROFILE: home,
    APPDATA: join(home, "roaming"),
    LOCALAPPDATA: join(home, "local"),
    COPILOT_HOME: join(home, ".copilot"),
    CODEX_HOME: join(home, ".codex"),
    XDG_CACHE_HOME: join(home, "cache"),
    XDG_STATE_HOME: join(home, "state"),
    XDG_CONFIG_HOME: join(home, "config"),
    XDG_DATA_HOME: join(home, "data"),
    CADFORAI_WORKSPACE: project,
    CADFORAI_ALLOW_PLUGINS: "0",
    CADFORAI_ALLOW_SCRIPTS: "0",
    CADFORAI_DAEMON: "off",
  };
  delete env.FLATPAK_ID;
  server = spawn(cli, ["view", project, "--static", assets, "--no-open", "--json", "--lifeline"], {
    cwd: project,
    env,
    windowsHide: true,
  });
  const reader = createInterface({ input: server.stdout });
  const first = await Promise.race([
    once(reader, "line"),
    once(server, "exit").then(() => {
      throw Error("The isolated viewer failed to start.");
    }),
  ]);
  const { url } = JSON.parse(first[0]);
  browser = await chromium.launch({
    channel: process.env.CADFORAI_BROWSER || (win ? "msedge" : undefined),
    headless: true,
    args: ["--enable-unsafe-swiftshader"],
  });
  const page = await browser.newPage({ viewport: { width: 1280, height: 780 }, reducedMotion: "reduce" });
  const errors = [];
  const replies = [];
  page.on("response", (response) => {
    if (new URL(response.url()).pathname.includes("/api/v1/connect/"))
      replies.push(response.text().catch(() => ""));
  });
  page.on("pageerror", (error) => errors.push(String(error)));
  page.setDefaultTimeout(20000);
  await page.goto(url);
  const button = (name) => page.getByRole("button", { name, exact: true });
  const select = page.getByLabel("AI client", { exact: true });
  await button("Connect an AI").click();
  await select.selectOption("cursor");
  await button("Previous connections").click();
  await page.getByText(/No saved connections yet/).waitFor();
  await button("Hide backups").click();
  await button("Review setup").click();
  await button("Save connection").waitFor();
  assert.equal(readFileSync(client, "utf8"), original);
  assert(!(await page.getByText("confidential-test-value", { exact: false }).count()));
  await button("Cancel review").click();
  await button("Review setup").click();
  await button("Save connection").waitFor();
  const concurrent = original.replace('{"mcpServers"', '{"later":true,"mcpServers"');
  writeFileSync(client, concurrent);
  await button("Save connection").click();
  await page.getByText(/changed since review/).waitFor();
  assert.equal(readFileSync(client, "utf8"), concurrent);
  await button("Review setup").click();
  await button("Save connection").click();
  await page.getByText(/Settings saved\./).waitFor();
  const added = JSON.parse(readFileSync(client, "utf8"));
  assert.equal(added.mcpServers["cad-for-ai"].env.CADFORAI_ALLOW_SCRIPTS, "0");
  assert.equal(added.mcpServers.other.token, "confidential-test-value");
  assert.equal(added.later, true);
  await page.keyboard.press("Escape");
  await select.waitFor({ state: "hidden" });
  await page.setViewportSize({ width: 390, height: 700 });
  await button("Connect an AI").waitFor({ state: "hidden" });
  await button("Project panel").click();
  await button("Connect an AI").click();
  await select.selectOption("cursor");
  await button("Review removal").click();
  await button("Remove connection").waitFor();
  const dialog = page.getByRole("dialog", { name: "Connect an AI" });
  assert(await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth + 1));
  await button("Remove connection").click();
  await page.getByText(/Connection removed\./).waitFor();
  assert.equal(readFileSync(client, "utf8"), concurrent);
  const backup = page.getByLabel("Connection backup", { exact: true });
  const shot = async (label) => {
    if (process.env.CADFORAI_SCREENSHOTS)
      await page.screenshot({ path: join(process.env.CADFORAI_SCREENSHOTS, "connection-" + label + ".png") });
  };
  await button("Previous connections").click();
  await backup.waitFor();
  assert.equal(await backup.locator("option").count(), 2);
  await backup.selectOption({ index: 1 });
  await button("Review restore").click();
  await page.getByText("No change needed.").waitFor();
  assert.equal(await button("Restore connection").count(), 0);
  await button("Cancel review").click();
  await backup.selectOption({ index: 0 });
  for (const [width, height] of [[320, 480], [390, 700], [1280, 780]]) {
    await page.setViewportSize({ width, height });
    await backup.scrollIntoViewIfNeeded();
    assert.ok(await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth + 1));
    const stamp = page.locator("#connection-time");
    assert.ok(await stamp.evaluate((el) => !!el.innerText && el.scrollWidth <= el.clientWidth + 1));
    await shot("backups-" + width);
    await button("Review restore").click();
    await button("Restore connection").scrollIntoViewIfNeeded();
    assert.ok(await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth + 1));
    await shot("review-" + width);
    assert.equal(readFileSync(client, "utf8"), concurrent);
    await button("Cancel review").click();
  }
  await button("Review restore").click();
  await button("Restore connection").waitFor();
  const later = concurrent.replace('"later":true', '"later":false');
  writeFileSync(client, later);
  await button("Restore connection").click();
  await page.getByText(/changed since review/).waitFor();
  assert.equal(readFileSync(client, "utf8"), later);
  await button("Review restore").click();
  await button("Restore connection").click();
  await page.getByText(/Previous connection state restored/).waitFor();
  const restored = JSON.parse(readFileSync(client, "utf8"));
  assert.equal(restored.later, false);
  assert.equal(restored.mcpServers.other.token, "confidential-test-value");
  assert.deepEqual(restored.mcpServers["cad-for-ai"], added.mcpServers["cad-for-ai"]);
  await button("Previous connections").click();
  await backup.waitFor();
  assert.equal(await backup.locator("option").count(), 3);
  await button("Review restore").click();
  await button("Remove connection").click();
  await button("Review setup").waitFor();
  assert.deepEqual(JSON.parse(readFileSync(client, "utf8")), JSON.parse(later));
  writeFileSync(client, '{"mcpServers":{"cad-for-ai":{"command":"foreign-test-command"}}}');
  await button("Check again").click();
  await page.getByText("An unfamiliar entry uses this name").waitFor();
  assert.equal(await button("Review setup").count(), 0);
  assert.equal(await button("Review removal").count(), 0);
  assert.equal(await button("Previous connections").count(), 0);
  assert(!(await dialog.getByText(/foreign-test-command/).count()));
  await select.selectOption("generic");
  await page.getByLabel("Client settings").waitFor();
  await button("Show diagnostics").click();
  await page.getByText(/protocol=1/).waitFor();
  await page.keyboard.press("Escape");
  await dialog.waitFor({ state: "hidden" });
  assert.doesNotMatch((await Promise.all(replies)).join(""), /confidential-test-value|foreign-test-command/);
  assert.deepEqual(errors, []);
});
