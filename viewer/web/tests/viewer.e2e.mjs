// Runs against a real CLI child with an isolated home, project, cache and browser context.
import assert from "node:assert/strict";
import { test } from "node:test";
import { execFileSync, spawn } from "node:child_process";
import { once } from "node:events";
import { existsSync, mkdtempSync, mkdirSync, rmSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { createInterface } from "node:readline";
import { PNG } from "pngjs";
import { chromium, firefox, webkit } from "playwright";
import { assertCentered } from "./centering.mjs";
import { testKeyboardHelp } from "./shortcuts.mjs";
import { testPrintPlate } from "./printPlate.mjs";
import { testSavedViews } from "./views.mjs";
import { testCommands } from "./commands.mjs";
import { testLoading } from "./loading.mjs";
import { testBackgroundJobs } from "./background.mjs";
import { testPerformance } from "./performance.mjs";
import { testInstances } from "./instances.mjs";
import { testAccessibility } from "./accessibility.mjs";
import { testLiveReview } from "./liveReview.mjs";
import { testFields } from "./solverField.mjs";
import { testAppearance } from "./appearance.mjs";
import { testControls } from "./controls.mjs";
import { testAccessories } from "./accessories.mjs";

testKeyboardHelp(openViewer);
testAccessories(openViewer);
testPrintPlate(openViewer);
testSavedViews(openViewer);
testCommands(openViewer);
testLoading(openViewer);
testBackgroundJobs(openViewer);
testPerformance(openViewer);
testInstances(openViewer);
testAccessibility(openViewer);
testLiveReview(openViewer);
testFields(openViewer);
testAppearance(openViewer);
testControls(openViewer, process.env.CADFORAI_CROSS_BROWSER === "1" ? [chromium, firefox, webkit] : [chromium]);

test("ambient occlusion shades stationary recesses and preserves the geometry and selection", {timeout:140000}, async t=>{
  const {page,button,canvas,errors,external,sample}=await openViewer(t,false,()=>{
    window.draws=0;
    for(const name of ["drawArrays","drawElements"]){
      const proto=WebGL2RenderingContext.prototype;
      const draw=proto[name];
      proto[name]=function(...args){window.draws++;return draw.apply(this,args);};
    }
  });
  const shader=[];
  page.on("console",msg=>{if(msg.type()==="error"&&/WebGL|shader/i.test(msg.text()))shader.push(msg.text());});
  await sample();
  const checkbox=page.getByRole("checkbox",{name:"Ambient occlusion",exact:true});
  const hinge=page.getByRole("slider",{name:"hinge",exact:true});
  // Wait for the contact shadow and the idle shading delay plus a submitted frame.
  const capture=async (name)=>{
    await page.mouse.move(4,4);
    await page.waitForTimeout(360);
    const png=await canvas.screenshot({...(process.env.CADFORAI_SCREENSHOTS?{path:join(process.env.CADFORAI_SCREENSHOTS,"ambient-"+name+".png")}:{})});
    return PNG.sync.read(png);
  };
  const darker=(a,b)=>{
    assert.equal(a.width,b.width);assert.equal(a.height,b.height);
    let dark=0,light=0;
    for(let i=0;i<a.data.length;i+=4){
      const delta=a.data[i]+a.data[i+1]+a.data[i+2]-b.data[i]-b.data[i+1]-b.data[i+2];
      if(delta>12)dark++;
      if(delta< -12)light++;
    }
    return {dark,light};
  };
  await checkbox.uncheck();
  const before=await capture("before");
  await checkbox.check();
  const after=await capture("after");
  assert.deepEqual(shader,[]);
  const diff=darker(before,after);
  t.diagnostic("Stationary lighting "+JSON.stringify(diff));
  assert.ok(diff.dark>300 && diff.light<100);
  const idle=await page.evaluate(()=>window.draws);
  await page.waitForTimeout(270);
  assert.equal(await page.evaluate(()=>window.draws),idle);
  await hinge.press("End");
  assert.equal(await hinge.inputValue(),"110");
  await button("Orthographic projection").click();
  const updated=await capture("ortho");
  await checkbox.uncheck();
  const plain=await capture("ortho-plain");
  assert.ok(darker(plain,updated).dark>300);
  await button("X-ray (X)").click();
  const transparent=await capture("xray");
  await checkbox.check();
  const stillTransparent=await capture("xray-lit");
  assert.ok(darker(transparent,stillTransparent).dark<100);
  await button("X-ray (X)").click();
  await button("Home view").click();
  await button("Isolate base").click();
  await button("Fit model").click();
  await canvas.click();
  await button("Add a note").waitFor();
  assert.deepEqual(shader,[]);
  assert.deepEqual(errors,[]);
  assert.deepEqual(external,[]);
});

test(
  "motion review opens the measured contact and both endpoints of an unresolved interval",
  { timeout: 125000 },
  async (t) => {
    const { page, run, text, button, errors, external } = await openViewer(t);
    await text("Watching");
    const parts = { rail: "fixture:cube", slide: "fixture:cube" };
    const slide = [
      [1, 0, 0, 0],
      [0, 1, 0, 0],
      [0, 0, 1, 10],
      [0, 0, 0, 1],
    ];
    const joints = [
      { name: "travel", kind: "prismatic", parent: "rail", child: "slide", axis: "+x", range_mm: [0, 4] },
    ];
    assert.ok(
      run(
        "asm.create",
        "parts=" + JSON.stringify(parts),
        "placements=" + JSON.stringify({ slide }),
        "joints=" + JSON.stringify(joints),
        "save_as=rig",
      ).ok,
    );
    const position = page.getByRole("slider", { name: "travel", exact: true });
    await position.waitFor();
    await position.press("End");
    assert.equal(await position.inputValue(), "4");
    let sweep;
    try {
      sweep = run("asm.sweep", "asm=rig@v1", "joint=travel", "step_mm=1");
    } catch (error) {
      // An incomplete clearance check has a nonzero CLI exit but a valid report.
      assert.equal(error.status, 1);
      sweep = JSON.parse(error.stdout);
    }
    assert.ok(sweep.ok);
    assert.equal(sweep.verdict, "incomplete");
    assert.equal(sweep.data.unresolved_intervals, 32);
    const checks = page.getByRole("navigation").getByRole("button", { name: "Checks", exact: true });
    await checks.click();
    const report = page.getByRole("button", { name: /^asm\.sweep/ });
    await report.click();
    await text("32 unresolved intervals");
    await text("Largest joint step · 0.125 mm");
    await text("Contact pair · rail / slide");
    const first = button("Show first contact");
    await first.click();
    assert.equal(await position.inputValue(), "0");
    await checks.click();
    await button("Show interval end").click();
    assert.equal(await position.inputValue(), "0.125");
    await checks.click();
    await button("Show interval start").scrollIntoViewIfNeeded();
    if (process.env.CADFORAI_SCREENSHOTS)
      await page.screenshot({ path: join(process.env.CADFORAI_SCREENSHOTS, "motion-review.png") });
    await button("Show interval start").click();
    assert.equal(await position.inputValue(), "0");
    await page.setViewportSize({ width: 390, height: 720 });
    if (!(await checks.isVisible())) await button("Inspector").click();
    await checks.click();
    await button("Show interval end").click();
    assert.equal(await position.inputValue(), "0.125");
    assert.deepEqual(errors, []);
    assert.deepEqual(external, []);
  },
);

test("the first overlap replay distinguishes a guide from a stop", { timeout: 120000 }, async (t) => {
  const { page, run, text, button, errors, external } = await openViewer(t);
  await text("Watching");
  const at = (x) => [
    [1, 0, 0, x],
    [0, 1, 0, 0],
    [0, 0, 1, 10],
    [0, 0, 0, 1],
  ];
  const parts = { rail: "fixture:cube", slide: "fixture:cube", stop: "fixture:cube" };
  const joints = [
    { name: "travel", kind: "prismatic", parent: "rail", child: "slide", axis: "+x", range_mm: [0, 4] },
  ];
  assert.ok(
    run(
      "asm.create",
      "parts=" + JSON.stringify(parts),
      "placements=" + JSON.stringify({ slide: at(0), stop: at(12) }),
      "joints=" + JSON.stringify(joints),
      "save_as=guide",
    ).ok,
  );
  const position = page.getByRole("slider", { name: "travel", exact: true });
  await position.waitFor();
  let sweep;
  try {
    sweep = run("asm.sweep", "asm=guide@v1", "joint=travel", "refine=false");
  } catch (error) {
    assert.equal(error.status, 1);
    sweep = JSON.parse(error.stdout);
  }
  assert.ok(sweep.ok && sweep.verdict === "fail");
  const checks = page.getByRole("navigation").getByRole("button", { name: "Checks", exact: true });
  await checks.click();
  await page.getByRole("button", { name: /^asm\.sweep/ }).click();
  await text("Contact pair · rail / slide");
  await text("First sampled overlap · slide / stop");
  await button("Show first overlap").scrollIntoViewIfNeeded();
  if (process.env.CADFORAI_SCREENSHOTS)
    await page.screenshot({ path: join(process.env.CADFORAI_SCREENSHOTS, "first-overlap.png") });
  await button("Show first overlap").click();
  const travel = Number(await position.inputValue());
  assert.ok(travel > 2 && travel < 4);
  assert.equal(travel, sweep.data.first_overlap_pose.travel);
  await checks.click();
  await button("Show first contact").click();
  assert.equal(await position.inputValue(), "0");
  await checks.click();
  await button("Show this pose").click();
  assert.equal(await position.inputValue(), "4");
  assert.deepEqual(errors, []);
  assert.deepEqual(external, []);
});

test("a generated enclosure slides its own lid clear in the real viewer", { timeout: 125000 }, async (t) => {
  await checkGeneratedLid(t, "slide", "lid_slide", 52);
});

test("a generated screw lid lifts clear of the rim after fastener removal", { timeout: 125000 }, async (t) => {
  await checkGeneratedLid(t, "screw", "lid_lift", 10);
});

async function checkGeneratedLid(t, kind, joint, stroke) {
  const { page, run, text, button, canvas, errors, external } = await openViewer(t);
  await text("Watching");
  let result;
  try {
    const options = kind === "screw" ? ["lift_mm=" + stroke] : [];
    result = run("gen.enclosure", "inner_mm=[50,30,20]", "lid=" + kind, "save_as=sliderbox", ...options);
  } catch (error) {
    if (error.stdout && JSON.parse(error.stdout).error?.code === "E_DEP_MISSING")
      return t.skip("Requires the B-rep generator");
    throw error;
  }
  assert.ok(result.ok && result.data.lid_travel_mm === stroke);
  assert.equal(result.data.lid_joint, joint);
  const tree = page.getByRole("complementary", { name: "Project contents" });
  const assembly = tree.locator(".model-row .row").filter({ hasText: /sliderbox\s*asm/i });
  const steps = tree.locator(".construction-steps");
  await steps.locator("summary").waitFor();
  const position = page.getByRole("slider", { name: joint, exact: true });
  await position.waitFor();
  assert.ok((await assembly.getAttribute("class")).includes("chosen"));
  assert.equal(await tree.locator(".model-row .row:visible").count(), 3);
  assert.ok(!(await steps.evaluate((node) => node.open)));
  await steps.locator("summary").click();
  assert.ok(await steps.locator(".row").count() >= 4);
  await steps.locator(".row").first().click();
  await position.waitFor({state:"hidden"});
  await assembly.click();
  await position.waitFor();
  await steps.locator("summary").click();
  assert.equal(await position.inputValue(), "0");
  const capture = async (label) => {
    await button("Fit model").click();
    await page.mouse.move(5, 5);
    await page.waitForTimeout(300);
    if (process.env.CADFORAI_SCREENSHOTS)
      await page.screenshot({
        path: join(process.env.CADFORAI_SCREENSHOTS, (kind === "slide" ? "sliding-lid-" : "lifting-lid-") + label + ".png"),
      });
    return PNG.sync.read(await canvas.screenshot());
  };
  const closed = await capture("closed");
  await position.press("End");
  assert.equal(await position.inputValue(), String(stroke));
  const opened = await capture("open");
  assert.ok(!closed.data.equals(opened.data));
  const status = run("asm.interference", "asm=" + result.models.out, "pose=" + JSON.stringify({ [joint]: stroke }));
  assert.ok(status.ok && status.data.max_overlap_mm3 === 0 && status.data.min_gap_mm > 0);
  await button("Reset pose").click();
  assert.equal(await position.inputValue(), "0");
  await button("Play " + joint).click();
  await button("Pause motion").waitFor();
  await page.waitForFunction((name) => +document.querySelector('[aria-label="' + name + '"]').value > 1, joint);
  await button("Pause motion").click();
  assert.ok(Number(await position.inputValue()) > 0);
  await button("Reset pose").click();
  assert.deepEqual(errors, []);
  assert.deepEqual(external, []);
}

test("draft inspection uses pinned CAD face ranges and the same values as measure.draft",{timeout:120000},async t=>{
  const {page,button,canvas,save,run,text,errors,external}=await openViewer(t);
  await text("Watching");
  save(8);
  await text("8 mm");
  const block=page.locator(".surface-checks");
  await button("Print maps").click();
  await page.getByLabel("Print map type").selectOption("draft");
  const pull=page.getByLabel("Pull direction");
  const angle=page.getByLabel("Required draft in degrees");
  await angle.fill("0");
  assert.equal(await button("Calculate map").count(),0);
  await angle.fill("1");
  const snapshot=async(label)=>{
    await page.mouse.move(1,1);
    const png=PNG.sync.read(await canvas.screenshot());
    if(process.env.CADFORAI_SCREENSHOTS)
      await page.screenshot({path:join(process.env.CADFORAI_SCREENSHOTS,"draft-"+label+".png")});
    return png;
  };
  const maps=[];
  for(const [axis,area,opposite] of [["+z",640,396],["-z",640,396],["+x",1144,144]]){
    await pull.selectOption(axis);
    await button("Calculate map").click();
    await block.getByText("Minimum |draft|",{exact:true}).waitFor();
    const direct=run("measure.draft","model=foot@v1","pull="+axis,"min_draft_deg=1");
    assert.equal(direct.ok,true);
    assert.ok(Math.abs(direct.data.area_below_mm2-area)<1e-6);
    assert.ok(Math.abs(direct.data.negative_area_mm2-opposite)<1e-6);
    await block.getByText(area.toLocaleString("en-US")+" mm²",{exact:true}).waitFor();
    await block.getByText(opposite+" mm²",{exact:true}).waitFor();
    await block.getByText("Below 1° · 4 faces",{exact:true}).waitFor();
    maps.push(await snapshot(axis[0]==="+"?"positive-"+axis[1]:"negative-"+axis[1]));
  }
  let changed=0;
  for(let i=0;i<maps[0].data.length;i+=4)
    if(Math.abs(maps[0].data[i+1]-maps[1].data[i+1])>20)changed++;
  assert.ok(changed>500,"reversing pull must recolor the visible top");
  await block.getByText(/Inspect draft by face/).click();
  await block.getByRole("button",{name:/^foot\.top/}).click();
  await page.setViewportSize({width:320,height:540});
  await button("Clear map").scrollIntoViewIfNeeded();
  assert.ok(await block.evaluate(el=>el.scrollWidth<=el.clientWidth+1));
  await snapshot("compact");
  await page.setViewportSize({width:1280,height:780});
  save(12);
  await text("12 mm");
  assert.equal(await block.getByText("Minimum |draft|").count(),0);
  assert.deepEqual(errors,[]);
  assert.deepEqual(external,[]);
});

if (process.env.CADFORAI_CROSS_BROWSER === "1") {
  for (const browserType of [firefox, webkit]) {
    test("cross-browser smoke in "+browserType.name(),{timeout:120000},async t=>{
      const {page,button,canvas,save,errors,external,text}=await openViewer(t,false,undefined,{},browserType);
      const label=browserType.name();
      const shot=async(name)=>{
        if(process.env.CADFORAI_SCREENSHOTS)
          await page.screenshot({path:join(process.env.CADFORAI_SCREENSHOTS,label+"-"+name+".png")});
      };
      try{
        await page.getByText(/^(Watching|WebGL 2 is unavailable)$/).or(page.getByRole("alert")).first().waitFor({timeout:12500});
        if(await page.getByRole("alert").isVisible() && !await button("Retry 3D view").isVisible()) {
          throw Error("Unexpected startup alert.");
        }
      }catch(e){
        await shot("startup");
        t.diagnostic("Startup issues "+JSON.stringify(errors.map(s=>s.replace(/https?:\S+/g,"[redacted]").slice(0,160))));
        throw e;
      }
      if(await button("Retry 3D view").isVisible()){
        await button("Retry 3D view").click();
        await text("WebGL 2 is unavailable");
        await shot("unavailable");
        assert.deepEqual(external,[]);
        t.skip("No WebGL 2 in this environment. Recovery screen exercised, 3D controls unverified.");
        return;
      }
      save(8);
      await text("8 mm");
      await canvas.click();
      await button("Add a note").click();
      await page.getByLabel("Note text").fill("Cross-browser local test");
      await button("Save note").click();
      await page.getByText("Cross-browser local test",{exact:true}).first().waitFor();
      await button("Details").click();
      await button("Orthographic projection").click();
      await button("Fit model").click();
      await shot("model");
      save(19);
      await text("19 mm");
      await page.setViewportSize({width:390,height:730});
      await button("Export").click();
      await button("Download STL").waitFor();
      await shot("export");
      await page.keyboard.press("Escape");
      await button("Keyboard shortcuts").click();
      await page.getByRole("dialog",{name:"Keyboard shortcuts"}).waitFor();
      await button("Close keyboard shortcuts").click();
      assert.deepEqual(errors,[]);
      assert.deepEqual(external,[]);
    });
  }
}

async function openViewer(t, home = false, beforeLoad, display = {}, browserType=chromium) {
  const started = performance.now();
  const root = mkdtempSync(join(tmpdir(), "cad-web-"));
  const cwd = join(root, "Test hinge");
  mkdirSync(cwd);
  const win = process.platform === "win32";
  const cli =
    process.env.CADFORAI_COMMAND || resolve("../../.venv", win ? "Scripts/cadforai.exe" : "bin/cadforai");
  const env = {
    ...process.env,
    HOME: root,
    USERPROFILE: root,
    CODEX_HOME: join(root, ".codex"),
    COPILOT_HOME: join(root, ".copilot"),
    APPDATA: join(root, "roaming"),
    LOCALAPPDATA: join(root, "local"),
    XDG_CACHE_HOME: join(root, "cache"),
    XDG_STATE_HOME: join(root, "state"),
    XDG_CONFIG_HOME: join(root, "config"),
    XDG_DATA_HOME: join(root, "data"),
    CADFORAI_WORKSPACE: cwd,
    CADFORAI_ALLOW_PLUGINS: "0",
    CADFORAI_ALLOW_SCRIPTS: "0",
    CADFORAI_DAEMON: "off",
  };
  const opts = { env, cwd, windowsHide: true };
  const run = (...args) => JSON.parse(execFileSync(cli, args, { ...opts, timeout: 60000, encoding: "utf8" }));
  const save = (h) =>
    assert.equal(
      run("mesh.primitive", "shape=box", "size_mm=[22,18," + h + "]", "feature=foot", "save_as=foot").ok,
      true,
    );
  let browser, server;
  t.after(async () => {
    await browser?.close();
    if (server?.exitCode === null) {
      const ended = once(server, "exit");
      server.stdin.end();
      const timer = setTimeout(() => server.kill(), 15000);
      const [code] = await ended;
      clearTimeout(timer);
      assert.equal(code, 0);
    }
    rmSync(root, { recursive: true, force: true, maxRetries: 10, retryDelay: 200 });
  });
  const assets = process.env.CADFORAI_VIEWER_STATIC ? ["--static", process.env.CADFORAI_VIEWER_STATIC] : [];
  server = spawn(cli, ["view", home ? "--home" : cwd, "--no-open", "--json", "--lifeline", ...assets], opts);
  const lines = createInterface({ input: server.stdout });
  const first = await Promise.race([
    once(lines, "line"),
    once(server, "exit").then(() => {
      throw Error("Engine exited during startup");
    }),
  ]);
  const { url } = JSON.parse(first[0]);
  const startup = Math.round(performance.now() - started);
  browser = await browserType.launch(browserType===chromium?{
    channel: process.env.CADFORAI_BROWSER || (win ? "msedge" : undefined),
    headless: true,
    args: ["--enable-unsafe-swiftshader"],
  }:{headless:true});
  const context = await browser.newContext({
    viewport: { width: 1280, height: 780 },
    reducedMotion: "reduce",
    colorScheme: "light",
    ...display,
  });
  const page = await context.newPage();
  page.setDefaultTimeout(25000);
  const errors = [];
  const timings = [];
  const requests = new Map();
  page.on("request", (r) => {
    const path = new URL(r.url()).pathname;
    if (/^\/api\/v1\/(project|sample|view|state|session|models|geometry|models?\/.*)$/.test(path))
      requests.set(r, { start: performance.now(), route: path.split("/")[3] });
  });
  page.on("requestfinished", (r) => {
    const row = requests.get(r);
    if (!row) return;
    requests.delete(r);
    timings.push([row.route, Math.round(performance.now() - row.start)]);
    if (timings.length > 20) timings.shift();
  });
  page.on("requestfailed", (r) => requests.delete(r));
  page.on("pageerror", (err) => errors.push(err.message));
  const external = [];
  const localOrigin = new URL(url).origin;
  page.on("request", r=>{
    const referrer = r.headers().referer;
    if(referrer && referrer !== localOrigin + "/") errors.push("Unexpected referrer information");
  });
  if(browserType!==chromium)page.on("response",response=>{
    if(response.status()>=400){
      const request=response.request();
      const origin=request.headers().origin;
      t.diagnostic([response.status(), request.method(), new URL(response.url()).pathname,
        !origin?"no origin":origin===new URL(url).origin?"local origin":"different origin"].join(" "));
    }
  });
  page.on("request", (r) => {
    if (/^https?:/.test(r.url()) && new URL(r.url()).origin !== new URL(url).origin)
      external.push(new URL(r.url()).origin);
  });
  const button = (name) =>
    page.getByRole("button", name === "Projects" ? { name: /^Projects(?: · .+)?$/ } : { name, exact: true });
  const canvas = page.getByLabel("3D model");
  const text = (value) => page.getByText(value, { exact: true }).waitFor();
  if (beforeLoad) await page.addInitScript(beforeLoad);
  await page.goto(url);
  const sample = async (name = "Create sample models here") => {
    const start = performance.now();
    try {
      await button(name).click();
      await page.getByRole("slider", { name: "hinge", exact: true }).waitFor();
      t.diagnostic(
        "Startup " + startup + " ms, sample click to hinge " + Math.round(performance.now() - start) + " ms",
      );
    } catch (error) {
      const active = Array.from(requests.values(), (row) => [
        row.route,
        Math.round(performance.now() - row.start),
      ]);
      t.diagnostic(JSON.stringify({ startup, timings, active, errors, serverExit: server.exitCode }));
      if (process.env.CADFORAI_SCREENSHOTS)
        await page
          .screenshot({ path: join(process.env.CADFORAI_SCREENSHOTS, "sample-failure-" + Date.now() + ".png") })
          .catch(() => {});
      throw error;
    }
  };
  return { root, cwd, page, button, canvas, text, save, run, errors, external, opts, cli, sample };
}

test(
  "high DPI dark viewer recovers after WebGL loss and follows repeated saves",
  { timeout: 140000 },
  async (t) => {
    const { page, save, text, button, canvas, errors, external } = await openViewer(t, false, undefined, {
      colorScheme: "dark",
      deviceScaleFactor: 2,
      viewport: { width: 1100, height: 700 },
    });
    await text("Watching");
    save(8);
    await text("8 mm");
    assert.equal(await page.evaluate(() => devicePixelRatio), 2);
    await canvas.click();
    await button("Add a note").click();
    const draft = page.getByLabel("Note text");
    await draft.fill("Keep during GPU reset");
    const lost = await canvas.evaluate((el) => {
      const ext = el.getContext("webgl2")?.getExtension("WEBGL_lose_context");
      if (!ext) return false;
      window.restoreGPU = () => ext.restoreContext();
      ext.loseContext();
      return true;
    });
    if (!lost) return t.skip("No WebGL context reset extension");
    await page.locator('canvas[aria-label="3D model"][aria-disabled="true"]').waitFor();
    await page.evaluate(() => window.restoreGPU());
    await page.locator('canvas[aria-label="3D model"]:not([aria-disabled])').waitFor();
    assert.equal(await draft.inputValue(), "Keep during GPU reset");
    await button("Save note").click();
    await button("Mark done").waitFor();
    await button("Details").click();
    const times = [];
    for (const height of [9, 10, 11, 12, 13, 14]) {
      save(height);
      const start = performance.now();
      await text(height + " mm");
      await page.evaluate(
        () => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(() => done()))),
      );
      times.push(Math.round(performance.now() - start));
    }
    t.diagnostic("CLI return to dimensions and two frames in ms " + JSON.stringify(times));
    assert.equal(await page.getByLabel("Model revision").inputValue(), "7");
    await canvas.click();
    await button("Add a note").waitFor();
    if (process.env.CADFORAI_SCREENSHOTS)
      await page.screenshot({ path: join(process.env.CADFORAI_SCREENSHOTS, "gpu-restored.png") });
    assert.deepEqual(errors, []);
    assert.deepEqual(external, []);
  },
);

