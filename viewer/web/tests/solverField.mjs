import assert from "node:assert/strict";
import { test } from "node:test";
import { join } from "node:path";
import { PNG } from "pngjs";
import AxeBuilder from "@axe-core/playwright";

async function capture(page, label) {
  if (process.env.CADFORAI_SCREENSHOTS)
    await page.screenshot({ path: join(process.env.CADFORAI_SCREENSHOTS, "field-" + label + ".png") });
}

function solve(run, model = "beam", prefix = "") {
  const args = [
    "fe.voxel_static",
    "model=" + model,
    "voxel_mm=2",
    "compare_voxel_mm=3",
    ...(prefix ? [] : ["grid_tolerance_ratio=0.01"]),
    "material=material:pla",
    "fixtures=" + JSON.stringify([prefix + "beam.side[-x]"]),
    "loads=" + JSON.stringify([{ at: prefix + "beam.side[+x]", force_n: [0, 0, -12] }]),
  ];
  let result;
  try {
    result = run(...args);
  } catch (error) {
    // The tight grid limit intentionally produces a completed analysis
    // with an incomplete verdict (CLI exit 1), still available for review.
    if (prefix || error.status !== 1) throw error;
    result = JSON.parse(error.stdout);
  }
  assert.equal(result.ok, true);
  if (!prefix) assert.equal(result.verdict, "incomplete");
  assert.equal(JSON.parse(run("show", result.id, "data.comparison_voxel_mm").text), 3);
  assert.ok(result.data.max_grid_change_ratio > 0);
  assert.equal(result.data.max_von_mises_mpa, 8.91);
  assert.ok(result.files.field_samples.endsWith("-fe_nodes.json"));
  return result.id;
}
async function inspect(page) {
  await page.getByRole("navigation").getByRole("button", { name: "Checks", exact: true }).click();
  await page.getByRole("button", { name: /^fe\.voxel_static/ }).click();
  return page.getByRole("region", { name: "Solver field" });
}

