// Unsigned native distributions for the current host. No signing, publication or installation.
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const { execFileSync } = require("node:child_process");
const { readFileSync, writeFileSync, existsSync, rmSync, statSync, readdirSync } = require("node:fs");
const { basename, join, relative, resolve } = require("node:path");
const pkg = require("../package.json");
const linux = require("./linux.cjs");

const root = resolve(__dirname, "..");
const output = (installer) => join(root, "out", installer ? "installer" : "package");
const allowed = require("./package-files.json");

// The build and the archive check use the same explicit list. Check it
// independently against the source tree before accepting an incomplete app.
function checkModules(sources = readdirSync(join(root, "src"), { recursive: true })) {
  const compiled = sources
    .filter((name) => name.endsWith(".ts") && !name.endsWith(".d.ts"))
    .map((name) => "out/" + name.replaceAll("\\", "/").replace(/\.ts$/, ".js"));
  const included = allowed.filter((name) => name.startsWith("out/"));
  assert.deepEqual(compiled.sort(), included.sort(), "Review the desktop package module list");
}
const targets = {
  win32: { name: "win", folder: "win", binary: "CAD for AI.exe" },
  linux: { name: "linux", folder: "linux", binary: "cad-for-ai" },
  darwin: { name: "mac", folder: "mac", binary: "CAD for AI.app/Contents/MacOS/CAD for AI" },
};

function layout(os = process.platform, arch = process.arch, installer = false) {
  assert(
    Object.hasOwn(targets, os) && ["x64", "arm64"].includes(arch),
    "Expected Windows, Linux or macOS on x64 or arm64.",
  );
  const t = targets[os];
  const out = output(installer);
  const platformDir = t.folder + (arch === "x64" ? "" : "-" + arch) + (os === "darwin" ? "" : "-unpacked");
  const folder = join(out, platformDir);
  const mac = os === "darwin";
  const prefix = "CAD_For_AI-" + pkg.version + "-" + t.name + "-";
  const artifacts = installer
    ? os === "win32"
      ? [prefix + arch + ".exe"]
      : os === "darwin"
        ? [prefix + arch + ".dmg", prefix + arch + ".zip"]
        : [
            prefix + (arch === "x64" ? "amd64" : "arm64") + ".deb",
            prefix + (arch === "x64" ? "x86_64" : "arm64") + ".AppImage",
          ]
    : [prefix + arch + (os === "linux" ? ".tar.gz" : ".zip")];
  return {
    folder,
    binary: join(folder, t.binary),
    resources: join(folder, mac ? "CAD for AI.app/Contents/Resources" : "resources"),
    archive: join(out, artifacts[0]),
    artifacts: artifacts.map((name) => join(out, name)),
  };
}

