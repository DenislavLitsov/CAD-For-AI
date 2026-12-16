// Linux package checks read both distributions without starting their programs.
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const { mkdtempSync, readFileSync, rmSync, writeFileSync } = require("node:fs");
const { tmpdir } = require("node:os");
const { join } = require("node:path");
const pkg = require("../package.json");

const desktopID = pkg.desktopName.replace(/\.desktop$/, "");
const appRun = `#!/bin/sh
set -eu
APPDIR=$(CDPATH= cd -P -- "$(dirname -- "$0")" && pwd -P)
export APPDIR
export LD_LIBRARY_PATH="$APPDIR/usr/lib\${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
exec "$APPDIR/cad-for-ai" "$@"
`;

function installEntry(folder) {
  // The pinned AppImage packer copies the application after preparing its
  // default AppRun. Our entry always keeps Chromium's process sandbox.
  writeFileSync(join(folder, "AppRun"), appRun, { flag: "wx", mode: 0o755 });
}

function desktopEntry(source, appImage) {
  const values = new Map();
  for (const line of source.split(/\r?\n/)) {
    if (!line || line.startsWith("#") || line === "[Desktop Entry]") continue;
    const eq = line.indexOf("=");
    assert.ok(eq > 0, "Invalid desktop entry line");
    const key = line.slice(0, eq);
    assert.ok(!values.has(key), "Duplicate desktop property " + key);
    values.set(key, line.slice(eq + 1));
  }
  assert.equal(values.get("Name"), pkg.productName);
  assert.equal(values.get("Type"), "Application");
  assert.equal(values.get("StartupWMClass"), desktopID);
  assert.equal(values.get("Exec"), appImage ? "AppRun %U" : '"/opt/CAD for AI/cad-for-ai" %U');
  const icon = values.get("Icon");
  assert.ok(icon === "cad-for-ai" || icon === desktopID, "Unexpected desktop icon");
  return icon;
}

async function verifyLinuxInstallers({ artifacts, resources }) {
  const deb = artifacts.find((name) => name.endsWith(".deb"));
  const appImage = artifacts.find((name) => name.endsWith(".AppImage"));
  const asar = readFileSync(join(resources, "app.asar"));
  const icon = readFileSync(join(resources, "icon.svg"));
  const tool = await require("app-builder-lib/out/toolsets/7zip").getPath7za();
  const extract = (name) =>
    execFileSync(tool, ["x", "-so", "-tSquashFS", "-spd", appImage, name], {
      maxBuffer: 8 * 1024 * 1024,
      timeout: 90000,
    });
  const imageIcon = desktopEntry(extract(pkg.desktopName).toString("utf8"), true);
  assert.equal(extract("AppRun").toString("utf8"), appRun, "Unexpected AppImage startup script");
  assert.ok(extract("resources/app.asar").equals(asar), "Unexpected packaged app inside AppImage");
  assert.ok(extract("resources/icon.svg").equals(icon), "Missing AppImage icon");
  assert.ok(extract(imageIcon + ".svg").length > 0, "Missing desktop icon inside AppImage");

  const root = mkdtempSync(join(tmpdir(), "cad-deb-check-"));
  try {
    execFileSync("dpkg-deb", ["--extract", deb, root], { timeout: 90000 });
    const text = readFileSync(join(root, "usr/share/applications", pkg.desktopName), "utf8");
    const debIcon = desktopEntry(text, false);
    assert.ok(
      readFileSync(join(root, "usr/share/icons/hicolor/scalable/apps", debIcon + ".svg")).length > 0,
      "Missing Debian desktop icon",
    );
    const bundled = join(root, "opt", pkg.productName, "resources");
    assert.ok(
      readFileSync(join(bundled, "app.asar")).equals(asar),
      "Unexpected packaged app inside Debian file",
    );
    assert.ok(readFileSync(join(bundled, "icon.svg")).equals(icon), "Missing Debian icon");
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
}

module.exports = { appRun, desktopEntry, desktopID, installEntry, verifyLinuxInstallers };