export function testFields(openViewer) {
  test(
    "tetrahedral fields switch between integration points, nodes, negative temperatures and mode shapes",
    { timeout: 170000 },
    async (t) => {
      const { page, text, run, button, errors, external } = await openViewer(t);
      await text("Watching");
      assert.ok(run("mesh.primitive","shape=box","size_mm=[40,8,6]","feature=bar","save_as=bar").ok);
      await text("6 mm");
      const view=page.getByRole("region",{name:"Solver field"});
      const quantity=view.getByLabel("Field quantity");
      const field=async (op,...args)=>{
        const out=run(op,"model=bar@v1","size_mm=3","material=material:al6061",...args);
        assert.ok(out.ok);
        await page.getByRole("navigation").getByRole("button",{name:"Checks",exact:true}).click();
        await page.getByRole("button",{name:new RegExp("^"+op.replace(".","\\."))}).click();
        await view.getByText(out.id,{exact:true}).waitFor();
        const label=page.locator(".field-summary").filter({hasText:out.id});
        assert.ok(await label.evaluate(el=>el.scrollWidth<=el.clientWidth+1));
        const loading=page.waitForResponse(r=>r.url().endsWith("/api/v1/field"));
        await button("Show solver field").click();
        const response=await loading;
        assert.equal(response.status(),200,JSON.stringify((await response.json()).error));
        await view.getByRole("status").waitFor();
        assert.ok(await view.evaluate(el=>el.scrollWidth<=el.clientWidth+1));
      };
      const fixed='fixtures=["bar.side[-x]"]';
      await field("fe.tet_static",fixed,'loads=[{"at":"bar.side[+x]","force_n":[0,0,-12]}]');
      await view.getByText("Peak integration point").waitFor();
      await quantity.selectOption({label:"Displacement"});
      await view.getByText("Peak node").waitFor();
      await view.getByLabel("Minimum percentage of range").selectOption("90");
      await button("Centre peak").click();
      await button("Clear solver field").click();
      await field("fe.thermal",'temps={"bar.side[-x]":-40,"bar.side[+x]":-5}');
      await view.getByText("Peak -5 °C").waitFor();
      await view.getByText("-40 °C",{exact:true}).waitFor();
      await capture(page,"temperature");
      await button("Clear solver field").click();
      await field("fe.modal",fixed,"n=3");
      await quantity.selectOption("2");
      assert.match(await quantity.locator("option:checked").innerText(),/Mode 3 .*Hz/);
      await capture(page,"vibration");
      for (const width of [320,390,1280]) {
        await page.setViewportSize({width,height:width===320?540:780});
        if (!(await view.isVisible())) await button("Inspector").click();
        await quantity.scrollIntoViewIfNeeded();
        await quantity.click({trial:true});
        assert.ok(await view.evaluate(el=>el.scrollWidth<=el.clientWidth+1));
        await capture(page,"vibration-"+width);
      }
      await button("Clear solver field").click();
      await field("fe.buckling",fixed,'loads=[{"at":"bar.side[+x]","force_n":[-100,0,0]}]',"n=2");
      await quantity.selectOption("1");
      assert.match(await quantity.locator("option:checked").innerText(),/Mode 2 .*load/);
      await button("Clear solver field").click();
      assert.deepEqual(errors,[]);
      assert.deepEqual(external,[]);
    },
  );
  test(
    "solver field uses saved stress and deflection, preserves the pick and disappears on a revision change",
    { timeout: 155000 },
    async (t) => {
      const { page, canvas, button, text, run, errors, external } = await openViewer(t);
      const red = async () => {
        await page.mouse.move(1, 1);
        await page.evaluate(
          () => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))),
        );
        const view = PNG.sync.read(
          await canvas.screenshot({
            style: ".viewport-pins, .review-notices { visibility:hidden!important; }",
          }),
        );
        let n = 0;
        for (let i = 0; i < view.data.length; i += 4)
          if (view.data[i] > 170 && view.data[i + 1] < 110 && view.data[i + 2] < 148) n++;
        return n;
      };
      await text("Watching");
      const save = (h) =>
        run("mesh.primitive", "shape=box", "size_mm=[40,8," + h + "]", "feature=beam", "save_as=beam");
      assert.ok(save(6).ok);
      await text("6 mm");
      await canvas.click();
      await button("Add a note").waitFor();
      const before = run("viewer.selection").data;
      assert.equal(before.model, "beam@v1");
      const id = solve(run);
      const panel = await inspect(page);
      await panel.getByText(id, { exact: true }).waitFor();
      const finding = page.locator(".viewport-pin.finding button").first();
      await finding.waitFor();
      const noField = await red();
      let calls = 0;
      page.on("request", (r) => {
        if (r.url().endsWith("/api/v1/field")) calls++;
      });
      const response = page.waitForResponse((r) => r.url().endsWith("/api/v1/field"));
      await button("Show solver field").click();
      const reply = await response;
      const data = await reply.json();
      assert.equal(reply.status(), 200, JSON.stringify(data.error));
      assert.equal(data.result, id);
      assert.equal(data.nodes, 420);
      assert.equal(data.grid.coarse_mm, 3);
      assert.equal(data.grid.limit_ratio, 0.01);
      await panel.getByText("Exceeds the 1% limit", { exact: true }).waitFor();
      assert.equal(data.model, "beam@v1");
      const kind = panel.getByLabel("Field quantity");
      await panel.getByText("Peak 8.9106 MPa").waitFor();
      const peakPin = page.getByRole("button", { name: /^Centre field peak/ });
      await peakPin.waitFor();
      assert.match(await peakPin.getAttribute("aria-label"), /Von Mises stress/);
      assert.equal(await finding.count(), 0);
      await panel.getByText(/W_LOW_RESOLUTION/).waitFor();
      await panel.getByText(/420 of 420 samples/).waitFor();
      await panel.getByText(/Peak node/).scrollIntoViewIfNeeded();
      const stress = await red();
      assert.ok(stress > noField + 40, "stress samples must be drawn on the actual model");
      await capture(page, "stress");
      await button("Dark theme").click();
      await capture(page, "stress-dark");
      const dark = await new AxeBuilder({ page }).analyze();
      assert.deepEqual(
        dark.violations.filter((v) => ["serious", "critical"].includes(v.impact)).map((v) => v.id),
        [],
      );
      await button("Light theme").click();
      await kind.selectOption("displacement");
      await panel.getByText("Peak 0.50597 mm").waitFor();
      assert.match(await peakPin.getAttribute("aria-label"), /Displacement/);
      const all = await red();
      assert.ok(all > noField + 60);
      const cutoff = panel.getByLabel("Minimum percentage of peak");
      await cutoff.selectOption("100");
      const limited = await red();
      assert.ok(limited > noField && limited < all, "threshold must change the displayed samples");
      const peak = data.rows.reduce((a, b) => (a[5] >= b[5] ? a : b));
      assert.equal(
        await panel.locator("dt").filter({ hasText: "Peak node" }).locator("+ dd").innerText(),
        String(peak[0]),
      );
      await button("Centre peak").click();
      await peakPin.click();
      assert.deepEqual(run("viewer.selection").data.items, before.items);
      await page.evaluate(() =>
        Object.defineProperty(navigator, "clipboard", {
          configurable: true,
          value: {
            writeText: async (text) => {
              window.fieldRequest = text;
            },
          },
        }),
      );
      await button("Copy field request").click();
      const request = await page.evaluate(() => window.fieldRequest);
      assert.ok(request.includes(id) && request.includes("beam@v1") && request.includes("data.max_disp_mm"));
      assert.ok(request.includes("data.grid_comparison"));
      assert.ok(!request.includes(".cadforai"));
      await button("Fit model").click();
      await cutoff.selectOption("0");
      await panel.getByLabel("Show through solid").uncheck();
      await button("Section (S)").click();
      await panel.getByText(/Section cuts can hide samples/).waitFor();
      await button("Close section").click();
      await panel.getByLabel("Show through solid").check();
      assert.equal(calls, 1, "quantity, threshold and clip use the same verified table");
      for (const width of [320, 390, 1280]) {
        await page.setViewportSize({ width, height: width === 320 ? 540 : 780 });
        await kind.scrollIntoViewIfNeeded();
        assert.ok(await panel.evaluate((el) => el.scrollWidth <= el.clientWidth + 1));
        await capture(page, "displacement-" + width);
        const grid = panel.locator(".grid-review");
        await grid.scrollIntoViewIfNeeded();
        assert.ok(await grid.evaluate((el) => {
          const box = el.getBoundingClientRect();
          return box.left >= 0 && box.right <= innerWidth && box.top >= 0 && box.bottom <= innerHeight;
        }));
        await capture(page, "grid-" + width);
      }
      const audit = await new AxeBuilder({ page }).analyze();
      assert.deepEqual(
        audit.violations.filter((v) => v.impact === "serious" || v.impact === "critical").map((v) => v.id),
        [],
      );
      await button("Clear solver field").click();
      await finding.waitFor();
      assert.equal(await peakPin.count(), 0);
      await button("Show solver field").waitFor();
      assert.ok((await red()) <= noField + 5, "clearing a field removes the evidence");
      await button("Show solver field").click();
      await button("Clear solver field").waitFor();
      assert.ok(save(10).ok);
      await panel.waitFor({ state: "detached" });
      await button("Details").click();
      await text("10 mm");
      assert.ok((await red()) <= noField + 5, "a newer model cannot display old stresses");
      assert.deepEqual(errors, []);
      assert.deepEqual(external, []);
    },
  );

  test(
    "a solver field for one assembly part requires its original home placement",
    { timeout: 115000 },
    async (t) => {
      const { page, text, run, button, errors, external } = await openViewer(t);
      await text("Watching");
      assert.ok(run("mesh.primitive", "shape=box", "size_mm=[40,8,6]", "feature=beam", "save_as=beam").ok);
      await text("6 mm");
      const parts = { fixed: "fixture:cube", member: "beam@v1" };
      const placements = {
        member: [
          [1, 0, 0, 30],
          [0, 1, 0, 0],
          [0, 0, 1, 1],
          [0, 0, 0, 1],
        ],
      };
      const joints = [
        { name: "slide", kind: "prismatic", parent: "fixed", child: "member", axis: "+x", range_mm: [0, 10] },
      ];
      assert.ok(
        run(
          "asm.create",
          "parts=" + JSON.stringify(parts),
          "placements=" + JSON.stringify(placements),
          "joints=" + JSON.stringify(joints),
          "save_as=fixture_assembly",
        ).ok,
      );
      await button("fixture assembly asm · 1 version").click();
      const slider = page.getByRole("slider", { name: "slide", exact: true });
      await slider.press("End");
      solve(run, "fixture_assembly@v1", "member/");
      const panel = await inspect(page);
      const show = button("Show solver field");
      await show.waitFor();
      assert.ok(await show.isDisabled());
      await button("Details").click();
      await button("Reset pose").click();
      await inspect(page);
      await show.click();
      await panel.getByText(/member at home/).waitFor();
      await panel.getByText("No grid limit set.", { exact: true }).waitFor();
      await capture(page, "assembly");
      await button("Clear solver field").click();
      let release;
      const waiting = new Promise((resolve) => {
        release = resolve;
      });
      let fetched;
      const received = new Promise((resolve) => {
        fetched = resolve;
      });
      let done;
      const delivered = new Promise((resolve) => {
        done = resolve;
      });
      await page.route(
        "**/api/v1/field",
        async (route) => {
          const response = await route.fetch();
          fetched();
          await waiting;
          try {
            await route.fulfill({ response });
          } finally {
            done();
          }
        },
        { times: 1 },
      );
      await show.click();
      await received;
      await button("Cancel field loading").click();
      release();
      await delivered;
      assert.ok(await show.isEnabled());
      assert.equal(await button("Clear solver field").count(), 0);
      await page.route("**/api/v1/field", async (route) => {
        const response = await route.fetch();
        const other = await response.json();
        await route.fulfill({ response, json: { ...other, hash: "0".repeat(64) } });
      });
      await show.click();
      await panel
        .getByRole("alert")
        .filter({ hasText: /does not match/ })
        .waitFor();
      assert.ok(await show.isEnabled());
      assert.equal(await button("Clear solver field").count(), 0);
      assert.deepEqual(errors, []);
      assert.deepEqual(external, []);
    },
  );
}
