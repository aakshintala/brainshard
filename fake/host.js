// Throwaway: host.py again, for a page and for Node. See there.
import { Core, In } from "../embed/brainshard.js";

const TICK = 20, SAVE = 40, STOP = 20, NET = 40, WORK = 3000, CONNECT = 100;
const TOOLS = [["weather", false], ["look", true]];

export class Host {
  constructor(module, mode, script, name, tell = null) {
    Object.assign(this, { module, mode, name, tell, end: script.end, now: 0, disk: [], heard: new Map(), last: 0, wrong: [], ended: "", done: false, calls: 0, turn: 0, longest: 0, spent: 0, net: [], token: 0, linked: null });
    this.events = script.events.filter((e) => ["say", "stop", "kill", "close"].includes(e.do));
    this.core = new Core(module, mode, TOOLS);
    this.forget();
    this.feed(In.Open);
  }
  forget() {
    Object.assign(this, { saving: [], queue: [], due: [], jobs: [], unsaid: false, conn: 0 });
    this.hangUp();
  }
  hangUp() {
    if (this.linked) this.net.push(["close", this.token]);
    Object.assign(this, { linked: null, hello: true, up: false, sends: [], asked: [], replies: new Map(), part: "", dec: new TextDecoder() });
  }
  feed(kind, a = 0, b = 0, text = "") {
    const t = performance.now(), outs = this.core.step(kind, a, b, text), took = performance.now() - t;
    this.calls++; this.spent += took; this.longest = Math.max(this.longest, took);
    if (outs.length) this.tell?.(outs);
    for (const o of outs) this.act(o);
  }
  act([what, n, x]) {
    switch (what) {
      case "save":
        if (n !== this.disk.length + this.saving.length + 1) this.wrong.push(`save ${n} out of order`);
        this.saving.push([this.now + SAVE, n, x]); break;
      case "connect":
        this.conn = n; this.token++; this.linked = "dialling";
        this.net.push(["open", this.token]);
        this.due.push([this.now + CONNECT, In.Connected, n, 0]); break;
      case "hangup": if (n === this.conn) { this.conn = 0; this.hangUp(); } break;
      case "send": if (n !== this.conn) this.wrong.push("sent on a dead connection"); this.sends.push(x); break;
      case "play": this.queue.push([n, x]); break;
      case "stop_sound":
        this.queue = [];
        this.due.push([this.now + STOP, In.SoundStopped, this.last, this.heard.get(this.last) ?? 0]); break;
      case "run": this.jobs.push([this.now + WORK, n]); break;
      case "cancel_run": this.jobs = this.jobs.filter((j) => j[1] !== n); break;
      case "ended": this.ended = n; break;
      default: this.wrong.push(`unknown request ${what}`);
    }
  }
  // What the network did. `data` is text or bytes.
  opened(token) { if (token === this.token && this.linked === "dialling") this.linked = "open"; }
  received(token, data) {
    if (token !== this.token || this.linked !== "open") return;
    const lines = (this.part + (typeof data === "string" ? data : this.dec.decode(data, { stream: true }))).split("\n");
    this.part = lines.pop();
    for (const l of lines) { const m = JSON.parse(l); this.replies.set(m.t, m.msgs); }
  }
  closed(token) { if (token === this.token && this.linked) this.linked = "lost"; }
  // Time.
  ready() {
    if (this.linked === "dialling") return this.due.every((d) => d[1] !== In.Connected || d[0] > this.now + TICK);
    return this.linked !== "open" || this.asked.every((t) => this.replies.has(t) || t > this.now);
  }
  sayPlayed() { this.unsaid = false; this.feed(In.Played, this.last, this.heard.get(this.last) ?? 0); }
  play() {
    for (let left = TICK; left > 0 && this.queue.length;) {
      const [reply, has] = this.queue[0], ms = Math.min(left, has);
      if (reply !== this.last && this.unsaid) this.sayPlayed();
      this.heard.set(reply, (this.heard.get(reply) ?? 0) + ms);
      this.last = reply; this.unsaid = true; left -= ms;
      if (ms === has) this.queue.shift(); else this.queue[0][1] -= ms;
    }
    if (this.unsaid && (!this.queue.length || this.now % 200 === 0)) this.sayPlayed();
  }
  tick() {
    const now = (this.now += TICK);
    this.play();
    while (this.saving.length && this.saving[0][0] <= now) { const [, n, text] = this.saving.shift(); this.disk.push(text); this.feed(In.Saved, n); }
    const due = this.due; this.due = [];
    for (const d of due) {
      if (d[0] > now) this.due.push(d);
      else if (d[1] !== In.Connected) this.feed(d[1], d[2], d[3]);
      else if (d[2] === this.conn) { this.up = true; this.feed(d[1], d[2]); }
    }
    const jobs = this.jobs; this.jobs = [];
    for (const j of jobs) { if (j[0] > now) this.jobs.push(j); else this.feed(In.Result, j[1], 0, '{"temp_c":11}'); }
    for (const text of this.replies.get(now - NET) ?? []) this.feed(In.Message, this.conn, 0, text);
    this.replies.delete(now - NET);
    this.asked = this.asked.filter((t) => t > now - NET);
    let kill = null;
    while (this.events.length && this.events[0].at <= now) {
      const e = this.events.shift();
      if (e.do === "say") this.feed(In.Say, e.n, 0, e.text);
      else if (e.do === "stop") this.feed(In.StopNow);
      else if (e.do === "close") this.feed(In.Close);
      else kill = e.n;
    }
    if (this.up && this.linked === "open") this.sendFrame();
    else if (this.up && this.linked === "lost") { const n = this.conn; this.conn = 0; this.hangUp(); this.feed(In.Dropped, n); }
    if (kill !== null) this.restart(kill);
    if (now >= this.end) { this.done = true; this.hangUp(); this.core.free(); }
  }
  sendFrame() {
    const frame = { t: this.now, send: this.sends };
    if (this.hello) Object.assign(frame, { id: this.name, gemini: this.mode === 1 });
    this.hello = false; this.sends = [];
    this.asked.push(this.now);
    this.net.push(["write", this.token, JSON.stringify(frame) + "\n"]);
  }
  restart(landed) {
    this.disk.push(...this.saving.slice(0, landed).map((s) => s[2]));
    this.forget();
    const known = new Set(this.disk.map((l) => JSON.parse(l).ReplyBegan?.reply));
    for (const n of this.heard.keys()) if (!known.has(n)) this.heard.delete(n);
    this.last = 0; this.ended = "";
    this.core.free();
    this.core = new Core(this.module, this.mode, TOOLS, this.disk.join("\n"));
    this.feed(In.Open);
  }
  takeNet() { const n = this.net; this.net = []; return n; }
}

