// A conversation on a thread of its own: a Worker in a page, a worker_threads one in Node.
import { load } from "../embed/brainshard.js";
import { Host, run, webSocket, sums } from "./host.js";

const node = typeof self === "undefined" || typeof self.postMessage !== "function" ? (await import("node:worker_threads")).parentPort : null;
const post = (m) => (node ?? self).postMessage(m);
const start = async ({ bytes, mode, script, name, url, speed }) => {
  try {
    const h = await run(new Host(await load(bytes), mode, script, name, (outs) => post({ outs })), webSocket(url), speed);
    post({ log: h.disk, sums: sums(h) });
  } catch (e) { post({ error: String(e.stack ?? e) }); }
};
if (node) node.on("message", start); else self.onmessage = (e) => start(e.data);
post({ up: true });
