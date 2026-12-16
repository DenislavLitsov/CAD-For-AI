const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const { mkdtempSync, readFileSync, rmSync, statSync, writeFileSync, mkdirSync } = require("node:fs");
const { tmpdir } = require("node:os");
const { join } = require("node:path");
const test = require("node:test");
const { appRun, desktopEntry, desktopID, installEntry } = require("../scripts/linux.cjs");
const { graphicsArgs } = require("./graphics.cjs");
const pkg = require("../package.json");

test("Linux desktop name, window class and each launch command match", () => {
  assert.equal(pkg.desktopName, desktopID + ".desktop");
  assert.match(desktopID, /^[A-Za-z][\w-]*(\.[A-Za-z][\w-]*){2,}$/);
  for (const image of [true, false]) {
    const exec = image ? "AppRun %U" : '"/opt/CAD for AI/cad-for-ai" %U';
    const entry = [
      "[Desktop Entry]",
      "Name=CAD for AI",
      "Type=Application",
      "Icon=cad-for-ai",
      "StartupWMClass=" + desktopID,
      "Exec=" + exec,
      "",
    ].join("\n");
    assert.equal(desktopEntry(entry, image), "cad-for-ai");
    for (const invalid of [
      entry.replace("%U", "--no-sandbox %U"),
      entry.replace("%U", "--other %U"),
      entry.replace(desktopID, "CAD for AI"),
      entry.replace("Icon=cad-for-ai", "Icon=/other"),
      entry + "Exec=another-program\n",
    ]) {
      assert.throws(() => desktopEntry(invalid, image));
    }
  }
});

test("app packaging keeps the AppImage entry explicit and never adds browser flags", () => {
  assert.match(appRun, /^#!\/bin\/sh\n/);
  assert.match(appRun, /exec "\$APPDIR\/cad-for-ai" "\$@"\n$/);
  assert.doesNotMatch(appRun, /no-sandbox|disable-.*sandbox|unshare/);
  assert.deepEqual(graphicsArgs({}), []);
  assert.deepEqual(graphicsArgs({ CADFORAI_TEST_SOFTWARE_GL: "app data" }), []);
  assert.deepEqual(graphicsArgs({ CADFORAI_TEST_SOFTWARE_GL: "1" }), [
    "--use-gl=angle",
    "--use-angle=swiftshader",
  ]);
});

test(
  "AppRun uses its own folder and preserves arguments and working directory",
  { skip: process.platform !== "linux" },
  (t) => {
    const temp = mkdtempSync(join(tmpdir(), "app-image-"));
    t.after(() => rmSync(temp, { recursive: true, force: true }));
    const root = join(temp, "CAD user's copy");
    mkdirSync(root);
    installEntry(root);
    const entry = join(root, "AppRun");
    assert.equal(readFileSync(entry, "utf8"), appRun);
    assert.throws(() => installEntry(root), { code: "EEXIST" });
    assert.ok(statSync(entry).mode & 0o100);
    const command = join(root, "cad-for-ai");
    writeFileSync(command, '#!/bin/sh\nprintf "%s\\n" "$APPDIR" "$PWD" "$@"\n', { mode: 0o755 });
    const args = ["model.stl", "folder & name", "hinge's test", "Кришка", "", "$HOME"];
    const output = execFileSync(entry, args, {
      cwd: temp,
      encoding: "utf8",
      env: { ...process.env, APPDIR: "/should/not/be/used" },
      timeout: 4000,
    });
    assert.deepEqual(output.split("\n"), [root, temp, ...args, ""]);
  },
);