test(
  "review printer presets, adjust settings and verify the downloaded G-code",
  { timeout: 125000 },
  async (t) => {
    const { root, page, button, text, save, errors, external } = await openViewer(t);
    const field = (name) => page.getByLabel(name, { exact: true });
    const dialog = page.getByRole("dialog", { name: "Slice model" });
    await text("Watching");
    save(9);
    await text("9 mm");
    await button("Slice").click();
    await text("Generic PLA preview");
    assert.equal(await field("Printer").inputValue(), "fdm_generic_0.4");
    assert.equal(await field("Layer height").inputValue(), "0.2");
    await field("Process preset").selectOption("fine");
    assert.equal(await field("Layer height").inputValue(), "0.12");
    await field("Infill").selectOption("100");
    assert.ok(await field("Infill pattern").isDisabled());
    assert.equal(await field("Infill pattern").inputValue(), "rectilinear");
    await field("Infill").selectOption("0");
    await dialog.getByText(/hollow core/).waitFor();
    await button("Reset preset").click();
    assert.equal(await field("Infill").inputValue(), "15");
    await field("Printer").selectOption("fdm_generic_0.6");
    await field("Material").selectOption("petg");
    await field("Process preset").selectOption("strong");
    assert.equal(await field("Layer height").inputValue(), "0.3");
    assert.equal(await field("Infill pattern").inputValue(), "gyroid");
    assert.equal(await field("Infill").inputValue(), "40");
    await field("Infill").selectOption("33");
    await dialog.getByText("Walls, shells, supports and brim").click();
    await field("Wall count").selectOption("3");
    await field("Top layers").selectOption("5");
    await field("Bottom layers").selectOption("4");
    await field("Generate supports").check();
    await field("Outer brim").selectOption("3");
    await text("Generic PETG preview");
    await dialog.getByText(/Extruder 240 °C · Bed 80 °C/).waitFor();
    for (const width of [320, 390, 660, 1280]) {
      await page.setViewportSize({ width, height: width === 320 ? 540 : 780 });
      assert.ok(await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth + 1));
      for (const control of [field("Printer"), field("Infill pattern"), field("Outer brim"), button("Close")]) {
        await control.evaluate((el) => el.scrollIntoView({ block: "center" }));
        assert.ok(
          await control.evaluate((el) => {
            const box = el.getBoundingClientRect();
            return el.contains(document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2));
          }),
        );
      }
      if (process.env.CADFORAI_SCREENSHOTS && [320, 1280].includes(width))
        await page.screenshot({ path: join(process.env.CADFORAI_SCREENSHOTS, "slice-options-" + width + ".png") });
    }
    const engine = await field("Slicer").inputValue();
    if (engine) {
      await page.getByRole("button", { name: /^Slice with / }).click();
      await button("Save G-code").waitFor({ timeout: 70000 });
      assert.ok(
        await button("Inspect layers").evaluate((el) => {
          const box = el.getBoundingClientRect();
          return el.contains(document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2));
        }),
      );
      if (process.env.CADFORAI_SCREENSHOTS)
        await page.screenshot({ path: join(process.env.CADFORAI_SCREENSHOTS, "slice-petg.png") });
      const saved = page.waitForEvent("download");
      await button("Save G-code").click();
      const path = join(root, "preview.gcode");
      await (await saved).saveAs(path);
      const code = readFileSync(path, "utf8");
      assert.match(code, /^;\s*filament_type\s*=\s*PETG\s*$/m);
      assert.match(code, /^;\s*nozzle_diameter\s*=\s*0\.6\s*$/m);
      assert.match(code, /^;\s*(sparse_infill_density|fill_density)\s*=\s*33%\s*$/m);
      assert.match(code, /^;\s*(wall_loops|perimeters)\s*=\s*3\s*$/m);
      await field("Layer height").selectOption("0.24");
      assert.equal(await button("Save G-code").count(), 0);
      assert.equal(await button("Inspect layers").count(), 0);
      await page.getByRole("button", { name: /^Slice with / }).click();
      await button("Inspect layers").click({ timeout: 70000 });
      await page.getByText("Compare slices", { exact: true }).click();
      const comparison = page.getByRole("table", { name: "Slice comparison" });
      const heights = comparison.getByRole("row").filter({ hasText: "Layer (mm)" });
      assert.deepEqual(await heights.getByRole("cell").allTextContents(), ["0.24", "0.3"]);
      await page.setViewportSize({ width: 320, height: 540 });
      assert.ok(await comparison.evaluate((el) => el.scrollWidth <= el.clientWidth + 1));
      await button("Close layer review").click();
      await button("Done").click();
    } else {
      await button("Close").click();
    }
    assert.deepEqual(errors, []);
    assert.deepEqual(external, []);
  },
);

