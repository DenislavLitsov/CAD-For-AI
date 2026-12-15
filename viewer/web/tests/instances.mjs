import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdirSync } from "node:fs";
import { join } from "node:path";
import { createInterface } from "node:readline";
import { test } from "node:test";

export function testInstances(openViewer) {
  test("review and stop only the selected browser viewer from Projects", { timeout: 95000 }, async (t) => {
    const { page, button, root, cli, opts, run, errors, external } = await openViewer(t, true);
    const name = "Спільний проєкт · a very long project name for viewer checks";
    const second = join(root, name);
    mkdirSync(second);
    const child = spawn(cli, ["view", "--json", "--lifeline", second], opts);
    const done = once(child, "exit");
    const lines = createInterface({ input: child.stdout });
    try {
      const first = await Promise.race([
        once(lines, "line"),
        done.then(() => {
          throw Error("Peer startup failed");
        }),
      ]);
      const { id } = JSON.parse(first[0]);
      const dialog = page.getByRole("dialog", { name: "Running viewers" });
      await page
        .getByRole("dialog", { name: "Projects" })
        .getByRole("button", { name: "Running viewers" })
        .click();
      const stop = dialog.getByRole("button", { name: "Stop " + name, exact: true });
      await stop.waitFor();
      assert.equal(await dialog.getByRole("listitem").count(), 2);
      assert.equal(await dialog.getByRole("button", { name: "Stop idle (0)" }).isDisabled(), true);
      for (const [width, height] of [
        [1280, 780],
        [660, 375],
        [390, 680],
        [320, 480],
      ]) {
        await page.setViewportSize({ width, height });
        await stop.scrollIntoViewIfNeeded();
        await stop.click({ trial: true });
        assert.ok(
          await dialog.evaluate(
            (el) =>
              el.clientWidth >= el.scrollWidth - 1 && el.getBoundingClientRect().bottom <= innerHeight + 1,
          ),
        );
        if (process.env.CADFORAI_SCREENSHOTS)
          await page.screenshot({
            path: join(process.env.CADFORAI_SCREENSHOTS, "viewers-" + width + ".png"),
          });
      }
      await stop.click();
      assert.equal(await button("Cancel").evaluate((b) => b === document.activeElement), true);
      await page.keyboard.press("Escape");
      await stop.waitFor();
      assert.equal(child.exitCode, null);
      await stop.click();
      await button("Confirm stop").click();
      await dialog.getByText("Stop requested for 1.", {exact:true}).waitFor();
      assert.equal((await done)[0], 0);
      assert.ok(!run("view", "--list", "--json").viewers.some((v) => v.id === id));
      await button("Refresh").click();
      await dialog.getByText("This viewer").waitFor();
      await dialog.getByRole("button", { name: "Stop this viewer" }).click();
      await button("Confirm stop").click();
      await page.getByRole("heading", { name: "Viewer stopped" }).waitFor();
      assert.equal(await page.evaluate(() => sessionStorage.getItem("viewer-session")), null);
      assert.deepEqual(errors, []);
      assert.deepEqual(external, []);
    } finally {
      if (child.exitCode === null) {
        child.stdin.end();
        const kill = setTimeout(() => child.kill(), 12000);
        await done;
        clearTimeout(kill);
      }
    }
  });

  test(
    "running viewers protects an unsaved review note and a second attached tab",
    { timeout: 95000 },
    async (t) => {
      const { page, button, canvas, save, run, cwd, text, errors } = await openViewer(t);
      await text("Watching");
      save(9);
      await text("9 mm");
      await canvas.click();
      await button("Add a note").click();
      const draft = page.getByLabel("Note text");
      await draft.fill("Keep my unsaved question.");
      await button("Projects").click();
      const open = page
        .getByRole("dialog", { name: "Projects" })
        .getByRole("button", { name: "Running viewers" });
      await open.click();
      await text("Save or discard the draft first");
      assert.equal(await button("Stop this viewer").count(), 0);
      await page.keyboard.press("Escape");
      await button("Close projects").click();
      assert.equal(await draft.inputValue(), "Keep my unsaved question.");
      await draft.fill("");
      const link = run("view", "--reuse", cwd, "--json");
      assert.ok(link.reused);
      const other = await page.context().newPage();
      await other.goto(link.url);
      await other.getByText("Watching", { exact: true }).waitFor();
      await button("Projects").click();
      await open.click();
      await text("In use by another tab");
      assert.equal(await button("Stop this viewer").count(), 0);
      const preview = run("view", "--stop-all", "--yes", "--json");
      assert.equal(preview.viewers.length, 1);
      assert.equal(preview.viewers[0].status, "connected");
      await other.close();
      assert.deepEqual(errors, []);
    },
  );
}