function options(installer = false) {
  const { Platform, Arch } = require("electron-builder");
  const os = process.platform;
  const platform = { win32: Platform.WINDOWS, darwin: Platform.MAC, linux: Platform.LINUX }[os];
  const { archive, resources, artifacts } = layout(os, process.arch, installer);
  const targets = installer
    ? { win32: ["nsis"], darwin: ["dmg", "zip"], linux: ["deb", "AppImage"] }[os]
    : [os === "linux" ? "tar.gz" : "zip"];
  return {
    projectDir: root,
    targets: platform.createTarget(targets, Arch[process.arch]),
    publish: "never",
    config: {
      appId: os === "linux" ? linux.desktopID : "dev.cad-for-ai.desktop",
      artifactName: installer ? basename(archive).replace(/\.[^.]+$/, ".${ext}") : basename(archive),
      directories: { output: relative(root, output(installer)), buildResources: "build" },
      electronDist: join(root, "node_modules", "electron", "dist"),
      asar: true,
      // Never sweep the checkout or a generated package into the app.
      // The builder normalizes this array in place. Keep the independent readback list intact.
      files: [...allowed],
      extraResources: [
        { from: "../..", to: "legal", filter: ["LICENSE", "NOTICE"] },
        { from: "build/icon.svg", to: "icon.svg" },
        { from: "SETUP.md", to: "SETUP.md" },
      ],
      publish: null,
      npmRebuild: false,
      afterPack: async ({ appOutDir }) => {
        // electronDist points to a developer runtime, which can include Electron's welcome app.
        rmSync(join(resources, "default_app.asar"), { force: true });
        if (os === "linux" && installer) linux.installEntry(appOutDir);
      },
      win: { icon: "build/icon.svg", signExecutable: false },
      nsis: {
        oneClick: true,
        perMachine: false,
        allowElevation: false,
        runAfterFinish: false,
        packElevateHelper: false,
        deleteAppDataOnUninstall: false,
        differentialPackage: false,
        createDesktopShortcut: true,
      },
      mac: { icon: "build/icon.svg", identity: null, category: "public.app-category.graphics-design" },
      linux: {
        icon: "build/icon.svg",
        executableName: "cad-for-ai",
        syncDesktopName: true,
        category: "Graphics",
        maintainer: "CAD_For_AI contributors",
        synopsis: "Local CAD viewer with Python and MCP integration",
      },
      ...(os === "linux" && installer
        ? {
            deb: { artifactName: basename(artifacts[0]) },
            appImage: { artifactName: basename(artifacts[1]), executableArgs: [] },
          }
        : {}),
      extraMetadata: { homepage: "https://github.com/DenislavLitsov/CAD-For-AI" },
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
  checkModules();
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
  assert.deepEqual(entries.sort(), ["out", "out/main", "out/preload", "pages", ...allowed].sort());
  for (const file of allowed) {
    if (file === "package.json") continue; // electron-builder rewrites package metadata.
    const bytes = extractFile(asar, join(...file.split("/")));
    assert.ok(bytes.equals(readFileSync(join(root, file))), "Stale application file " + file);
  }
  const metadata = JSON.parse(extractFile(asar, "package.json").toString());
  assert.equal(metadata.version, pkg.version);
  if (process.platform === "linux") assert.equal(metadata.desktopName, pkg.desktopName);
  return createHash("sha256").update(readFileSync(archive)).digest("hex");
}

async function checkInstallerPayload({ archive, folder, resources }) {
  // The host packager's pinned 7za can read the NSIS payload without launching the installer.
  const tool = await require("app-builder-lib/out/toolsets/7zip").getPath7za();
  const run = (...args) => execFileSync(tool, args, { windowsHide: true, timeout: 120000, maxBuffer: 4 * 1024 * 1024 });
  const contents = run("l", "-slt", "-ba", archive)
    .toString("utf8")
    .split(/\r?\n/)
    .filter((line) => line.startsWith("Path = "))
    .map((line) => line.slice(7));
  assert.deepEqual(contents.sort(), readdirSync(folder, { recursive: true }).sort());
  const asar = join(resources, "app.asar");
  assert.ok(
    run("x", "-so", archive, relative(folder, asar)).equals(readFileSync(asar)),
    "Unexpected application inside NSIS.",
  );
}

function checkSize(bytes, windowsInstaller) {
  assert.ok(Number.isSafeInteger(bytes) && bytes > 1024 * 1024, "Unexpectedly small desktop package");
  if (windowsInstaller) assert.ok(bytes <= 150_000_000, "Windows installer exceeds 150 MB");
}

async function checkArtifacts(installer, write = false) {
  const plan = layout(process.platform, process.arch, installer);
  const reports = [];
  if (installer && process.platform === "win32") await checkInstallerPayload(plan);
  if (installer && process.platform === "linux") await linux.verifyLinuxInstallers(plan);
  for (const archive of plan.artifacts) {
    const bytes = statSync(archive).size;
    checkSize(bytes, installer && process.platform === "win32");
    const digest = await verify({ ...plan, archive });
    const line = digest + "  " + basename(archive) + "\n";
    if (write) writeFileSync(archive + ".sha256", line);
    else assert.equal(readFileSync(archive + ".sha256", "utf8"), line);
    reports.push(line);
    console.log("Verified", archive, digest, bytes, "bytes");
  }
  const sums = join(output(installer), "SHA256SUMS.txt");
  if (write) writeFileSync(sums, reports.join(""));
  else assert.equal(readFileSync(sums, "utf8"), reports.join(""));
}

async function build(installer) {
  checkModules();
  process.env.USE_HARD_LINKS = "false";
  for (const name of Object.keys(process.env)) {
    if (/^(?:CSC_|WIN_CSC_|APPLE_|GH_TOKEN$|GITHUB_TOKEN$)/i.test(name)) delete process.env[name];
  }
  process.env.CSC_IDENTITY_AUTO_DISCOVERY = "false";
  require("electron"); // Resolve the pinned host runtime before using its distribution directory.
  await require("electron-builder").build(options(installer));
  await checkArtifacts(installer, true);
}

module.exports = { layout, options, verify, checkSize, checkModules, checkArtifacts };
const installer = process.argv.includes("--installer");
if (require.main === module)
  (process.argv.includes("--verify") ? checkArtifacts(installer) : build(installer)).catch((error) => {
    console.error(error);
    // Some packaging helpers register exit handlers. Report verification failures explicitly.
    process.exit(1);
  });