/** Runs a host on whatever event loop this is called in. `dial` makes a connection: see `webSocket`. */
export function run(host, dial, speed = 1) {
  return new Promise((done, fail) => {
    const links = new Map(), start = performance.now();
    let timer = 0;
    const go = () => {
      clearTimeout(timer);
      const began = performance.now();
      try {
        for (;;) {
          for (const [op, t, data] of host.takeNet()) {
            if (op === "open") links.set(t, dial({ opened: () => { host.opened(t); go(); }, received: (d) => { host.received(t, d); go(); }, closed: () => { host.closed(t); go(); } }));
            else if (op === "write") links.get(t).write(data);
            else links.get(t)?.close();
          }
          if (host.done) return done(host);
          const left = start + (host.now + TICK) / speed - performance.now();
          if (left > 0) { timer = setTimeout(go, left); return; }
          if (!host.ready()) return; // The network calls again.
          host.tick();
        }
      } catch (e) { fail(e); } finally { host.turn = Math.max(host.turn, performance.now() - began); }
    };
    go();
  });
}
export const webSocket = (url, binary = false) => (on) => {
  const w = new WebSocket(url);
  w.binaryType = "arraybuffer";
  w.onopen = on.opened; w.onmessage = (e) => on.received(typeof e.data === "string" ? e.data : new Uint8Array(e.data)); w.onclose = on.closed;
  return { write: (t) => w.send(binary ? new TextEncoder().encode(t) : t), close: () => w.close() };
};
export function gaps() {
  const all = []; let at = performance.now();
  const beat = () => { const n = performance.now(); all.push(n - at); at = n; };
  const timer = setInterval(beat, 10);
  return () => { clearInterval(timer); all.sort((a, b) => a - b); const r = (x) => Math.round(x * 100) / 100; return { gap_ms: r(all.at(-1)), gap_p50_ms: r(all[all.length >> 1]), gap_p99_ms: r(all[Math.floor(all.length * 0.99)]), beats: all.length }; };
}
export const sums = (h) => ({ world_s: h.now / 1e3, calls: h.calls, longest_call_us: Math.round(h.longest * 1e3), longest_turn_us: Math.round(h.turn * 1e3), mean_call_us: Math.round(h.spent / h.calls * 1e4) / 10, wrong: h.wrong, ended: h.ended });
