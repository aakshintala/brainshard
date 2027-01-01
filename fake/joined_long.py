"""Throwaway: a long log. joined_long.py LIB LIBFAKE make FILE ENTRIES, or: joined_long.py LIB - read FILE ENTRIES WAY

`make` holds one real conversation, with clips and a second agent, until its log is that long. Any start of it is a log.
`read` is run in a program of its own for each length: it restores, tells a new session the history, and measures both."""
import gc
import json
import os
import random
import resource
import sys
import time

from joined import *


def rss():
    return int(open("/proc/self/statm").read().split()[1]) * os.sysconf("SC_PAGE_SIZE") // 1024


def make(path, entries):
    lib, fake = bs.load(sys.argv[1]), load_fake(sys.argv[2])
    s = Sim(lib, fake, "openai", 1, "kling", shop={"think_ms": 3000})
    s.begin()
    c, d, held, at = s.clock, random.Random(1), [], 0
    c.run(c.now + 800)
    i = 0
    while len(s.store.disk) < entries:
        i += 1
        asks = [("make_clip", json.dumps({"text": f"clip {i}"}))] if i % 7 == 0 else [("hand_over", json.dumps({"text": f"task {i}"}))] if i % 7 == 3 else []
        s.person(f"and then what happened, part {i}", 500, [("so he carried it home in the dark and lit it again before the first ship came", 2500)], asks)
        c.run(c.now + d.randint(1500, 6000))
        if len(s.store.disk) >= at:
            held.append((len(s.store.disk), s.host.hub.held()))
            at += entries // 6
    with open(path, "wb") as f:
        f.writelines(s.store.disk)
    print(f"made {len(s.store.disk)} entries, {os.path.getsize(path) // 1024} KB, {c.now // 60000 - 16} minutes of talk; things the core held on to as it grew:", held)


def read(path, entries, kind):
    lib = bs.load(sys.argv[1])
    index, at, short = [], 0, path + f".{entries}"
    with open(path, "rb") as f, open(short, "wb") as g:
        for i, line in zip(range(entries), f):
            index.append(at)
            at += len(line)
            g.write(line)
    index.append(at)
    cfg = config(kind, "t1", "kling")

    def pieces():
        with open(short, "rb") as f:
            while p := f.read(65536):
                yield p
    bs.Hub(lib, cfg, [b'{"n":1,"log":{"version":1,"name":"x"}}\n']).free()
    bs._buffer()
    gc.collect()
    gc.disable()
    before = rss()
    t = time.perf_counter()
    hub = bs.Hub(lib, cfg, pieces())
    n = entries
    worst, spent, sent, fetched, pages = 0, 0, 0, 0, 0
    f = open(short, "rb", buffering=0)
    more = []  # What is written now.

    def step(*a):
        nonlocal worst, spent
        t = time.perf_counter()
        outs = hub.step(2_000_000_000, *a)
        took = time.perf_counter() - t
        worst, spent = max(worst, took), spent + took
        return outs
    outs = step(bs.START, 0, 1)
    restored = time.perf_counter() - t
    # To the door of a new session.
    todo, conn, ready, told_from, first = outs, 0, False, None, worst
    worst = 0
    while todo and not ready:
        new, last = [], 0
        for o in todo:
            if o[0] == "save":
                last = o[1]
                more.append(o[2].encode() + b"\n")
            elif o[0] == "ask":
                new += step(bs.YES, 0, o[1])
            elif o[0] == "connect":
                conn = o[1]
                new += step(bs.CONNECTED, 0, conn)
                new += step(bs.MESSAGE, 0, conn, 0, '{"type":"session.updated"}' if kind == "openai" else '{"setupComplete":{}}')
                told_from, spent = time.perf_counter(), 0
            elif o[0] == "fetch":
                a, b = o[2], o[3]
                text = b"".join(more[max(0, a - 1 - n):max(0, b - n)])
                if a <= n:
                    f.seek(index[a - 1])
                    text = f.read(index[min(b, n)] - index[a - 1]) + text
                fetched += len(text)
                pages += 1
                new += step(bs.LINES, 0, o[1], a, text)
            elif o[0] == "send":
                sent += len(o[2])
            elif o[0] == "ready":
                ready = True
        if last:
            new += step(bs.SAVED, 0, last)
        todo = new
    told = time.perf_counter() - told_from
    after = rss()
    print(json.dumps({"entries": entries, "log_kb": at // 1024, "restore_ms": round(restored * 1e3, 1), "us_an_entry": round(restored * 1e6 / entries, 2), "first_step_ms": round(first * 1e3, 2),
                      "history_ms": round(told * 1e3, 1), "history_in_core_ms": round(spent * 1e3, 1), "longest_step_ms": round(worst * 1e3, 2), "pages": pages, "sent_kb": sent // 1024,
                      "rss_grew_kb": after - before, "peak_kb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss, "held": hub.held(), "ready": ready}))
    os.remove(short)


if __name__ == "__main__":
    if sys.argv[3] == "make":
        make(sys.argv[4], int(sys.argv[5]))
    else:
        read(sys.argv[4], int(sys.argv[5]), sys.argv[6])
