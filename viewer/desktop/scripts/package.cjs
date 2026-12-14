// An unsigned archive for this host OS and architecture. No installer or publishing step.
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const { readFileSync, writeFileSync, existsSync, rmSync } = require("node:fs");
const { basename, join, relative, resolve } = require("node:path");
const pkg = require("../package.json");

const root = resolve(__dirname, "..");
const out = join(root, "out", "package");
const targets = {
  win32: { name: "win", folder: "win", binary: "CAD for AI.exe" },
  linux: { name: "linux", folder: "linux", binary: "cad-for-ai" },
  darwin: { name: "mac", folder: "mac", binary: "CAD for AI.app/Contents/MacOS/CAD for AI" },
};

function layout(os = process.platform, arch = process.arch) {
  assert(
    Object.hasOwn(targets, os) && ["x64", "arm64"].includes(arch),
    "Expected Windows, Linux or macOS on x64 or arm64.",
  );
  const t = targets[os];
  const platformDir = t.folder + (arch === "x64" ? "" : "-" + arch) + (os === "darwin" ? "" : "-unpacked");
  const folder = join(out, platformDir);
  const mac = os === "darwin";
  return {
    folder,
    binary: join(folder, t.binary),
    resources: join(folder, mac ? "CAD for AI.app/Contents/Resources" : "resources"),
    archive: join(out, "CAD_For_AI-" + pkg.version + "-" + t.name + "-" + arch + (os === "linux" ? ".tar.gz" : ".zip")),
  };
}

function options() {
  const { Platform, Arch } = require("electron-builder");
  const os = process.platform;
  const platform = { win32: Platform.WINDOWS, darwin: Platform.MAC, linux: Platform.LINUX }[os];
  const { archive } = layout();
  return {
    projectDir: root,
    targets: platform.createTarget([os === "linux" ? "tar.gz" : "zip"], Arch[process.arch]),
    publish: "never",
    config: {
      appId: "dev.cad-for-ai.desktop",
      artifactName: basename(archive),
      directories: { output: relative(root, out), buildResources: "build" },
      electronDist: join(root, "node_modules", "electron", "dist"),
      asar: true,
      // Never sweep the checkout or a generated package into the app.
      files: ["out/main/{diagnostics,engine,main,security,setup}.js", "package.json"],
      extraResources: [
        { from: "../..", to: "legal", filter: ["LICENSE", "NOTICE"] },
        { from: "build/icon.svg", to: "icon.svg" },
        { from: "SETUP.md", to: "SETUP.md" },
      ],
      publish: null,
      npmRebuild: false,
      afterPack: async () => {
        // electronDist points to a developer runtime, which can include Electron's welcome app.
        rmSync(join(layout().resources, "default_app.asar"), { force: true });
      },
      win: { icon: "build/icon.svg", signExecutable: false },
      mac: { icon: "build/icon.svg", identity: null, category: "public.app-category.graphics-design" },
      linux: { icon: "build/icon.svg", executableName: "cad-for-ai", category: "Graphics" },
      electronFuses: {
        runAsNode: false,
        enableNodeOptionsEnvironmentVariable: false,
        enableNodeCliInspectArguments: false,
        enableEmbeddedAsarIntegrityValidation: os !== "linux",
        onlyLoadAppFromAsar: true,
        grantFileProtocolExtraPrivileges: false,
        resetAdHocDarwinSignature: false,
      },
    },
  };
}

async function verify({ binary, resources, archive } = layout()) {
  const { getCurrentFuseWire, FuseV1Options: key, FuseState } = await import("@electron/fuses");
  const { listPackage, extractFile } = await import("@electron/asar");
  for (const file of [
    binary,
    archive,
    join(resources, "legal", "LICENSE"),
    join(resources, "legal", "NOTICE"),
    join(resources, "icon.svg"),
    join(resources, "SETUP.md"),
  ]) {
    assert.ok(existsSync(file), "Missing " + file);
  }
  const fuses = await getCurrentFuseWire(binary);
  for (const name of [
    "RunAsNode",
    "EnableNodeOptionsEnvironmentVariable",
    "EnableNodeCliInspectArguments",
    "GrantFileProtocolExtraPrivileges",
  ]) {
    assert.equal(fuses[key[name]], FuseState.DISABLE, name);
  }
  assert.equal(fuses[key.OnlyLoadAppFromAsar], FuseState.ENABLE);
  if (process.platform !== "linux") assert.equal(fuses[key.EnableEmbeddedAsarIntegrityValidation], FuseState.ENABLE);
  const asar = join(resources, "app.asar");
  assert.ok(!existsSync(join(resources, "default_app.asar")));
  const entries = listPackage(asar).map((p) => p.replaceAll("\\", "/").replace(/^\//, ""));
  assert.deepEqual(entries.sort(), [
    "out",
    "out/main",
    "out/main/diagnostics.js",
    "out/main/engine.js",
    "out/main/main.js",
    "out/main/security.js",
    "out/main/setup.js",
    "package.json",
  ]);
  assert.equal(JSON.parse(extractFile(asar, "package.json").toString()).version, pkg.version);
  return createHash("sha256").update(readFileSync(archive)).digest("hex");
}

async function build() {
  process.env.USE_HARD_LINKS = "false";
  for (const name of Object.keys(process.env)) {
    if (/^(?:CSC_|WIN_CSC_|APPLE_|GH_TOKEN$|GITHUB_TOKEN$)/i.test(name)) delete process.env[name];
  }
  process.env.CSC_IDENTITY_AUTO_DISCOVERY = "false";
  require("electron"); // Resolve the pinned host runtime before using its distribution directory.
  await require("electron-builder").build(options());
  const digest = await verify();
  const { archive } = layout();
  writeFileSync(archive + ".sha256", digest + "  " + basename(archive) + "\n");
  console.log("Verified", archive, digest);
}

module.exports = { layout, options, verify };
if (require.main === module)
  build().catch((error) => {
    console.error(error);
    process.exitCode = 1;
  });