test(
  "a single-layer slice reports rejected registration or the first-layer exception without a false pass",
  { timeout: 110000 },
  async (t) => {
    const { page, save, text, button, errors, external } = await openViewer(t);
    await text("Watching");
    save(0.2);
    await text("0.2 mm");
    await button("Slice").click();
    await text("Generic PLA preview");
    if (!(await page.getByLabel("Slicer", { exact: true }).inputValue())) return t.skip("No local slicer");
    await page.getByRole("button", { name: /^Slice with / }).click();
    const reject = page.getByRole("dialog", { name: "Slice model" }).getByRole("alert");
    const inspect = button("Inspect layers");
    await reject.or(inspect).first().waitFor({ timeout: 65000 });
    if (await reject.isVisible()) {
      // The generic profiles can inset the first layer by 0.15 mm. With no
      // further layers to register, the engine must withhold that output.
      assert.match(await reject.innerText(), /outer walls lie .*off the model's outline/);
      assert.equal(await inspect.count(), 0);
      assert.equal(await button("Save G-code").count(), 0);
      await button("Close").click();
      assert.deepEqual(errors, []);
      assert.deepEqual(external, []);
      return;
    }
    await inspect.click();
    const dialog = page.getByRole("dialog", { name: "Layer review" });
    await dialog.getByText("Layer 1 of 1", { exact: true }).waitFor();
    await dialog.getByText("INCOMPLETE", { exact: true }).waitFor();
    await dialog.getByText(/first layer/).waitFor();
    assert.ok(await button("Previous layer").isDisabled());
    assert.ok(await button("Next layer").isDisabled());
    await button("Close layer review").click();
    await button("Done").click();
    assert.deepEqual(errors, []);
    assert.deepEqual(external, []);
  },
);

test(
  "inspect G-code layers, save the pinned slice and reopen it for AI review",
  { timeout: 155000 },
  async (t) => {
    const { cwd, page, button, text, save, run, errors, external } = await openViewer(t);
    await text("Watching");
    save(8);
    await text("8 mm");
    await button("Slice").click();
    await text("Generic PLA preview");
    if (!(await page.getByLabel("Slicer", { exact: true }).inputValue())) return t.skip("No local slicer");
    await page.getByRole("button", { name: /^Slice with / }).click();
    await button("Inspect layers").click({ timeout: 70000 });
    const dialog = page.getByRole("dialog", { name: "Layer review" });
    const plot = dialog.getByLabel("Layer toolpath");
    await text("Layer 1 of 40");
    await plot.waitFor();
    const countBlue = () =>
      plot.evaluate((el) => {
        const data = el.getContext("2d").getImageData(0, 0, el.width, el.height).data;
        let pcs = 0;
        for (let i = 0; i < data.length; i += 4)
          if (data[i] === 25 && data[i + 1] === 95 && data[i + 2] === 216) pcs++;
        return pcs;
      });
    assert.ok((await countBlue()) > 100);
    await button("Walls").click();
    assert.equal(await countBlue(), 0);
    await button("Walls").click();
    await button("Travel").click();
    await button("Retract / restore").click();
    await button("Zoom in").click();
    assert.equal(await button("Fit layer").textContent(), "150%");
    await button("Fit layer").click();
    await button("Next layer").click();
    await text("Layer 2 of 40");
    await dialog.getByLabel("Layer number").press("End");
    await text("Layer 40 of 40");
    await plot.waitFor();
    await dialog.getByLabel("Move progress").press("Home");
    assert.equal(await countBlue(), 0);
    await dialog.getByLabel("Move progress").press("End");
    await button("Previous layer").click();
    await text("Layer 39 of 40");
    await plot.waitFor();
    await dialog.getByText("Exclusions and exceptions").click();
    const sparse = dialog.getByRole("button", { name: "Show first layer with sparse infill", exact: true });
    await sparse.click();
    await dialog.getByText("Excluded from the fill check · sparse infill").waitFor();
    await dialog.getByText(/of 40 layers used for the minimum/).waitFor();
    await plot.waitFor();
    for (const width of [320, 390, 660, 1280]) {
      await page.setViewportSize({ width, height: width === 320 ? 540 : 780 });
      assert.ok(await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth + 1));
      await sparse.click();
      await plot.waitFor();
      assert.ok(
        await plot.evaluate((el) => {
          const box = el.getBoundingClientRect();
          return document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2) === el;
        }),
      );
      for (const control of [
        sparse,
        button("Travel"),
        button("Save slice to project"),
        button("Close layer review"),
      ]) {
        await control.evaluate((el) => el.scrollIntoView({ block: "center" }));
        assert.ok(
          await control.evaluate((el) => {
            const box = el.getBoundingClientRect();
            return el.contains(document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2));
          }),
          await control.innerText(),
        );
      }
      if (process.env.CADFORAI_SCREENSHOTS)
        await page.screenshot({ path: join(process.env.CADFORAI_SCREENSHOTS, "layers-" + width + ".png") });
    }
    save(12);
    await button("Save slice to project").click();
    const folder = await dialog.locator(".layer-handoff code").innerText();
    assert.match(folder, /^slice-foot-v1-[0-9a-f]{10}$/);
    const report = JSON.parse(readFileSync(join(cwd, folder, "report.json"), "utf8"));
    assert.equal(report.source.v, 1);
    assert.equal(report.output.layers, 40);
    assert.ok(report.fill.compared > 0);
    for (const name of ["source.stl", "preview.gcode", "layers.csv"])
      assert.ok(existsSync(join(cwd, folder, name)));
    await dialog.getByText("Review prompt", { exact: true }).click();
    const prompt = await dialog.locator(".layer-handoff details p").innerText();
    const exclusion = readFileSync(join(cwd, folder, "layers.csv"), "ascii")
      .trim()
      .split(/\r?\n/)
      .find((line) => line.endsWith(",0,sparse_infill"));
    assert.ok(exclusion);
    const [index, z] = exclusion.split(",");
    assert.ok(prompt.includes("at layer index " + index + " (Z " + Number(z) + " mm)"), prompt);
    assert.match(prompt, /foot@v1.*gcode\.read.*gcode\.fill/);
    const total = await dialog.getByText(/^Whole print/).innerText();
    await button("Close layer review").click();
    // Simulate a check with only exceptions and an older engine's missing verdict.
    // Keep the real layer geometry and force the response shape under review.
    await page.route(/\/api\/v1\/slice-review\/[a-f0-9]{32}$/, async (route) => {
      const response = await route.fetch();
      const json = await response.json();
      json.fill = { verdict: null, compared: 1, min_ratio: null, missing: null };
      json.layers = json.layers.slice(0, 1);
      json.layers[0].reason = "first_layer";
      await route.fulfill({ response, json });
    });
    await button("Inspect layers").click();
    await dialog.getByText("INCOMPLETE", { exact: true }).waitFor();
    await dialog.getByText("Missing layer count unavailable").waitFor();
    await dialog.getByText(/first layer/).waitFor();
    await button("Close layer review").click();
    await button("Done").click();
    const source = run("io.read", "path=" + folder + "/source.stl", "units=mm", "save_as=sliced");
    assert.equal(source.data.volume_mm3, 22 * 18 * 8);
    assert.equal(report.plate_transform.length, 4);
    const toolpath = run(
      "gcode.read",
      "path=" + folder + "/preview.gcode",
      "plate_transform=" + JSON.stringify(report.plate_transform),
    );
    assert.equal(toolpath.ok, true);
    const stats = run("gcode.stats", "toolpath=" + toolpath.models.out).data;
    assert.equal(stats.layers, 40);
    assert.equal(total, "Whole print · " + stats.retractions.toLocaleString() + " retractions");
    const checked = run("gcode.fill", "toolpath=" + toolpath.models.out, "model=" + source.models.out);
    assert.equal(checked.verdict, report.fill.verdict);
    assert.equal(checked.data.layers_compared, report.fill.compared);
    assert.equal(checked.data.layers_total, report.fill.total);
    assert.equal(checked.data.layers_in_minimum, report.fill.in_minimum);
    assert.equal(checked.data.layers_excluded, report.fill.excluded);
    assert.deepEqual(checked.data.layer_reasons.rows, report.fill.reasons);
    assert.ok(Math.abs(checked.data.min_ratio - report.fill.min_ratio) < 0.001);
    assert.deepEqual(errors, []);
    assert.deepEqual(external, []);
  },
);

test(
  "a failed live revision retains the verified selection, camera and retry path",
  { timeout: 95000 },
  async (t) => {
    const { page, button, canvas, save, run, text, errors } = await openViewer(t);
    await text("Watching");
    save(8);
    await text("8 mm");
    await button("Fit model to top view").click();
    await canvas.click();
    await button("Add a note").waitFor();
    const original = run("viewer.selection").data;
    assert.equal(original.model, "foot@v1");
    let blocked = true;
    await page.route("**/api/v1/view", (route) => {
      const body = route.request().postDataJSON();
      return blocked && body.model === "foot" && body.v === 2
        ? route.fulfill({ status: 503, json: { error: { msg: "Retry this export." } } })
        : route.continue();
    });
    save(14);
    await page.getByText(/Still showing v1/).waitFor();
    await text("8 mm");
    assert.ok(await canvas.isVisible());
    assert.equal(await page.getByLabel("Model revision").inputValue(), "1");
    assert.ok(await button("Add a note").isVisible());
    const saved = page.waitForResponse((r) => r.url().endsWith("/selection") && r.request().method() === "PUT");
    await canvas.click();
    assert.ok((await saved).ok());
    const pick = run("viewer.selection").data;
    assert.equal(pick.model, "foot@v1");
    assert.equal(pick.items.rows[0][1], original.items.rows[0][1]);
    blocked = false;
    await button("Retry update").click();
    await text("14 mm");
    assert.equal(await page.getByLabel("Model revision").inputValue(), "2");
    assert.deepEqual(errors, []);
  },
);

