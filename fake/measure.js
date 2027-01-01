// Throwaway: what goes wrong, and what it costs, with WebAssembly. For a page and for Node.
import { Core, In, Mode } from "../embed/brainshard.js";

const huge = JSON.stringify({ serverContent: { modelTurn: { parts: [1, 2].map(() => ({ inlineData: { data: { audio_bytes: "N" } } })) } } }).replaceAll('"N"', "18446744073709551615");
const says = (f) => { try { return "answered " + JSON.stringify(f()).slice(0, 60); } catch (e) { return `${e.constructor.name} ${e.code}: ${e.message}`; } };
function connected(module, share) {
  const c = new Core(module, Mode.Gemini, [["weather", false]], "", share);
  c.step(In.Open); c.step(In.Saved, 1); c.step(In.Connected, 1);
  return c;
}
const pages = (c) => c.box.wasm.memory.buffer.byteLength / 1024;
const ps = (a) => { a.sort((x, y) => x - y); const u = (x) => Math.round(x * 1e4) / 10; return { n: a.length, p50_us: u(a[a.length >> 1]), p99_us: u(a[Math.floor(a.length * 0.99)]), longest_us: u(a.at(-1)) }; };

export async function extra(module, memory = null) {
  const r = {};
  const alone = connected(module), a = connected(module), b = connected(module, a);
  r.trap = says(() => a.step(In.Message, 1, 0, huge));
  r.same_core_after = says(() => a.step(In.StopNow));
  r.raw_call_after = (() => { try { return "answered " + a.box.wasm.bs_step(a.handle, 10, 0n, 0n, 0, 0, a.box.out[0], 65536); } catch (e) { return `${e.constructor.name}: ${e.message}`; } })();
  r.core_sharing_its_instance = says(() => b.step(In.StopNow));
  r.core_in_its_own_instance = says(() => alone.step(In.Say, 1, 0, "still here"));
  const f = new Core(module, Mode.OpenAI), h = f.handle;
  f.free();
  for (const [name, x] of [["zero", 0n], ["made_up", 12345n], ["all_ones", 2n ** 64n - 1n], ["freed", h]]) { f.handle = x; r[`handle_${name}`] = says(() => f.step(In.Open)); }
  r.freed_twice = says(() => f.free());
  r.unknown_input = says(() => alone.step(99));
  r.bad_log = says(() => new Core(module, 0, [], "{nonsense"));
  r.instance_kb = { start: new WebAssembly.Instance(module, {}).exports.memory.buffer.byteLength / 1024, connected: pages(connected(module)) };
  // 1,000 at a time, in one instance and each in its own.
  const host = new Core(module, Mode.OpenAI);
  r.churn_shared_kb = []; r.churn_own_mb = [];
  for (let i = 0; i < 6; i++) {
    for (let k = 0; k < 1000; k++) connected(module, host).free();
    r.churn_shared_kb.push(pages(host));
  }
  const first = [];
  for (let i = 0; i < 20; i++) {
    for (let k = 0; k < 1000; k++) { const t = performance.now(); const c = connected(module); first.push(performance.now() - t); c.free(); if (k % 50 === 0) await new Promise((f) => setTimeout(f)); }
    r.churn_own_mb.push(memory ? await memory() : null);
  }
  r.make_and_connect = ps(first);
  const g = new Core(module, Mode.GameFlow, [["walk", false]]);
  g.step(In.Open); g.step(In.Saved, 1); g.step(In.Connected, 1); g.step(In.Message, 1, 0, '{"ready":true}'); g.step(In.Saved, 2);
  const state = JSON.stringify({ units: Array.from({ length: 92 }, (_, i) => ({ id: i, kind: "orc", x: i * 7 % 100, y: i, hp: 50 })) });
  const took = [], kb = [pages(g)];
  for (let i = 0; i < 20000; i++) { const t = performance.now(), o = g.step(In.State, 0, 0, state); took.push(performance.now() - t); if (o[0][0] !== "send") throw new Error("no frame"); if (i === 0 || i % 5000 === 4999) kb.push(pages(g)); }
  r.game = { bytes: state.length, memory_kb: kb, first_1000: ps(took.slice(0, 1000)), all: ps(took) };
  return r;
}
if (typeof process !== "undefined" && process.argv?.[1]?.endsWith("measure.js")) {
  const { readFileSync } = await import("node:fs"), { load } = await import("../embed/brainshard.js");
  console.log(JSON.stringify(await extra(await load(readFileSync(process.argv[2])), async () => { globalThis.gc?.(); await new Promise((f) => setTimeout(f, 50)); return Math.round(process.memoryUsage().rss / 1048576); }), null, 1));
}
