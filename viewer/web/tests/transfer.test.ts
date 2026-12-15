import assert from "node:assert/strict";
import { test } from "node:test";
import { bytes, track, type Transfer } from "../src/api/transfer.ts";

test("download progress follows the bytes while preserving the original file and content type", async () => {
  const values: Transfer[] = [];
  const stream = new ReadableStream({
    start(controller) {
      controller.enqueue(new Uint8Array([0, 3]));
      controller.enqueue(new Uint8Array([255, 17, 0]));
      controller.close();
    },
  });
  const response = new Response(stream, { headers: { "content-length": "5", "content-type": "model/3mf" } });
  const file = await track(response, (p) => values.push(p)).blob();
  assert.equal(file.type, "model/3mf");
  assert.deepEqual([...new Uint8Array(await file.arrayBuffer())], [0, 3, 255, 17, 0]);
  assert.deepEqual(values[0], { received: 0, total: 5 });
  assert.deepEqual(values.at(-1), { received: 5, total: 5 });
  assert.deepEqual([bytes(63), bytes(1024), bytes(1.5 * 1024 ** 2)], ["63 B", "1 KiB", "1.5 MiB"]);
});

test("unknown, invalid and compressed lengths never invent a percentage", async () => {
  for (const headers of [
    {},
    { "content-length": "-7" },
    { "content-length": "99.5" },
    { "content-length": "1", "content-encoding": "gzip" },
  ]) {
    const values: Transfer[] = [];
    const result = await track(new Response("abc", { headers }), (p) => values.push(p)).text();
    assert.equal(result, "abc");
    assert.deepEqual(values.at(-1), { received: 3, total: undefined });
  }
});

test("truncated files fail and cancelling a tracked read cancels the source", async () => {
  const response = new Response("abc", { headers: { "content-length": "77" } });
  await assert.rejects(track(response, () => {}).arrayBuffer(), /stopped early/);
  const extra = new Response("abc", { headers: { "content-length": "1" } });
  await assert.rejects(track(extra, () => {}).blob(), /exceeded its reported size/);
  let cancelled = false;
  const stream = new ReadableStream({
    cancel: () => {
      cancelled = true;
    },
  });
  await track(new Response(stream), () => {}).body!.cancel();
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(cancelled, true);
  const direct = new Response("no monitoring");
  assert.equal(track(direct), direct);
});