test(
  "two windows protect concurrent note edits and a draft survives archive and restore",
  { timeout: 125000 },
  async (t) => {
    const { page, button, canvas, save, run, text, errors } = await openViewer(t);
    await text("Watching");
    save(8);
    await text("8 mm");
    await canvas.click();
    await button("Add a note").click();
    await page.getByLabel("Note text").fill("Original note");
    await button("Save note").click();
    await button("Edit").waitFor();
    // A new tab opened by this tab inherits its origin's sessionStorage.
    const otherPromise = page.context().waitForEvent("page");
    await page.evaluate(() => {
      window.open(location.pathname, "_blank");
    });
    const other = await otherPromise;
    other.setDefaultTimeout(25000);
    await other.getByText("Watching", { exact: true }).waitFor();
    const otherButton = (name) => other.getByRole("button", { name, exact: true });
    await otherButton("Notes 1").click();
    await otherButton("Edit").click();
    await other.getByLabel("Edit note").fill("Concurrent change");
    await button("Edit").click();
    await page.getByLabel("Edit note").fill("My unsaved version");
    await otherButton("Save changes").click();
    await page.getByText(/note changed elsewhere/).waitFor();
    assert.equal(await page.getByLabel("Edit note").inputValue(), "My unsaved version");
    assert.ok(await button("Save changes").isDisabled());
    assert.equal(run("viewer.notes").data.notes.rows[0][5], "Concurrent change");
    await button("Keep my draft and review").click();
    await page.getByLabel("Edit note").fill("Both edits reconciled");
    await button("Save changes").click();
    await other.getByText("Both edits reconciled", { exact: true }).waitFor();
    await page.getByLabel("Note text").fill("Keep this draft");
    await otherButton("Delete model foot").click();
    await otherButton("Move to Trash").click();
    await button("Restore to continue").waitFor();
    assert.equal(await page.getByLabel("Note text").inputValue(), "Keep this draft");
    assert.ok(await button("Save note").isDisabled());
    await button("Restore to continue").click();
    await button("Restore model").click();
    await canvas.waitFor();
    await button("Save note").click();
    await text("Keep this draft");
    const notes = run("viewer.notes").data.notes.rows;
    assert.equal(notes.length, 2);
    assert.match(notes[1][2], /^foot@v1::/);
    assert.equal(notes[1][5], "Keep this draft");
    assert.deepEqual(errors, []);
  },
);

test("follow-up messages preserve AI answers, drafts, history and the pinned version", { timeout: 115000 }, async (t) => {
  const { page, button, text, save, run, errors, external } = await openViewer(t);
  await text("Watching");
  save(8);
  await text("8 mm");
  await page.getByLabel("3D model").click();
  await button("Add a note").click();
  await page.getByLabel("Note text").fill("Which version?");
  await button("Save note").click();
  await button("Reply").waitFor();
  const first = run("viewer.notes").data;
  const id = first.notes.rows[0][0];
  const answer = (reply, rev) =>
    run("viewer.notes", "answer=" + JSON.stringify([id]), "reply=" + reply, "base_rev=" + rev);
  assert.ok(answer("I checked v1.", first.rev).ok);
  await text("I checked v1.");
  await button("Reply").click();
  const draft = page.getByLabel("Follow-up message");
  assert.ok(await draft.evaluate((el) => el === document.activeElement));
  assert.ok(await button("Save follow-up").isDisabled());
  await draft.fill("What is the height?");
  assert.ok(answer("I also checked the top face.", first.rev + 1).ok);
  await page.getByText(/note changed elsewhere/).waitFor();
  assert.equal(await draft.inputValue(), "What is the height?");
  assert.ok(await button("Save follow-up").isDisabled());
  await button("Keep my draft and review").click();
  await button("Save follow-up").click();
  await draft.waitFor({ state: "hidden" });
  await text("What is the height?");
  const listed = run("viewer.notes").data;
  assert.equal(listed.open_count, 1);
  assert.equal(listed.notes.rows[0][5], "Which version?");
  assert.deepEqual(listed.messages.rows[0].slice(4, 7), ["What is the height?", true, "open"]);
  assert.ok(answer("The height is 8 mm.", listed.rev).ok);
  await text("The height is 8 mm.");
  const conversation = page.getByRole("group", { name: "Conversation on note 1" });
  await conversation.getByText("2 earlier messages").click();
  await conversation.getByText("I checked v1.", { exact: true }).waitFor();
  await conversation.getByText("I also checked the top face.").waitFor();
  for (const width of [320, 390, 1280]) {
    await page.setViewportSize({ width, height: width === 320 ? 540 : 780 });
    await conversation.scrollIntoViewIfNeeded();
    assert.ok(await conversation.evaluate((el) => el.scrollWidth <= el.clientWidth + 1));
    if (process.env.CADFORAI_SCREENSHOTS)
      await page.screenshot({ path: join(process.env.CADFORAI_SCREENSHOTS, "conversation-" + width + ".png") });
    await button("Reply").click();
    await draft.fill("Unsaved mobile draft");
    const control = button("Save follow-up");
    await control.evaluate((el) => el.scrollIntoView({ block: "center" }));
    assert.ok(
      await control.evaluate((el) => {
        const box = el.getBoundingClientRect();
        return el.contains(document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2));
      }),
    );
    await page.locator(".note-editor").getByRole("button", { name: "Cancel" }).click();
    await draft.waitFor({ state: "hidden" });
  }
  await button("Delete").click();
  await button("Confirm deletion").click();
  await button("Undo deletion").click();
  await text("The height is 8 mm.");
  const restored = run("viewer.notes", "ids=" + JSON.stringify([id])).data;
  assert.equal(restored.messages.rows.length, 4);
  assert.deepEqual(restored.messages.rows.map((row) => row[2]), ["agent", "agent", "user", "agent"]);
  assert.equal(restored.notes.rows[0][2], listed.notes.rows[0][2]);
  assert.deepEqual(errors, []);
  assert.deepEqual(external, []);
});

test("undoing a note deletion recovers its signed identity and AI answer", { timeout: 95000 }, async (t) => {
  const { page, button, canvas, save, run, text, errors, external } = await openViewer(t);
  await text("Watching");
  save(8);
  await text("8 mm");
  await canvas.click();
  await button("Add a note").click();
  await page.getByLabel("Note text").fill("Which face?");
  await button("Save note").click();
  await button("Mark done").waitFor();
  const initial = run("viewer.notes").data.notes.rows[0];
  assert.equal(
    run("viewer.notes", "answer=" + JSON.stringify([initial[0]]), "reply=Checked the selected face.", "done=false")
      .ok,
    true,
  );
  await text("Checked the selected face.");
  await button("Delete").click();
  await button("Confirm deletion").click();
  await text("Note #1 deleted");
  assert.equal(run("viewer.notes", "status=all").data.notes.rows.length, 0);
  await button("Undo deletion").click();
  await text("Checked the selected face.");
  const restored = run("viewer.notes", "status=all").data.notes.rows[0];
  assert.deepEqual(restored.slice(0, 7), initial.slice(0, 7));
  assert.deepEqual(restored.slice(7, 9), ["answered", "Checked the selected face."]);
  assert.equal(await button("Undo deletion").count(), 0);
  assert.deepEqual(errors, []);
  assert.deepEqual(external, []);
});

test(
  "live save highlights changes and side by side keeps the same camera and scale",
  { timeout: 140000 },
  async (t) => {
    const { page, button, canvas, save, text, errors, external } = await openViewer(t);
    const pair = page.getByRole("dialog", { name: "Side by side" });
    const display = pair.getByLabel("Linked revision views");
    const snap = async (label) => {
      if (process.env.CADFORAI_SCREENSHOTS)
        await page.screenshot({ path: join(process.env.CADFORAI_SCREENSHOTS, "diff-" + label + ".png") });
    };
    await text("Watching");
    save(5);
    await text("5 mm");
    save(15);
    await text("15 mm");
    await button("Review side by side").waitFor();
    await snap("live");
    await button("Review side by side").click();
    await pair.getByText("v2 minus v1", { exact: true }).waitFor();
    await pair.getByLabel("View both revisions").selectOption("Front");
    const capture = async () => {
      await page.mouse.move(3, 3);
      await page.evaluate(
        () => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(() => done()))),
      );
      return PNG.sync.read(await display.screenshot());
    };
    await snap("front");
    const marked = await capture();
    const show = pair.getByRole("checkbox", { name: "Highlight differences" });
    await show.uncheck();
    const flat = await capture();
    const boxes = [];
    let changed = 0;
    for (let i = 0; i < 2; i++) {
      const w = Math.floor(flat.width / 2);
      let left = w,
        right = 0,
        top = flat.height,
        bottom = 0;
      for (let y = 42; y < flat.height; y++)
        for (let x = 0; x < w; x++) {
          const offset = 4 * (y * flat.width + x + i * w);
          if (Math.abs(flat.data[offset] - marked.data[offset]) > 20) changed++;
          if (flat.data[offset + 2] - flat.data[offset] > 18) {
            left = Math.min(left, x);
            right = Math.max(right, x);
            top = Math.min(top, y);
            bottom = Math.max(bottom, y);
          }
        }
      boxes.push({ w: right - left, h: bottom - top });
    }
    assert.ok(changed > 500, "comparison highlighting is visible");
    assert.ok(boxes[0].w > 35 && boxes[0].h > 10 && Math.abs(boxes[0].w - boxes[1].w) < 4, JSON.stringify(boxes));
    assert.ok(Math.abs(boxes[1].h / boxes[0].h - 3) < 0.12, JSON.stringify(boxes));
    const swipe = button("Swipe");
    await swipe.click();
    const divider = pair.getByRole("slider", { name: "Revision divider" });
    await divider.press("Home");
    const newest = await capture();
    await divider.press("End");
    const oldest = await capture();
    await divider.press("Shift+ArrowLeft");
    assert.equal(await divider.getAttribute("aria-valuenow"), "90");
    const handle = await divider.boundingBox();
    const rect = await display.boundingBox();
    await page.mouse.move(handle.x + handle.width / 2, handle.y + 22);
    await page.mouse.down();
    await page.mouse.move(rect.x + rect.width * 0.5, rect.y + 50, { steps: 6 });
    await page.mouse.up();
    assert.equal(await divider.getAttribute("aria-valuenow"), "50");
    const combined = await capture();
    // Both halves must match the corresponding full view at the same camera
    // and scale. Exclude the revision badges and the draggable handle.
    let distinct = 0, unexpected = 0;
    for (let y=56;y<combined.height-5;y+=3){
      for (let x=40;x<combined.width-40;x+=3){
        if(Math.abs(x-combined.width/2)<25)continue;
        const i=4*(y*combined.width+x);
        const source=x<combined.width/2?oldest:newest;
        if (Math.abs(oldest.data[i]-newest.data[i])>15)distinct++;
        if (Math.abs(source.data[i]-combined.data[i])>3)unexpected++;
      }
    }
    assert.ok(distinct>400 && unexpected<10, JSON.stringify({distinct,unexpected}));
    await snap("swipe");
    await swipe.click();
    await display.focus();
    await page.keyboard.press("ArrowRight");
    const rotated = await capture();
    assert.ok(!rotated.data.equals(flat.data));
    await show.check();
    await pair.getByLabel("View both revisions").selectOption("3D");
    await save(20);
    for (const [width, height] of [
      [320, 540],
      [390, 690],
      [660, 540],
      [1280, 780],
    ]) {
      await page.setViewportSize({ width, height });
      await button("Fit both").click();
      assert.ok(
        await pair.evaluate(
          (el) => el.scrollWidth <= el.clientWidth + 1 && el.scrollHeight <= el.clientHeight + 1,
        ),
      );
      await snap("split-" + width);
      await swipe.click();
      await divider.press("PageDown");
      await divider.press("PageUp");
      await divider.press("ArrowRight");
      assert.equal(await divider.getAttribute("aria-valuenow"), "51");
      await divider.press("ArrowLeft");
      await snap("swipe-" + width);
      await swipe.click();
    }
    await pair.getByText("v2 minus v1", { exact: true }).waitFor();
    await button("Close side by side").click();
    await text("20 mm");
    await canvas.waitFor();
    await page.getByLabel("Compare with").selectOption("1");
    await text("v3 minus v1");
    await button("Side by side").click();
    await pair.getByText("v3 minus v1", { exact: true }).waitFor();
    await button("Fit both").click();
    await page.keyboard.press("Escape");
    await button("Close comparison").click();
    assert.deepEqual(errors, []);
    assert.deepEqual(external, []);
  },
);

test(
  "print maps display measured wall samples and actual overhang sections, and clear on revision changes",
  { timeout: 155000 },
  async (t) => {
    const { page, button, canvas, save, run, text, external, errors } = await openViewer(t);
    const inspect = page.locator(".surface-checks");
    const redPixels = async () => {
      await page.mouse.move(1, 1);
      await page.evaluate(
        () => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(() => done()))),
      );
      const png = PNG.sync.read(await canvas.screenshot());
      let red = 0;
      for (let i = 0; i < png.data.length; i += 4)
        if (png.data[i] > 180 && png.data[i + 1] < 110 && png.data[i + 2] < 110) red++;
      return red;
    };
    const shot = async (label) => {
      if (process.env.CADFORAI_SCREENSHOTS)
        await page.screenshot({ path: join(process.env.CADFORAI_SCREENSHOTS, "map-" + label + ".png") });
    };
    await text("Watching");
    save(8);
    await text("8 mm");
    await button("Print maps").click();
    await page.getByLabel("Wall limit in mm").fill("10");
    await page.getByLabel("Wall samples").selectOption("2000");
    const before = await redPixels();
    await button("Calculate map").click();
    await button("Clear map").waitFor();
    assert.equal(await inspect.locator("dt").filter({ hasText: "Minimum" }).locator("+ dd").innerText(), "8 mm");
    await inspect.getByText(/Sampled inward rays/).scrollIntoViewIfNeeded();
    await shot("walls");
    assert.ok((await redPixels()) > before + 100, "sampled points are rendered");
    await button("Centre thinnest sample").click();
    await button("Clear map").click();
    assert.ok((await redPixels()) <= before + 4);
    await button("Calculate map").click();
    await button("Cancel check").click();
    await button("Calculate map").waitFor();
    assert.equal(await button("Clear map").count(), 0);
    save(12);
    await text("12 mm");
    assert.equal(await button("Print maps").getAttribute("aria-expanded"), "false");
    run("mesh.primitive", "shape=sphere", "r_mm=6", "segments=24", "save_as=sphere");
    await button("sphere mesh · 1 version").click();
    await button("Print maps").waitFor();
    await page.keyboard.press("Control+k");
    await page.getByLabel("Find a command").fill("overhang");
    await page.keyboard.press("Enter");
    assert.equal(await page.getByLabel("Print map type").inputValue(), "overhang");
    await button("Calculate map").click();
    const layers = page.getByLabel("Overhang layer", { exact: true });
    await layers.waitFor();
    const count = await layers.locator("option").count();
    assert.ok(count > 2);
    const total = await redPixels();
    assert.ok(total > 100);
    await shot("overhangs");
    await layers.selectOption({ index: 1 });
    assert.ok((await redPixels()) < total);
    await page.getByRole("checkbox", { name: "Show through solid" }).uncheck();
    await page.setViewportSize({ width: 320, height: 540 });
    await layers.scrollIntoViewIfNeeded();
    assert.ok(await inspect.evaluate((el) => el.scrollWidth <= el.clientWidth + 1));
    await shot("mobile");
    await button("Clear map").click();
    assert.deepEqual(errors, []);
    assert.deepEqual(external, []);
  },
);

