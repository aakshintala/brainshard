// Throwaway: the same conversation under Node. run.js WASM SCRIPT PORT WAY KIND OUT: WAY is none, worker, loop or own.
import fs from "node:fs";
import net from "node:net";
import { Worker } from "node:worker_threads";
import { Mode, load } from "../embed/brainshard.js";
import { Host, run, webSocket, gaps, sums } from "./host.js";

const [wasm, scriptPath, port, way, kind, out] = process.argv.slice(2);
const speed = Number(process.env.SPEED ?? 1), url = `ws://127.0.0.1:${port}/ws`;
const script = JSON.parse(fs.readFileSync(scriptPath)), mode = kind === "gemini" ? Mode.Gemini : Mode.OpenAI, name = `js-${way}-${kind}-${out}`;
// The app's own network code: a plain socket, and bytes.
const tcp = (on) => {
  const s = net.connect({ port: Number(port), host: "127.0.0.1", noDelay: true });
  s.on("connect", on.opened); s.on("data", on.received); s.on("close", on.closed); s.on("error", () => {});
  return { write: (t) => s.write(t), close: () => s.end() };
};
const start = performance.now(), stop = gaps();
let log = null, r = {}, told = 0;
if (way === "none") await new Promise((f) => setTimeout(f, 15000));
else if (way === "worker") {
  const w = new Worker(new URL("./worker.js", import.meta.url));
  await new Promise((done, fail) => {
    w.on("error", fail);
    w.on("message", (m) => {
      if (m.up) w.postMessage({ bytes: fs.readFileSync(wasm), mode, script, name, url, speed });
      else if (m.outs) told += m.outs.length;
      else if (m.error) fail(new Error(m.error));
      else { log = m.log; r = m.sums; done(); }
    });
  });
  w.terminate();
} else {
  const h = new Host(await load(fs.readFileSync(wasm)), mode, script, name, (o) => { told += o.length; });
  await run(h, way === "own" ? tcp : webSocket(url), speed);
  log = h.disk; r = sums(h);
}
console.log(JSON.stringify({ way: `node ${way}`, kind, ...stop(), wall_s: Math.round(performance.now() - start) / 1e3, ...r, told }));
if (log) fs.writeFileSync(out, log.map((l) => l + "\n").join(""));
