const assert = require("node:assert/strict");
const test = require("node:test");
const { join, resolve } = require("node:path");
const { writeFileSync } = require("node:fs");
const { pairedSlicers, validSlicer, slicerDetails } = require("../out/main/slicers");
const { fixture, sha } = require("./kit.cjs");

for (const id of ["orca", "prusa"]) {
  test(id + " selection sends only an approved file and fingerprint, never tool arguments", async (t) => {
    const { data, folder } = fixture(t);
    const name =
      (id === "orca" ? "orca-slicer" : "prusa-slicer-console") + (process.platform === "win32" ? ".exe" : "");
    const file = join(folder, name);
    const record = join(data, "slicer-" + id + ".json");
    const key = "CADFORAI_VIEWER_" + id.toUpperCase() + "_";
    const env = { ANY: "unchanged" };
    assert.deepEqual(pairedSlicers(data, env), env);
    assert.ok(validSlicer(id, file));
    for (const incorrect of [
      name,
      resolve(folder, "other.exe"),
      file + " --load",
      join(folder, "%local%", name),
      join(folder, "$x", name),
      "https://invalid/" + name,
      "//network/file/" + name,
    ])
      assert.ok(!validSlicer(id, incorrect));
    writeFileSync(file, "before");
    const row = {
      cadforai: 1,
      slicer: id,
      file,
      version: "2.4.2",
      tested: true,
      sha256: sha("before"),
      args: ["ignore"],
    };
    writeFileSync(record, JSON.stringify(row));
    const info = async () => (await slicerDetails(data, env)).find((v) => v.id === id);
    assert.equal((await info()).state, "paired");
    assert.deepEqual(pairedSlicers(data, env), { ...env, [key + "EXE"]: file, [key + "SHA256"]: row.sha256 });
    const explicit = { [key + "EXE"]: "other" };
    assert.deepEqual(pairedSlicers(data, explicit), explicit);
    writeFileSync(file, "after!");
    assert.equal((await info()).state, "changed");
    assert.equal(pairedSlicers(data, env)[key + "SHA256"], row.sha256);
    writeFileSync(record, "{");
    assert.equal((await info()).state, "invalid");
    assert.equal(pairedSlicers(data, env)[key + "EXE"], "");
  });
}