test(
  "section box cuts all six sides, picks caps and replays its saved bounds",
  { timeout: 120000 },
  async (t) => {
    const { page, button, save, run, canvas, text, errors, external } = await openViewer(t);
    await text("Watching");
    save(8);
    await text("8 mm");
    await button("Orthographic projection").click();
    await button("Section (S)").click();
    const axis = page.getByLabel("Section axis");
    await axis.selectOption("box");
    await page.getByText("Section box", { exact: true }).waitFor();
    const corner = async (name, value) => {
      const input = page.getByLabel(name + " in mm", { exact: true });
      await input.fill(String(value));
      await input.press("Enter");
      assert.equal(Number(await input.inputValue()), value);
    };
    await corner("X minimum", -7);
    await corner("X maximum", 7);
    await corner("Y minimum", -6);
    await corner("Y maximum", 6);
    await corner("Z minimum", -3);
    await corner("Z maximum", 3);
    const shot = async (label) => {
      if (process.env.CADFORAI_SCREENSHOTS)
        await page.screenshot({ path: join(process.env.CADFORAI_SCREENSHOTS, "box-" + label + ".png") });
    };
    await shot("3d");
    for (const [key, dimension, expected] of [
      ["7", 2, 3],
      ["1", 1, -6],
      ["3", 0, 7],
    ]) {
      await canvas.press(key);
      await page.mouse.move(3, 3);
      await page.evaluate(
        () => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(() => done()))),
      );
      const img = PNG.sync.read(await canvas.screenshot());
      const x = Math.floor(img.width / 2),
        y = Math.floor(img.height / 2);
      let orange = 0;
      for (let i = y - 16; i <= y + 16; i++)
        for (let j = x - 16; j <= x + 16; j++) {
          const p = 4 * (i * img.width + j);
          if (img.data[p] > 165 && img.data[p] - img.data[p + 2] > 55) orange++;
        }
      assert.ok(orange > 600, "no cut surface at " + key + " (" + orange + ")");
      const published = page.waitForResponse(
        (r) => r.url().endsWith("/api/v1/selection") && r.request().method() === "PUT",
      );
      await canvas.click();
      const pick = (await (await published).json()).items[0];
      assert.equal(pick.kind, "point");
      assert.ok(Math.abs(pick.at_mm[dimension] - expected) < 0.01, JSON.stringify(pick));
    }
    await button("Saved views").click();
    await page.getByLabel("View name").fill("Internal cut");
    await button("Save view").click();
    await text("Internal cut");
    await button("Close saved views").click();
    await button("Full size").click();
    assert.equal(Number(await page.getByLabel("X minimum in mm").inputValue()), -11);
    await button("Close section").click();
    await button("Saved views").click();
    await button("Open view").click();
    await page.getByLabel("Z maximum in mm").waitFor();
    assert.equal(Number(await page.getByLabel("Z maximum in mm").inputValue()), 3);
    for (const [width, height] of [
      [320, 480],
      [320, 540],
      [390, 780],
      [660, 375],
      [660, 780],
      [1280, 780],
    ]) {
      await page.setViewportSize({ width, height });
      await button("Adjust limits").click();
      assert.ok(await page.locator(".box-limits").evaluate((el) => el.scrollWidth <= el.clientWidth + 1));
      const obstructed = await page
        .locator(".orientation .tool, .cut button, .cut select, .toolbar button, .stage > canvas")
        .evaluateAll((controls) =>
          controls
            .filter((el) => {
              const r = el.getBoundingClientRect();
              return !el.contains(document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2));
            })
            .map((el) => el.getAttribute("aria-label") || el.textContent),
        );
      await shot(width + "-" + height);
      assert.deepEqual(obstructed, [], width + " × " + height);
    }
    await axis.selectOption("x");
    await page.getByLabel("Section position").waitFor();
    await button("Close section").click();
    assert.equal(run("measure.summary", "model=foot@v1").data.volume_mm3, 3168);
    assert.deepEqual(errors, []);
    assert.deepEqual(external, []);
  },
);

test("export STL and 3MF, slice locally and restore a deleted model", { timeout: 180000 }, async (t) => {
  const { root, page, button, text, save, errors, external } = await openViewer(t);
  const shot = async (label) => {
    if (process.env.CADFORAI_SCREENSHOTS)
      await page.screenshot({ path: join(process.env.CADFORAI_SCREENSHOTS, label + ".png") });
  };
  await text("Watching");
  assert.ok(await button("Export").isDisabled());
  save(8);
  await text("8 mm");
  await button("Export").click();
  const dialog = page.getByRole("dialog");
  await shot("output-stl");
  async function download(control, filename) {
    const pending = page.waitForEvent("download");
    await button(control).click();
    const result = await pending;
    assert.equal(result.suggestedFilename(), filename);
    await result.saveAs(join(root, filename));
    return readFileSync(join(root, filename));
  }
  const stl = await download("Download STL", "cad-foot-v1.stl");
  assert.equal(stl.readUInt32LE(80), 12);
  await page.getByRole("radio", { name: /3MF/ }).check();
  const mf = await download("Download 3MF", "cad-foot-v1.3mf");
  assert.equal(mf.subarray(0, 2).toString(), "PK");
  await button("Done").click();
  for (const width of [320, 390, 660, 1024, 1280]) {
    await page.setViewportSize({ width, height: width === 320 ? 540 : 780 });
    for (const action of ["Export", "Prepare print bed", "Slice", "Inspector", "Open model"]) {
      const box = await button(action).boundingBox();
      assert.ok(box && box.x >= 0 && box.x + box.width <= width, action + " header at " + width);
    }
    await button("Slice").click();
    await page
      .locator('select[aria-label="Slicer"] option')
      .filter({ hasText: "OrcaSlicer" })
      .waitFor({ state: "attached" });
    assert.ok(await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth + 1));
    if (width === 320 || width === 1280) await shot("slice-at-" + width);
    if (width !== 1280) await button("Close").click();
  }
  const slicer = page.getByLabel("Slicer", { exact: true });
  const engines = await slicer
    .locator("option:enabled")
    .evaluateAll((rows) => rows.map((row) => row.value).filter(Boolean));
  if (engines.length) {
    for (const id of engines) {
      await slicer.selectOption(id);
      await page.getByRole("button", { name: /^Slice with / }).click();
      await button("Save G-code").waitFor({ timeout: 90000 });
      await text("Slice complete");
      await shot("slice-" + id);
      const code = await download("Save G-code", "cad-foot-v1-preview.gcode");
      assert.match(code.toString(), /^G1\s/m);
      assert.match(code.toString(), id === "orca" ? /OrcaSlicer/i : /PrusaSlicer/i);
    }
    await button("Done").click();
  } else {
    assert.ok(await slicer.isDisabled());
    await page.getByText(/Install OrcaSlicer or PrusaSlicer/).waitFor();
    await button("Close").click();
  }
  if (!(await button("Delete model foot").isVisible())) await button("Project panel").click();
  await button("Delete model foot").click();
  await button("Cancel").click();
  await button("Delete model foot").click();
  await shot("trash-confirm");
  save(12);
  await button("Move to Trash").click();
  await dialog.getByRole("alert").waitFor();
  await button("Cancel").click();
  await text("12 mm");
  await button("Delete model foot").click();
  await button("Move to Trash").click();
  await text("Trash (1)");
  await text("Inspect a model");
  assert.ok(await button("Slice").isDisabled());
  assert.equal(await button("Create sample models here").count(), 0);
  await page.reload();
  await text("Watching");
  await page.getByText("Trash (1)", { exact: true }).click();
  await button("Restore model foot").click();
  await button("Restore model").click();
  await text("12 mm");
  await button("foot mesh · 2 versions").waitFor();
  assert.deepEqual(errors, []);
  assert.deepEqual(external, []);
});

test(
  "choose one assembly part for export, remove it and recover its prior revision",
  { timeout: 130000 },
  async (t) => {
    const { page, button, errors, external, sample } = await openViewer(t);
    await sample();
    await button("Isolate hinge_pin").click();
    await button("Export").click();
    const geometry = page.getByLabel("Geometry", { exact: true });
    assert.equal(await geometry.inputValue(), "hinge_pin");
    await geometry.selectOption("lid");
    const file = page.waitForEvent("download");
    await button("Download STL").click();
    assert.equal((await file).suggestedFilename(), "cad-gearbox-v1-lid.stl");
    await button("Done").click();
    await button("Show all parts (4 hidden)").click();
    await button("Remove part lid").click();
    const dialog = page.getByRole("dialog");
    await dialog.getByText(/attached joints.*hinge/).waitFor();
    if (process.env.CADFORAI_SCREENSHOTS)
      await page.screenshot({ path: join(process.env.CADFORAI_SCREENSHOTS, "remove-lid.png") });
    await dialog.getByRole("button", { name: "Remove part", exact: true }).click();
    await button("gearbox asm · 2 versions").waitFor();
    await button("Isolate hinge_pin").waitFor();
    assert.equal(await button("Remove part lid").count(), 0);
    assert.equal(await button("Play hinge").count(), 0);
    const versions = page.getByLabel("Model revision");
    await versions.selectOption("1");
    await button("Play hinge").waitFor();
    assert.ok(await button("Remove part lid").isDisabled());
    await button("Restore as new revision").click();
    await button("Restore revision").click();
    await button("gearbox asm · 3 versions").waitFor();
    await button("Play hinge").waitFor();
    assert.equal(await versions.inputValue(), "3");
    assert.ok(await button("Remove part lid").isEnabled());
    assert.deepEqual(errors, []);
    assert.deepEqual(external, []);
  },
);

test(
  "a large assembly permits orbit during preview and enables picks only on the detailed model",
  { timeout: 110000 },
  async (t) => {
    const { page, button, text, canvas, run, errors, external } = await openViewer(t);
    await text("Watching");
    let release;
    let previews = 0;
    const refinement = new Promise((resolve) => {
      release = resolve;
    });
    t.after(() => release());
    await page.route("**/api/v1/view", async (route) => {
      const data = route.request().postDataJSON();
      if (data.model === "array" && data.progressive) previews++;
      if (data.model === "array" && !data.progressive) await refinement;
      await route.continue();
    });
    const parts = {},
      placements = {};
    for (let i = 0; i < 24; i++) {
      const key = "piece" + i;
      parts[key] = "fixture:cube";
      placements[key] = [
        [1, 0, 0, 14 * (i % 6)],
        [0, 1, 0, 14 * Math.floor(i / 6)],
        [0, 0, 1, 0],
        [0, 0, 0, 1],
      ];
    }
    assert.ok(
      run(
        "asm.create",
        "parts=" + JSON.stringify(parts),
        "placements=" + JSON.stringify(placements),
        "save_as=array",
      ).ok,
    );
    await text("Preview · Loading detail…");
    await canvas.waitFor();
    await button("Cancel loading").click();
    await button("Load detail").waitFor();
    assert.ok(await canvas.isVisible());
    assert.ok(await button("Slice").isDisabled());
    assert.equal(await page.getByRole("toolbar").count(), 0);
    await button("Load detail").click();
    await text("Preview · Loading detail…");
    assert.ok(await button("Export").isDisabled());
    assert.equal(await page.getByRole("toolbar").count(), 0);
    const box = await canvas.boundingBox();
    const x = box.x + box.width / 2,
      y = box.y + box.height / 2;
    await page.mouse.move(x, y);
    await page.mouse.down();
    await page.mouse.move(x + 55, y - 25, { steps: 10 });
    release();
    await page.mouse.up();
    await page.getByRole("toolbar").waitFor();
    assert.ok(await button("Export").isEnabled());
    await button("Isolate piece23").waitFor();
    assert.equal(previews, 1, "resuming detail must preserve the camera and skip rebuilding the preview");
    assert.deepEqual(errors, []);
    assert.deepEqual(external, []);
  },
);

test("a missing graphics context offers a retry without exposing or reusing the login code", async (t) => {
  const { page, button, text, errors } = await openViewer(t, false, () => {
    const original = HTMLCanvasElement.prototype.getContext;
    window.restoreTestGraphics = () => {
      HTMLCanvasElement.prototype.getContext = original;
    };
    HTMLCanvasElement.prototype.getContext = function (kind, ...args) {
      return kind.startsWith("webgl") ? null : original.call(this, kind, ...args);
    };
  });
  await text("WebGL 2 is unavailable");
  assert.equal(new URL(page.url()).search, "");
  const origin = await page.evaluate(() => performance.timeOrigin);
  await button("Retry 3D view").click();
  await page.getByRole("button", { name: "Retry 3D view", disabled: false }).waitFor();
  await page.evaluate(() => window.restoreTestGraphics());
  await button("Retry 3D view").click();
  await text("Watching");
  assert.equal(await page.evaluate(() => performance.timeOrigin), origin);
  assert.deepEqual(errors, []);
});

