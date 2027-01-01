"""Throwaway: many conversations in one Python process, all in one asyncio loop, at an ordinary pace.

many.py LIB SCRIPT PORT COUNT OUT [disturb|thread]: with either, a neighbour traps every second and another
makes one long call every five, in the loop or on a thread. Each log is compared with the native host's in OUT.
"""
import asyncio
import json
import os
import sys
import time

sys.argv[1:], args = [sys.argv[1], "none"], sys.argv[1:]
from measure import HUGE, bs, connected, lib, rss, says, slow_step
from host import Host
from run import Gaps, in_loop


async def trapper(said):
    while True:
        await asyncio.sleep(1)
        c, conn = connected()
        said.append(says(c.step, bs.MESSAGE, conn, 0, HUGE)[:9])
        c.free()


async def hog(said, ready, threaded):
    for go, c in ready:
        await asyncio.sleep(5)
        t = time.perf_counter()
        await asyncio.to_thread(go) if threaded else go()
        said.append(round((time.perf_counter() - t) * 1e3, 1))
        c.free()


async def main():
    _, script, port, count, out, *disturb = args
    script, count = json.load(open(script)), int(count)
    traps, long, hosts = [], [], []
    ready = [slow_step(3000) for _ in range(7)] if disturb else []
    gaps = Gaps()
    start_kb, top = rss(), 0
    beat = asyncio.create_task(gaps.run())
    others = [asyncio.create_task(trapper(traps)), asyncio.create_task(hog(long, ready, disturb == ["thread"]))] if disturb else []

    async def one(i):
        await asyncio.sleep(i * 0.04)
        h = Host(lib, i % 2, script, f"many-{i}")
        hosts.append(h)
        await in_loop(h, int(port))

    cpu, t = time.process_time(), time.perf_counter()
    all_ = asyncio.gather(*(one(i) for i in range(count)))
    while not all_.done():
        await asyncio.sleep(0.5)
        top = max(top, rss())
    await all_
    wall = time.perf_counter() - t
    for x in [beat, *others]:
        x.cancel()
    native = [open(os.path.join(out, f"native-{k}.log")).read() for k in ("openai", "gemini")]
    same = sum("".join(l + "\n" for l in h.disk) == native[h.kind] for h in hosts)
    print(json.dumps({"conversations": count, "disturbed": "".join(disturb), "same_log": same, "wrong": sum(len(h.wrong) for h in hosts), **gaps.report(),
                      "longest_call_us": max(h.longest for h in hosts) / 1e3, "behind_s": round(wall - script["end"] / 1e3 - 0.04 * (count - 1), 2),
                      "cpu_share": round((time.process_time() - cpu) / wall, 2), "grew_kb_each": round((top - start_kb) / count, 1), "peak_mb": top // 1024,
                      "traps": len(traps), "trap_said": sorted(set(traps)), "long_calls_ms": long}))


asyncio.run(main())
