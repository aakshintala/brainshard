// Throwaway: the live core in a web page or in Node. Plain JavaScript, no packages.
// One Core is one conversation, in a WebAssembly instance of its own: a trap ends the whole
// instance, so conversations that share one would end together.

export const In = { Open: 0, Saved: 1, SaveFailed: 2, Connected: 3, Dropped: 4, Message: 5, Played: 6, SoundStopped: 7, Result: 8, Say: 9, StopNow: 10, Close: 11, State: 12 };
export const Mode = { OpenAI: 0, Gemini: 1, GameFlow: 2, GameCalls: 3 };
const WHY = { "-1": "not a live handle", "-2": "in use by another call", "-3": "not an input", "-4": "the last answer was not taken" };
const enc = new TextEncoder(), dec = new TextDecoder();

export class CoreError extends Error { constructor(code, text) { super(text); this.code = code; } }
/** The core stopped on a fault of its own. Carry on from the log with a new Core. */
export class Trapped extends CoreError {}

/** Compile once. Each Core then makes its own instance from it. */
export const load = (bytes) => WebAssembly.compile(bytes);

export class Core {
  /** `log` is the saved entries, one a line. `share` is another Core whose instance to use. */
  constructor(module, mode, tools = [], log = "", share = null) {
    this.box = share ? share.box : { wasm: new WebAssembly.Instance(module, {}).exports, dead: null, text: [0, 0], out: [0, 0] };
    if (!share) this.box.wasm.__wasm_call_ctors?.();
    const t = enc.encode(JSON.stringify(tools.map(([name, safe]) => ({ name, safe })))), l = enc.encode(log);
    const all = new Uint8Array(t.length + l.length);
    all.set(t); all.set(l, t.length);
    this.handle = this.#run((w) => {
      const p = this.#put(all);
      return w.bs_create(mode, p, t.length, p + t.length, l.length);
    });
    if (!this.handle) throw new CoreError(0, "the tools or the log could not be read");
  }
  #run(f) {
    if (this.box.dead) throw new Trapped(1, `this instance has stopped: ${this.box.dead}`);
    try { return f(this.box.wasm); } catch (e) {
      if (e instanceof WebAssembly.RuntimeError) { this.box.dead = e.message; throw new Trapped(1, e.message); }
      throw e;
    }
  }
  #room(which, n) {
    const r = this.box[which], w = this.box.wasm;
    if (r[1] < n) {
      if (r[1]) w.blood_free(r[0], r[1]);
      r[1] = 0;
      r[0] = w.blood_alloc(n, 16) >>> 0;
      if (!r[0]) throw new CoreError(0, "out of memory");
      r[1] = n;
    }
    return r[0];
  }
  #put(bytes) {
    const p = this.#room("text", Math.max(bytes.length, 4096));
    new Uint8Array(this.box.wasm.memory.buffer, p, bytes.length).set(bytes);
    return p;
  }
  step(kind, a = 0, b = 0, text = "") {
    const bytes = enc.encode(text);
    const n = Number(this.#run((w) => {
      const p = this.#put(bytes), o = this.#room("out", 65536);
      let n = w.bs_step(this.handle, kind, BigInt(a), BigInt(b), p, bytes.length, o, this.box.out[1]);
      if (n > this.box.out[1]) n = w.bs_take(this.handle, this.#room("out", Number(n)), this.box.out[1]);
      return n;
    }));
    if (n <= 0) throw new CoreError(n, WHY[n] ?? "no answer");
    return JSON.parse(dec.decode(new Uint8Array(this.box.wasm.memory.buffer, this.box.out[0], n)));
  }
  free() {
    const h = this.handle;
    this.handle = 0n;
    if (h && !this.#run((w) => w.bs_free(h))) throw new CoreError(-1, "in use, or already gone");
  }
}