test(
  "a selected printing finding reaches the agent with its signed model revision and location",
  { timeout: 100000 },
  async (t) => {
    const { page, text, run, errors, external } = await openViewer(t);
    await text("Watching");
    assert.ok(run("mesh.primitive", "shape=sphere", "r_mm=6", "segments=24", "save_as=ball").ok);
    const report = run("check.fdm", "model=ball@v1");
    assert.ok(report.ok);
    await page.getByRole("toolbar").getByRole("button", { name: "Checks" }).click();
    await page.getByRole("button", { name: /check\.fdm/ }).click();
    const saved = page.waitForResponse(
      (r) =>
        r.url().endsWith("/api/v1/selection") &&
        r.request().method() === "PUT" &&
        r.request().postDataJSON().items?.[0]?.kind === "finding",
    );
    await page.getByRole("button", { name: "Finding A · FDM_OVERHANG", exact: true }).click();
    assert.equal((await saved).status(), 200);
    const pick = run("viewer.selection").data;
    assert.ok(pick.active && pick.latest && pick.verified);
    assert.equal(pick.model, "ball@v1");
    const [row] = pick.items.rows;
    assert.deepEqual(row.slice(0, 3), ["finding", report.id + "/A", "FDM_OVERHANG"]);
    assert.equal(row[5].length, 3);
    assert.ok(row[5].every(Number.isFinite));
    assert.deepEqual(errors, []);
    assert.deepEqual(external, []);
  },
);

test("assigned face colors follow live revisions and pinned revisions", { timeout: 100000 }, async (t) => {
  const { page, text, save, run, errors, external, canvas, button } = await openViewer(t);
  await text("Watching");
  save(8);
  await text("8 mm");
  const paint = (revision, color) => {
    const saved = run("asset.materials", "model=foot@v" + revision, "save_as=foot",
      "assign=" + JSON.stringify({ "foot.top": color }));
    assert.equal(saved.models.out, "foot@v" + (revision + 1));
  };
  const observe = async (version, channel) => {
    await page.waitForFunction(
      (v) => document.querySelector('select[aria-label="Model revision"]')?.value === String(v),
      version,
    );
    await page.mouse.move(1, 1);
    for (let attempt = 0; attempt < 20; attempt++) {
      const { data } = PNG.sync.read(await canvas.screenshot());
      let n = 0;
      for (let i = 0; i < data.length; i += 4) {
        if (data[i + channel] > 100 && data[i + channel] > data[i + 1] + 70 &&
          data[i + channel] > data[i + 2 - channel] + 70) n++;
      }
      if (n > 500) {
        if (process.env.CADFORAI_SCREENSHOTS)
          await page.screenshot({ path: join(process.env.CADFORAI_SCREENSHOTS, "material-" + version + ".png") });
        return;
      }
    }
    assert.fail("assigned color did not render on revision " + version);
  };
  paint(1, "red");
  await observe(2, 0);
  paint(2, "blue");
  await observe(3, 2);
  await page.getByLabel("Model revision").selectOption("2");
  await observe(2, 0);
  await button("Follow latest").click();
  await observe(3, 2);
  assert.deepEqual(errors, []);
  assert.deepEqual(external, []);
});

test("a lathe profile finding is visible and selectable on a narrow screen", { timeout: 100000 }, async (t) => {
  const { page, text, save, run, errors, external } = await openViewer(t);
  await text("Watching");
  save(12);
  let report;
  try {
    report = run("check.turning", "model=foot@v1");
  } catch (error) {
    // A completed check with a failing verdict sets CLI exit status 1.
    if (error.status !== 1) throw error;
    report = JSON.parse(error.stdout);
  }
  assert.equal(report.ok, true);
  assert.equal(report.verdict, "fail");
  await page.getByRole("toolbar").getByRole("button", { name: "Checks" }).click();
  await page.getByRole("button", { name: /check\.turning/ }).click();
  const radial = page.getByText(/^turning\.radial_error_mm · fail/);
  await radial.waitFor();
  assert.match(await radial.innerText(), /5\.21267 mm$/);
  assert.ok(Math.abs(parseFloat(await radial.getAttribute("title")) - (Math.hypot(11, 9) - 9)) < 1e-10);
  await page.getByText(/turning\.undercut_area_mm2 · pass · 0 mm²/).waitFor();
  const issue = page.getByRole("button", { name: "Finding A · TURNING_PROFILE", exact: true });
  for (const width of [1280, 390, 320]) {
    await page.setViewportSize({ width, height: 740 });
    await issue.waitFor();
    await issue.scrollIntoViewIfNeeded();
    const box = await issue.boundingBox();
    assert.ok(box && box.width > 0 && box.x >= -1 && box.x + box.width <= width + 1);
    await issue.click({ trial: true });
    if (process.env.CADFORAI_SCREENSHOTS)
      await page.screenshot({ path: join(process.env.CADFORAI_SCREENSHOTS, "lathe-" + width + ".png") });
  }
  const saved = page.waitForResponse(
    (r) => r.url().endsWith("/api/v1/selection") && r.request().method() === "PUT" &&
      r.request().postDataJSON().items?.[0]?.kind === "finding",
  );
  await issue.click();
  assert.equal((await saved).status(), 200);
  const pick = run("viewer.selection").data;
  assert.ok(pick.active && pick.latest && pick.verified);
  assert.equal(pick.model, "foot@v1");
  assert.deepEqual(pick.items.rows[0].slice(0, 3), ["finding", report.id + "/A", "TURNING_PROFILE"]);
  assert.ok(pick.items.rows[0][5].every(Number.isFinite));
  assert.deepEqual(errors, []);
  assert.deepEqual(external, []);
});

test("open a folder or copy an isolated CAD preview from the startup screen", { timeout: 100000 }, async (t) => {
  const { page, cwd, run, save, button, text, errors, external } = await openViewer(t, true);
  const dialog = page.getByRole("dialog", { name: "Projects" });
  await dialog.waitFor();
  await text("Open a design or start a project");
  assert.equal(await dialog.getByRole("listitem").count(), 0);
  save(12);
  assert.equal(run("io.write", "model=foot", "path=foot.stl", "sidecar=false").ok, true);
  const original = readFileSync(join(cwd, "foot.stl"));
  await page.setViewportSize({ width: 390, height: 700 });
  await button("Open folder").click();
  await button("Browse").click();
  await button("Test hinge").click();
  const filter = page.getByLabel("Filter folders and models");
  await filter.fill("nothing matches");
  await text("No matches in this folder.");
  assert.ok(await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth));
  await filter.fill("foot");
  await button("Preview foot.stl").click();
  await dialog.waitFor({ state: "hidden" });
  await page.setViewportSize({ width: 1280, height: 780 });
  await page.getByRole("toolbar").waitFor();
  if (!(await button("Close inspector").isVisible())) await button("Inspector").click();
  await text("Read-only preview");
  if (process.env.CADFORAI_SCREENSHOTS)
    await page.screenshot({ path: join(process.env.CADFORAI_SCREENSHOTS, "home-preview.png") });
  await button("Copy into a new project").click();
  await page.getByLabel("New project name").fill("Foot copy");
  await button("Create and open").click();
  await page.locator("header .folder").filter({ hasText: "Foot copy" }).waitFor();
  await text("12 mm");
  await text("Shared workspace");
  assert.deepEqual(readFileSync(join(cwd, "foot.stl")), original);
  await button("Projects").click();
  await button("Open folder").click();
  await button("Browse").click();
  await button("Home folder").click();
  await button("Test hinge").click();
  await button("Preview foot.stl").waitFor();
  const switching = page.waitForResponse((response) => response.url().endsWith("/api/v1/project"));
  await button("Open this folder").click();
  const response = await switching;
  assert.ok(response.ok(), "Failed to open project, status " + response.status());
  await page.locator("header .folder").filter({ hasText: "Test hinge" }).waitFor();
  await text("12 mm");
  assert.deepEqual(errors, []);
  assert.deepEqual(external, []);
});

test(
  "live MCP saves update the gearbox unless the user pinned an older revision",
  { timeout: 120000 },
  async (t) => {
    const { page, button, opts, cli, errors, external, sample } = await openViewer(t);
    const python = join(dirname(cli), process.platform === "win32" ? "python.exe" : "python");
    if (!existsSync(python)) return t.skip("Requires the CAD virtual environment with the MCP extra");
    const client = fileURLToPath(new URL("./save_pose.py", import.meta.url));
    const savePose = (version, angle) =>
      execFileSync(python, [client, cli, String(version), String(angle)], {
        ...opts,
        timeout: 65000,
        encoding: "utf8",
      }).trim();
    await sample();
    const hinge = page.getByRole("slider", { name: "hinge", exact: true });
    assert.equal(await hinge.inputValue(), "65");
    let reloads = 0;
    page.on("load", () => reloads++);
    const revision = page.getByLabel("Model revision");
    const observed = (version, angle) =>
      page.waitForFunction(
        ([v, a]) =>
          document.querySelector('select[aria-label="Model revision"]')?.value === v &&
          document.querySelector('input[aria-label="hinge"]')?.value === a,
        [String(version), String(angle)],
      );
    const filter = page.getByLabel("Selection filter");
    const spread = page.getByRole("slider", { name: "Explode" });
    await filter.selectOption("part");
    await button("Isolate hinge_pin").click();
    await spread.press("ArrowRight");
    const saved = savePose(1, 30);
    if (saved === "missing-mcp") return t.skip("Install the MCP extra to exercise live saves");
    assert.equal(saved, "gearbox@v2");
    await observed(2, 30);
    await button("Show all parts (4 hidden)").waitFor();
    assert.equal(await filter.inputValue(), "part");
    assert.equal(await spread.inputValue(), "0.01");
    await page.getByRole("button", { name: /^Workspace activity/ }).click();
    const activity = page.getByRole("dialog", { name: "Workspace activity" });
    await activity.getByText("Saved gearbox v2", { exact: true }).waitFor();
    await activity.getByText("asm.pose", { exact: true }).waitFor();
    await button("Close activity").click();
    await revision.selectOption("1");
    await observed(1, 65);
    assert.equal(savePose(2, 85), "gearbox@v3");
    await revision.locator("option").filter({ hasText: "v3" }).waitFor({ state: "attached" });
    await observed(1, 65);
    await button("Follow latest").click();
    await observed(3, 85);
    assert.equal(reloads, 0);
    assert.deepEqual(errors, []);
    assert.deepEqual(external, []);
  },
);

