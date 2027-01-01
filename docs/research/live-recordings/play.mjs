// Plays a recording back, message by message, with its original timing.
//   node play.mjs openai-talk.jsonl [speed]      print it; speed 0 means no waiting
//   import { replay } from './play.mjs'          messages as the service sent them, with silence for sound
import fs from 'fs';
import { pathToFileURL } from 'url';
const silence = n => Buffer.alloc(n).toString('base64');
const fill = v => Array.isArray(v) ? v.map(fill)
  : v && typeof v === 'object' ? (typeof v.audio_bytes === 'number' ? silence(v.audio_bytes)
    : Object.fromEntries(Object.entries(v).map(([k, x]) => [k, fill(x)]))) : v;
export async function* replay(file, { speed = 1, sound = true } = {}) {
  const start = performance.now();
  for (const line of fs.readFileSync(file, 'utf8').trim().split('\n')) {
    const r = JSON.parse(line);
    const wait = speed ? r.t / speed - (performance.now() - start) : 0;
    if (wait > 0) await new Promise(f => setTimeout(f, wait));
    yield sound ? { ...r, msg: fill(r.msg) } : r;
  }
}
if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  for await (const r of replay(process.argv[2], { speed: Number(process.argv[3] ?? 1), sound: false })) {
    const text = JSON.stringify(r.msg);
    if (r.dir === 'out' && /audio_bytes/.test(text)) continue; // the microphone
    console.log(String(r.t).padStart(6), r.conn, r.dir.padEnd(5), text.slice(0, 200));
  }
}
