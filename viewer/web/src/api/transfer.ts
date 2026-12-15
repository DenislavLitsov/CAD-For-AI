/** The engine runs locally. Only report byte counts that actually crossed the response stream. */
export type Transfer = { received: number; total?: number };
export type OnTransfer = (progress: Transfer) => void;

export function track(response: Response, notify?: OnTransfer): Response {
  if (!notify || !response.body) return response;
  const length = response.headers.get("content-length");
  // Content-Length is the wire size. Fetch exposes decoded bytes for compressed responses.
  const n = !response.headers.get("content-encoding") && length && /^\d+$/.test(length) ? Number(length) : 0;
  const total = Number.isSafeInteger(n) && n > 0 ? n : undefined;
  let received = 0;
  let last = 0;
  const send = () => notify({ received, total });
  send();
  const stream = response.body.pipeThrough(
    new TransformStream<Uint8Array, Uint8Array>({
      transform(chunk, controller) {
        received += chunk.byteLength;
        if (total && received > total) throw Error("The file exceeded its reported size. Retry the request.");
        const now = performance.now();
        if (now - last >= 100) {
          last = now;
          send();
        }
        controller.enqueue(chunk);
      },
      flush() {
        if (total && received !== total) throw Error("The file transfer stopped early. Retry the request.");
        send();
      },
    }),
  );
  return new Response(stream, { headers: response.headers });
}

export function bytes(n: number) {
  if (n < 1024) return n + " B";
  if (n < 1024 ** 2) return Math.round(n / 1024) + " KiB";
  return (n / 1024 ** 2).toFixed(1) + " MiB";
}