test("the sample gears rotate on selectable posts that belong to the base", { timeout: 90000 }, async (t) => {
  const { page, button, canvas, sample, run, errors, external } = await openViewer(t);
  await sample();
  await button("lid").click();
  await button("Grid (G)").click();
  await button("Orthographic projection").click();
  await button("Fit model to top view").click();
  await page.waitForFunction(() => {
    const shown = [...document.querySelectorAll(".vc-cell.center")].filter(
      (el) => getComputedStyle(el).visibility === "visible",
    );
    return shown.length === 1 && shown[0].dataset.key === "0,0,1";
  });
  const shot = async (label) => {
    await page.mouse.move(2, 2);
    const bytes = await canvas.screenshot({
      path: process.env.CADFORAI_SCREENSHOTS && join(process.env.CADFORAI_SCREENSHOTS, label + ".png"),
    });
    return PNG.sync.read(bytes);
  };
  const mounted = await shot("gears-mounted");
  const driver = page.getByRole("spinbutton", { name: "input position" });
  await driver.fill("90");
  await driver.press("Enter");
  assert.equal(await page.getByRole("slider", { name: "input", exact: true }).inputValue(), "90");
  const turned = await shot("gears-turned");
  await button("pinion").click();
  const wheel = await shot("gears-wheel");
  await button("wheel").click();
  const posts = await shot("gears-posts");
  // Find each gear in the rendered image by hiding just that gear. Click
  // the exposed post through the bore with both gears visible again.
  const bounds = await canvas.boundingBox();
  const centre = (before, after) => {
    let sx = 0, sy = 0, pixels = 0, motion = 0;
    for (let i = 0; i < before.data.length; i += 4) {
      if (Math.abs(before.data[i] - after.data[i]) < 15 && Math.abs(before.data[i + 2] - after.data[i + 2]) < 15)
        continue;
      sx += (i / 4) % before.width;
      sy += Math.floor(i / 4 / before.width);
      pixels++;
      if (Math.abs(turned.data[i] - mounted.data[i]) > 25) motion++;
    }
    assert.ok(pixels > 1000 && motion > 100, "each gear must be visible and turn");
    return { x: sx / pixels * bounds.width / before.width, y: sy / pixels * bounds.height / before.height };
  };
  const positions = { pinion: centre(turned, wheel), wheel: centre(wheel, posts) };
  await button("pinion").click();
  await button("wheel").click();
  await page.getByLabel("Selection filter").selectOption("face");
  for (const gear of ["pinion", "wheel"]) {
    const ref = "base/" + gear + "_axle.post";
    const saved = page.waitForResponse(
      (r) =>
        r.url().endsWith("/api/v1/selection") &&
        r.request().method() === "PUT" &&
        r.request().postDataJSON().items?.[0]?.kind === "face",
    );
    await canvas.click({ position: positions[gear] });
    assert.equal((await saved).status(), 200);
    const pinned = "gearbox@v1::" + ref;
    await page.getByText(pinned, { exact: true }).waitFor();
    const pick = run("viewer.selection").data;
    assert.ok(pick.active && pick.verified && pick.latest);
    assert.equal(pick.items.rows[0][1], pinned);
    assert.equal(pick.pose.input, 90);
  }
  await page.getByText(/Browse faces \(/).click();
  await page.getByLabel("Filter faces").fill("_axle");
  const faces = page.getByRole("list", { name: "Named faces" });
  assert.equal(await faces.getByRole("listitem").count(), 2);
  await button("Focus on base/wheel_axle.post").click();
  if (process.env.CADFORAI_SCREENSHOTS)
    await page.screenshot({ path: join(process.env.CADFORAI_SCREENSHOTS, "gears-wheel-post.png") });
  assert.deepEqual(errors, []);
  assert.deepEqual(external, []);
});

test("the sample lid swings about a visible stationary hinge pin", { timeout: 90000 }, async (t) => {
  const { page, button, canvas, errors, external, sample } = await openViewer(t);
  await sample();
  const hinge = page.getByRole("slider", { name: "hinge", exact: true });
  const pin = button("hinge_pin");
  await pin.waitFor();
  assert.equal(await hinge.inputValue(), "65");
  assert.equal(await page.getByRole("slider", { name: "pin_mount" }).count(), 0);
  const shot = async (label) => {
    // The cube's hovered cell is also painted over the canvas screenshot.
    await page.mouse.move(2, 2);
    const data = await canvas.screenshot({
      path: process.env.CADFORAI_SCREENSHOTS && join(process.env.CADFORAI_SCREENSHOTS, label + ".png"),
    });
    return PNG.sync.read(data);
  };
  await shot("hinge-home");
  await button("Minimum hinge").click();
  assert.equal(await hinge.inputValue(), "0");
  await button("Maximum hinge").click();
  assert.equal(await hinge.inputValue(), "110");
  const field = page.getByRole("spinbutton", { name: "hinge position" });
  await field.fill("57.2");
  await field.press("Enter");
  assert.equal(await hinge.inputValue(), "57.2");
  await hinge.press("Shift+ArrowLeft");
  assert.equal(await hinge.inputValue(), "47.2");
  await button("Isolate hinge_pin").click();
  await button("Show all parts (4 hidden)").click();
  await button("Reset pose").click();
  await button("Grid (G)").click();
  await button("Orthographic projection").click();
  await hinge.press("End");
  await button("Fit model to front view").click();
  await page.waitForFunction(() => {
    const shown = [...document.querySelectorAll(".vc-cell.center")].filter(
      (el) => getComputedStyle(el).visibility === "visible",
    );
    return shown.length === 1 && shown[0].dataset.key === "0,-1,0";
  });
  const changes = (a, b) => {
    assert.deepEqual([a.width, a.height], [b.width, b.height]);
    const changed = [];
    for (let i = 0; i < a.data.length; i += 4) {
      if (Math.abs(a.data[i] - b.data[i]) > 25 || Math.abs(a.data[i + 2] - b.data[i + 2]) > 25)
        changed.push(i / 4);
    }
    return changed;
  };
  // Keep the camera fixed. Hiding just the pin must uncover the same patch
  // of the bore at each limit, while the lid's silhouette moves substantially.
  const atLimit = async (key, angle) => {
    await hinge.press(key);
    assert.equal(await hinge.inputValue(), String(angle));
    const visible = await shot("hinge-" + angle);
    await pin.click();
    const pixels = changes(visible, await shot("hinge-no-pin-" + angle));
    await pin.click();
    assert.ok(pixels.length > 100, "pin head must be visible from the front");
    return { visible, pixels };
  };
  const open = await atLimit("End", 110);
  const closed = await atLimit("Home", 0);
  const mask = new Set(closed.pixels);
  assert.ok(open.pixels.filter((p) => mask.has(p)).length > 0.95 * Math.max(mask.size, open.pixels.length));
  assert.ok(changes(open.visible, closed.visible).length > 2000, "lid must move");
  await button("Play hinge").click();
  await page.waitForFunction(() => Number(document.querySelector('input[aria-label="hinge"]').value) > 10);
  await button("Pause motion").click();
  await button("Reset pose").click();
  assert.equal(await hinge.inputValue(), "65");
  const filter = page.getByLabel("Selection filter");
  await filter.selectOption("part");
  await filter.selectOption("face");
  await page.getByText(/Browse faces \(/).click();
  await page.getByLabel("Filter faces").fill("hinge_middle");
  const picked = "lid/hinge_middle.knuckle";
  await button("Select " + picked).click();
  await page.getByText("gearbox@v1::" + picked, { exact: true }).waitFor();
  await button("Focus on " + picked).click();
  await page.getByText("Ask your AI", { exact: true }).click();
  await page.getByLabel("Custom AI prompt").fill("Check this hinge.");
  assert.ok(await button("Copy prompt").isEnabled());
  if (process.env.CADFORAI_SCREENSHOTS)
    await page.screenshot({ path: join(process.env.CADFORAI_SCREENSHOTS, "hinge-focus.png") });
  assert.deepEqual(errors, []);
  assert.deepEqual(external, []);
});

test(
  "inspect, annotate, follow revisions and import on large and compact displays",
  { timeout: 180000 },
  async (t) => {
    const { cwd, page, button, canvas, text, save, run, errors, external, sample } = await openViewer(t);
    await sample();
    await canvas.waitFor();
    await text("Watching");
    await button("Play hinge").waitFor();
    await button("Fit model to top view").click();
    await canvas.click();
    await button("Add a note").waitFor();
    await page.getByRole("slider", { name: "hinge", exact: true }).press("ArrowRight");
    await button("Add a note").waitFor({ state: "hidden" });
    await button("Play input").click();
    await button("Pause motion").click();
    await button("Reset pose").click();
    save(8);
    assert.equal(run("io.write", "model=foot", "path=foot.stl", "sidecar=false").ok, true);
    await button("foot mesh · 1 version").click();
    await text("8 mm");
    assert.equal(new URL(page.url()).search, "");
    await button("Connect an AI").click();
    await page.getByLabel("AI client", { exact: true }).selectOption("codex");
    const config = page.getByLabel("Client settings");
    await config.waitFor();
    assert.match(await config.inputValue(), /\[mcp_servers\.cad-for-ai\]/);
    await button("Check again").click();
    await button("Show diagnostics").click();
    await page.getByText(/protocol=1/).waitFor();
    await page.keyboard.press("Escape");
    await page.getByRole("dialog").waitFor({ state: "hidden" });
    await canvas.click();
    await button("Add a note").click();
    await page.getByLabel("Note text").fill("Confirm the dimensions.");
    page.once("dialog", (dialog) => dialog.dismiss());
    await button("gearbox asm · 1 version").click();
    assert.equal(await page.getByLabel("Note text").inputValue(), "Confirm the dimensions.");
    await button("Projects").click();
    await button("New project").click();
    await page.getByLabel("Project name").fill("Interrupted");
    page.once("dialog", (dialog) => dialog.dismiss());
    await button("Create project").click();
    await button("Close projects").click();
    assert.equal(await page.getByLabel("Note text").inputValue(), "Confirm the dimensions.");
    await button("Save note").click();
    await button("Mark done").waitFor();
    const pick = run("viewer.selection").data;
    assert.equal(pick.verified, true);
    assert.equal(pick.model, "foot@v1");
    const id = run("viewer.notes").data.notes.rows[0][0];
    await page
      .locator(".read-receipt")
      .filter({ hasText: /retrieved this note/ })
      .waitFor();
    assert.equal(
      run("viewer.notes", "answer=" + JSON.stringify([id]), "reply=Checked the test part.", "done=false").ok,
      true,
    );
    await text("Checked the test part.");
    await page.locator(".read-receipt").waitFor({ state: "hidden" });
    await button("Details").click();
    save(6);
    const menu = page.getByLabel("Model revision");
    await menu.waitFor();
    await text("6 mm");
    await menu.selectOption("1");
    await text("8 mm");
    save(4);
    await menu.locator("option").filter({ hasText: "v3" }).waitFor({ state: "attached" });
    assert.equal(await menu.inputValue(), "1");
    await button("Follow latest").click();
    await text("4 mm");
    await page.getByLabel("Compare with").selectOption("1");
    await text("v3 minus v1");
    await text("-1,584 mm³");
    await button("v1").click();
    await button("v3").click();
    await button("Overlay").click();
    await button("Close comparison").click();
    await button("Section (S)").click();
    await page.getByLabel("Section axis").selectOption("x");
    await button("Flip").click();
    await button("Analyze").click();
    await text("72 mm²");
    await text("44 mm");
    for (const [width, height] of [
      [1280, 780],
      [660, 628],
      [390, 726],
    ]) {
      await page.setViewportSize({ width, height });
      await page.getByRole("toolbar").waitFor();
      for (const control of [
        menu,
        button("Fit model"),
        button("Flip"),
        button("Analyze"),
        page.getByLabel("Section axis"),
        button("Measure (M)"),
        button("Grid (G)"),
        button("Close inspector"),
      ]) {
        const unobscured = await control.evaluate((el) => {
          const r = el.getBoundingClientRect();
          return (
            r.left >= 0 &&
            r.right <= innerWidth &&
            r.top >= 0 &&
            r.bottom <= innerHeight &&
            el.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2))
          );
        });
        assert.equal(unobscured, true, "Occluded control on " + width + "px: " + control);
      }
    }
    await button("Close section").click();
    await button("Orthographic projection").click();
    await button("Fit model").click();
    await page.setViewportSize({ width: 1280, height: 780 });
    const chooser = page.waitForEvent("filechooser");
    await button("Open model").click();
    await (await chooser).setFiles(join(cwd, "foot.stl"));
    await text("Unitless file. Confirm dimensions in millimeters.");
    assert.equal(await button("Pin note (P)").isDisabled(), true);
    await text("8 mm");
    await assertCentered(page, canvas, button);
    await button("Save to project").click();
    assert.equal(await button("Save model").isDisabled(), true);
    await page.getByLabel("New model name").fill("second_foot");
    await button("Save model").click();
    await text("Shared workspace");
    await page.getByRole("heading", { name: "second_foot", exact: true }).waitFor();
    assert.equal(run("measure.bbox", "model=second_foot@v1").ok, true);
    await button("Project panel").click();
    await button("foot.stl").click();
    await text("Read-only preview");
    await text("8 mm");
    assert.equal(run("io.write", "model=foot@v3", "path=foot.stl", "sidecar=false").ok, true);
    await text("4 mm");
    await button("Section (S)").click();
    await button("Analyze").click();
    await text("72 mm²");
    assert.deepEqual(errors, []);
    assert.deepEqual(external, []);
  },
);

test(
  "manage browser projects, thumbnails and display preferences across real workspace changes",
  { timeout: 150000 },
  async (t) => {
    const { root, cwd, page, button, text, save, run, errors, external, sample } = await openViewer(t);
    const projects = button("Projects");
    const dialog = page.getByRole("dialog", { name: "Projects" });
    const theme = page.getByLabel("Theme", { exact: true });
    const keys = page.getByRole("checkbox", { name: "Single-key shortcuts" });
    const current = async (name) => {
      await page.locator("header .folder").filter({ hasText: name }).waitFor();
      await text("Watching");
      assert.equal(new URL(page.url()).search, "");
    };
    const exposed = async (control) => {
      await control.scrollIntoViewIfNeeded();
      assert.ok(
        await control.evaluate((el) => {
          const r = el.getBoundingClientRect();
          return (
            r.left >= 0 &&
            r.top >= 0 &&
            r.right <= innerWidth &&
            r.bottom <= innerHeight &&
            el.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2))
          );
        }),
        "Inaccessible control: " + control,
      );
    };
    await current("Test hinge");
    const previous = await page.context().newPage();
    await previous.goto(run("view", cwd, "--url", "--json").url);
    await previous.getByText("Watching", { exact: true }).waitFor();
    await page.bringToFront();
    const thumb = page.waitForResponse((r) => r.url().endsWith("/api/v1/thumbnail"));
    save(12);
    await text("12 mm");
    assert.equal((await thumb).status(), 200);
    const downloading = page.waitForEvent("download");
    await button("Save PNG").click();
    const download = await downloading;
    assert.equal(download.suggestedFilename(), "cad-view.png");
    const image = PNG.sync.read(readFileSync(await download.path()));
    assert.ok(image.width > 200 && image.height > 200);
    await projects.click();
    const preview = button("Open Test hinge").locator("img");
    await preview.waitFor();
    await preview.evaluate((el) => el.decode());
    assert.deepEqual(await preview.evaluate((el) => [el.naturalWidth, el.naturalHeight]), [320, 200]);
    await button("Pin Test hinge").click();
    await button("Unpin Test hinge").waitFor();
    await theme.selectOption("dark");
    await page.locator("html[data-theme=dark]").waitFor();
    await keys.uncheck();
    await page.locator(".projects-prefs input:not(:checked):enabled").waitFor();
    for (const [width, height] of [
      [1280, 780],
      [660, 500],
      [390, 680],
      [320, 568],
    ]) {
      await page.setViewportSize({ width, height });
      assert.ok(await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth));
      if (process.env.CADFORAI_SCREENSHOTS)
        await page.screenshot({ path: join(process.env.CADFORAI_SCREENSHOTS, "projects-" + width + ".png") });
      for (const control of [
        button("Close projects"),
        button("New project"),
        button("Open folder"),
        button("Open file"),
        button("Try the sample project"),
        button("Unpin Test hinge"),
        theme,
        keys,
      ])
        await exposed(control);
    }
    await button("New project").click();
    await page.getByLabel("Project name").fill("Desk hinge");
    await exposed(button("Create project"));
    await button("Create project").click();
    await page.setViewportSize({ width: 1280, height: 780 });
    await current("Desk hinge");
    await previous.bringToFront();
    await previous.getByRole("alert").filter({ hasText: "This tab is disconnected" }).waitFor();
    assert.equal(await previous.locator("header .folder").innerText(), "Test hinge");
    await previous.close();
    await text("Inspect a model");
    await page.locator("html[data-theme=dark]").waitFor();
    const desk = join(root, "CAD_For_AI", "Desk hinge");
    assert.deepEqual(JSON.parse(readFileSync(join(desk, "cadforai.json"), "utf8")), { cadforai: 1 });
    await projects.click();
    assert.equal(await keys.isChecked(), false);
    assert.equal(await theme.inputValue(), "dark");
    await button("New project").click();
    await page.getByLabel("Project name").fill("Desk hinge");
    await button("Create project").click();
    await dialog.getByRole("alert").filter({ hasText: "already exists" }).waitFor();
    await button("Open Test hinge").click();
    await current("Test hinge");
    await text("12 mm");
    await page.keyboard.press("s");
    assert.equal(await button("Section").getAttribute("aria-pressed"), "false");
    await projects.click();
    await keys.check();
    await theme.selectOption("light");
    await page.locator("html[data-theme=light]").waitFor();
    await page.keyboard.press("Escape");
    await dialog.waitFor({ state: "hidden" });
    await page.keyboard.press("s");
    await button("Close section").click();
    await projects.click();
    await button("Open folder").click();
    await page.getByLabel("Folder path").fill(desk);
    await button("Open project").click();
    await current("Desk hinge");
    await projects.click();
    await sample("Try the sample project");
    await current("Gearbox");
    await button("Play hinge").click();
    await button("Pause motion").click();
    await projects.click();
    await button("Remove Desk hinge from recents").click();
    await button("Open Desk hinge").waitFor({ state: "hidden" });
    await button("Clear recents").click();
    await button("Clear list").click();
    await text("Projects you open will appear here.");
    assert.equal(run("io.write", "model=foot", "path=foot.stl", "sidecar=false").ok, true);
    const chooser = page.waitForEvent("filechooser");
    await button("Open file").click();
    await (await chooser).setFiles(join(cwd, "foot.stl"));
    await text("12 mm");
    await text("Read-only preview");
    await projects.click();
    await text("Projects you open will appear here.");
    assert.deepEqual(errors, []);
    assert.deepEqual(external, []);
  },
);

test(
  "revision previews keep their pinned thumbnails across live saves and preserve drafts",
  { timeout: 155000 },
  async (t) => {
    const { page, button, canvas, save, run, text, external, errors } = await openViewer(t);
    const gallery = page.getByRole("dialog", { name: "Revision previews" });
    await text("Watching");
    for (const height of [3, 5, 7, 9, 11, 13, 15]) save(height);
    await text("15 mm");
    const picker = button("Revision previews");
    await picker.click();
    await gallery.locator("img").nth(5).waitFor();
    assert.equal(await gallery.locator("img").count(), 6);
    assert.equal(new Set(await gallery.locator("img").evaluateAll((els) => els.map((el) => el.src))).size, 6);
    const selected = gallery.locator("[aria-current=true]");
    assert.ok((await selected.innerText()).includes("v7"));
    for (const [width, height] of [
      [1280, 780],
      [720, 800],
      [320, 520],
    ]) {
      await page.setViewportSize({ width, height });
      await button("Older revisions").click({ trial: true });
      assert.ok(
        await gallery.evaluate(
          (el) =>
            el.scrollWidth <= el.clientWidth + 1 && el.getBoundingClientRect().bottom <= innerHeight + 1,
        ),
      );
      if (process.env.CADFORAI_SCREENSHOTS)
        await page.screenshot({
          path: join(process.env.CADFORAI_SCREENSHOTS, "revisions-" + width + ".png"),
        });
    }
    await button("Older revisions").click();
    await gallery.locator("img").first().waitFor();
    const first = gallery.getByRole("button", { name: /^v1\b/ });
    await first.waitFor();
    save(17);
    await gallery.getByText(/^History changed/).waitFor();
    assert.equal(await gallery.locator("img").count(), 1);
    assert.ok(!run("viewer.selection").data.active);
    await first.click();
    await gallery.waitFor({ state: "hidden" });
    await page.setViewportSize({ width: 1280, height: 780 });
    await text("3 mm");
    assert.equal(await page.getByLabel("Model revision").inputValue(), "1");
    await canvas.click();
    await button("Add a note").click();
    await page.getByLabel("Note text").fill("Do not drop my note");
    await picker.click();
    await button("Newer revisions").click();
    await gallery.locator("img").nth(5).waitFor();
    page.once("dialog", (dialog) => dialog.dismiss());
    await gallery.getByRole("button", { name: /^v8\b/ }).click();
    assert.ok(await gallery.isVisible());
    await button("Close revision previews").click();
    assert.equal(await page.getByLabel("Note text").inputValue(), "Do not drop my note");
    assert.deepEqual(errors, []);
    assert.deepEqual(external, []);
  },
);

test(
  "agent distance callouts replay measured endpoints without publishing a human pick",
  { timeout: 110000 },
  async (t) => {
    const { page, button, canvas, save, run, errors, external, text } = await openViewer(t);
    await text("Watching");
    save(8);
    await text("8 mm");
    const card = page.getByRole("region", { name: "AI callout" });
    const label = page.locator(".viewport-distance");
    await button("Fit model to top view").click();
    const pick = page.waitForResponse((r) => r.url().endsWith("/api/v1/selection"));
    await canvas.click();
    assert.equal((await pick).status(), 200);
    const original = run("viewer.selection").data;
    assert.ok(original.verified && original.active);
    const distance = run("measure.distance", "a=foot@v1::foot.top", "b=foot@v1::foot.bottom");
    assert.ok(distance.ok && distance.data.distance_mm === 8);
    assert.ok(run("viewer.focus", "result=" + distance.id, "text=The measured wall height").ok);
    await card.getByText("Minimum distance · 8 mm", { exact: true }).waitFor();
    assert.equal(await label.isVisible(), false);
    await card.getByRole("button", { name: "Show", exact: true }).click();
    await card.waitFor({ state: "hidden" });
    await label.filter({ hasText: "8 mm" }).waitFor();
    await button("Show dimension").waitFor();
    assert.equal((await label.textContent()).trim(), "8 mm");
    const after = run("viewer.selection").data;
    assert.equal(after.active, true);
    assert.equal(after.model, original.model);
    assert.deepEqual(after.items.rows, original.items.rows);
    if (process.env.CADFORAI_SCREENSHOTS)
      await page.screenshot({ path: join(process.env.CADFORAI_SCREENSHOTS, "agent-distance.png") });
    await page.keyboard.press("Escape");
    await button("Show dimension").click();
    await label.waitFor();
    save(12);
    await button("Follow latest").click();
    await label.waitFor({ state: "hidden" });
    await button("Details").click();
    await text("12 mm");
    assert.deepEqual(errors, []);
    assert.deepEqual(external, []);
  },
);

test(
  "posed distances reset on hinge motion, isolation and exploded views",
  { timeout: 115000 },
  async (t) => {
    const { page, sample, button, run, errors, external } = await openViewer(t);
    await sample();
    const measured = run(
      "measure.distance",
      "a=gearbox@v1::lid/lid.top",
      "b=gearbox@v1::base/base.top",
      'pose={"hinge":30}',
    );
    assert.ok(measured.ok && measured.data.distance_mm > 0);
    assert.ok(run("viewer.focus", "result=" + measured.id).ok);
    const card = page.getByRole("region", { name: "AI callout" });
    const label = page.locator(".viewport-distance");
    const hinge = page.getByRole("slider", { name: "hinge", exact: true });
    const explode = page.getByRole("slider", { name: "Explode", exact: true });
    await card.getByRole("button", { name: "Show", exact: true }).click();
    await label.waitFor();
    await button("Details").click();
    assert.equal(await hinge.inputValue(), "30");
    await hinge.press("End");
    assert.equal(await hinge.inputValue(), "110");
    await label.waitFor({ state: "hidden" });
    await page.getByRole("navigation").getByRole("button", { name: "Checks", exact: true }).click();
    await button("Show dimension").click();
    await label.waitFor();
    await button("Isolate base").click();
    await label.waitFor({ state: "hidden" });
    await button("Show dimension").click();
    await label.waitFor();
    await explode.press("End");
    await label.waitFor({ state: "hidden" });
    await button("Show dimension").click();
    await label.waitFor();
    assert.equal(await explode.inputValue(), "0");
    await button("Details").click();
    assert.equal(await hinge.inputValue(), "30");
    assert.deepEqual(errors, []);
    assert.deepEqual(external, []);
  },
);

test(
  "camera following is opt in, bound to one revision and never changes the human selection",
  { timeout: 115000 },
  async (t) => {
    const { page, button, canvas, save, run, text, errors, external } = await openViewer(t);
    await text("Watching");
    save(8);
    await text("8 mm");
    const checkbox = page.getByRole("checkbox", { name: "Follow AI camera" });
    const card = page.getByRole("region", { name: "AI callout" });
    const face = page.getByRole("button", { name: "Fit model to top view", exact: true });
    const direction = () => face.evaluate((el) => getComputedStyle(el.closest(".vc-face")).transform);
    const send = async (name, msg) => {
      assert.ok(run("viewer.focus", "target=foot@v1::foot." + name, "text=" + msg).ok);
      await card.getByText(msg, { exact: true }).waitFor();
      await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))));
    };
    assert.ok(!(await checkbox.isChecked()));
    const original = await direction();
    await send("top", "Wait for consent");
    assert.equal(await direction(), original);
    await checkbox.check();
    assert.equal(await direction(), original);
    await send("top", "Frame the top face");
    assert.notEqual(await direction(), original);
    assert.equal(run("viewer.selection").data.active, false);
    await card.getByRole("button", { name: "Stop following" }).click();
    assert.ok(!(await checkbox.isChecked()));
    await card.getByRole("button", { name: "Dismiss" }).click();
    await checkbox.check();
    const picked = page.waitForResponse((r) => r.url().endsWith("/api/v1/selection"));
    await canvas.click();
    await picked;
    await button("Add a note").click();
    await page.getByLabel("Note text").fill("Preserve the draft");
    const kept = await direction();
    await send("bottom", "Do not interrupt");
    assert.equal(await direction(), kept);
    assert.equal(await page.getByLabel("Note text").inputValue(), "Preserve the draft");
    await page.getByLabel("Note text").fill("");
    await card.getByRole("button", { name: "Dismiss" }).click();
    await button("Details").click();
    save(12);
    await text("12 mm");
    assert.ok(!(await checkbox.isChecked()));
    await checkbox.check();
    await send("top", "Look at v1");
    await text("12 mm");
    assert.equal(await page.getByLabel("Model revision").inputValue(), "2");
    assert.deepEqual(errors, []);
    assert.deepEqual(external, []);
  },
);

test("signed AI callouts wait for Show and keep the last human pick intact", { timeout: 125000 }, async (t) => {
  const { page, run, save, text, canvas, button, errors, external } = await openViewer(t);
  const card = page.getByRole("region", { name: "AI callout" });
  const action = (name) => card.getByRole("button", { name, exact: true });
  const dismiss = async (name) => {
    const sent = page.waitForResponse((response) => response.url().endsWith("/api/v1/focus/dismiss"));
    await action(name).click();
    assert.equal((await sent).status(), 200);
    await card.waitFor({ state: "hidden" });
  };
  await text("Watching");
  save(8);
  await text("8 mm");
  save(12);
  await text("12 mm");
  await button("Fit model to top view").click();
  const gotPick = page.waitForResponse((response) => response.url().endsWith("/api/v1/selection"));
  await canvas.click();
  assert.equal((await gotPick).status(), 200);
  const original = run("viewer.selection").data;
  assert.ok(original.verified && original.active && original.model === "foot@v2");
  const focus = (message) => run("viewer.focus", "target=foot@v1::foot.top", "text=" + message);
  const note = "<b>Compare the original top face</b>";
  assert.ok(focus(note).data.queued);
  await card.getByText(note, { exact: true }).waitFor();
  assert.equal(await card.locator("b").count(), 0);
  await text("12 mm");
  await dismiss("Dismiss");
  await text("12 mm");
  await button("Add a note").click();
  await page.getByLabel("Note text").fill("Unsaved work");
  assert.ok(focus("Compare v1").data.queued);
  await card.waitFor();
  page.once("dialog", (dialog) => dialog.dismiss());
  await action("Show").click();
  assert.equal(await page.getByLabel("Note text").inputValue(), "Unsaved work");
  assert.equal(await card.isVisible(), true);
  page.once("dialog", (dialog) => dialog.accept());
  await dismiss("Show");
  await text("8 mm");
  assert.equal(await page.getByLabel("Model revision").inputValue(), "1");
  await button("Follow latest").waitFor();
  const after = run("viewer.selection").data;
  assert.equal(after.model, original.model);
  assert.deepEqual(after.items.rows, original.items.rows);
  assert.ok(after.verified && after.active);
  assert.ok(run("mesh.primitive", "shape=sphere", "r_mm=6", "segments=24", "save_as=ball").ok);
  const report = run("check.fdm", "model=ball@v1");
  assert.ok(report.ok);
  assert.ok(run("viewer.focus", "result=" + report.id, "finding=A", "text=Review this overhang").ok);
  await card.getByText(report.id + " · Finding A", { exact: true }).waitFor();
  await dismiss("Show");
  await button("Finding A · FDM_OVERHANG").waitFor();
  assert.deepEqual(run("viewer.selection").data.items.rows, original.items.rows);
  await page.setViewportSize({ width: 320, height: 540 });
  assert.ok(focus("A".repeat(900)).data.queued);
  await card.waitFor();
  for (const name of ["Show", "Dismiss"]) {
    const box = await action(name).boundingBox();
    assert.ok(box && box.x >= 0 && box.x + box.width <= 320 && box.y >= 0 && box.y + box.height <= 540);
  }
  await dismiss("Dismiss");
  assert.deepEqual(errors, []);
  assert.deepEqual(external, []);
});
