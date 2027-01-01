"""Throwaway: what goes wrong, and what it costs, in Python. measure.py LIB faults|churn|lock|game|long"""
import ctypes
import gc
import json
import os
import sys
import threading
import time

sys.path[:0] = [__file__.rsplit("/", 1)[0] + "/../embed"]
import brainshard as bs

lib = bs.load(sys.argv[1])
HUGE = json.dumps({"serverContent": {"modelTurn": {"parts": [{"inlineData": {"data": {"audio_bytes": 2**64 - 1}}}] * 2}}})


def rss():
    return int(open("/proc/self/statm").read().split()[1]) * os.sysconf("SC_PAGE_SIZE") // 1024


def connected(mode=bs.GEMINI, log=b"", lib=lib):
    c = bs.Core(lib, mode, [("weather", False)], log)
    n = log.count(b"\n")
    conn = None
    outs = c.step(bs.OPEN)
    while outs:
        saves = [o[1] for o in outs if o[0] == "save"]
        conn = next((o[1] for o in outs if o[0] == "connect"), conn)
        outs = c.step(bs.SAVED, saves[-1]) if saves else []
    c.step(bs.CONNECTED, conn)
    return c, conn


def says(f, *a):
    try:
        return f"answered {str(f(*a))[:60]!r}"
    except bs.CoreError as e:
        return f"{type(e).__name__} {e.code}: {e}"


def long_log(n):
    """A saved conversation of n replies."""
    rows = [{"Opening": {"conn": 1, "handle": ""}}, {"Opened": {"resumed": False}}]
    for i in range(n):
        t, r, text = 2 * i + 2, 2 * i + 3, "so he carried it home in the dark and lit it again before the first ship came"
        rows += [{"PersonBegan": {"turn": t}}, {"PersonSaid": {"turn": t, "text": "and then"}}, {"ReplyBegan": {"reply": r, "continues": 0}},
                 {"Used": {"reply": r, "input": 1, "output": 1, "known": True}}, {"ReplyMade": {"reply": r, "how": "completed", "ms": 7000, "text": text}},
                 {"ReplyHeard": {"reply": r, "ms": 7000, "why": "all", "exact": True, "text": text}}]
    return "".join(json.dumps(r, separators=(",", ":")) + "\n" for r in rows).encode()


def slow_step(n, lib=lib):
    """A core one step away from writing its whole history into a request."""
    c, conn = connected(bs.OPENAI, long_log(n), lib)
    return lambda: c.step(bs.MESSAGE, conn, 0, '{"type":"session.updated"}'), c


def faults():
    other, conn2 = connected()
    c, conn = connected()
    print("a message that overflows a count:", says(c.step, bs.MESSAGE, conn, 0, HUGE))
    print("  the same handle again:", says(c.step, bs.STOP_NOW))
    print("  asking the library itself:", bs._WHY[lib.bs_step(c.handle, bs.STOP_NOW, 0, 0, b"", 0, bs._buffer(), 65536)], "| free:", lib.bs_free(c.handle))
    c.free()
    print("  another conversation:", says(other.step, bs.SAY, 1, 0, "still here"))
    before = rss()
    for _ in range(1000):
        c, conn = connected()
        says(c.step, bs.MESSAGE, conn, 0, HUGE)
        says(c.free)
    print(f"  1000 more like it: memory grew {rss() - before} KB")
    dead = bs.Core(lib, 0)
    h = dead.handle
    dead.free()
    for name, handle in [("zero", 0), ("made up", 12345), ("all ones", 2**64 - 1), ("an address", ctypes.addressof(ctypes.c_int(0))), ("freed", h)]:
        dead.handle = handle
        print(f"handle {name}:", says(dead.step, bs.OPEN), "| free:", lib.bs_free(handle))
    fresh = bs.Core(lib, 0)
    dead.handle = h
    print("a freed handle after another was made:", says(dead.step, bs.OPEN), "| reused the number:", fresh.handle == h)
    print("input of no known kind:", says(fresh.step, 99), "| text that is not UTF-8:", says(fresh.step, bs.SAY, 0, 0, b"\xff\xfe"))
    print("a log that is not one:", says(bs.Core, lib, 0, (), b"{nonsense"))
    buf = bs._buffer()
    print("no text, but a length:", lib.bs_step(fresh.handle, bs.SAY, 0, 0, None, 5, buf, 65536), "trap", lib.blood_last_trap_code(), lib.blood_last_trap_msg())
    print("  then a good call:", says(fresh.step, bs.OPEN))
    n = lib.bs_step(fresh.handle, bs.SAY, 0, 0, b"x" * 500, 500, buf, 10)
    print("no room for the answer: needs", n, "| next input:", says(fresh.step, bs.OPEN), "| take:", lib.bs_take(fresh.handle, buf, 65536) == n, "| then:", says(fresh.step, bs.STOP_NOW))

    go, c = slow_step(3000)
    got = []
    t = threading.Thread(target=lambda: got.append(says(go)))
    t.start()
    time.sleep(0.005)
    a, b = says(c.step, bs.STOP_NOW), lib.bs_free(c.handle)
    busy = t.is_alive()
    t.join()
    print(f"two threads, one handle (the first {'was' if busy else 'WAS NOT'} still in its call): second", a, "| free while in use:", b, "| first", got[0][:40])
    print("  afterwards:", says(c.step, bs.STOP_NOW))
    c = bs.Core(lib, 0)
    tally = {}
    def hammer():
        for _ in range(20000):
            try:
                c.step(bs.SAY, 0, 0, "x")
                k = "answered"
            except bs.CoreError as e:
                k = str(e)
            tally[k] = tally.get(k, 0) + 1
    ts = [threading.Thread(target=hammer) for _ in range(2)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    print("two threads, 20,000 inputs each:", tally)


def churn():
    log = open(sys.argv[3], "rb").read()
    for what in ("new", "restored"):
        seen = []
        for _ in range(6):
            for _ in range(1000):
                c, conn = connected(bs.GEMINI, log if what == "restored" else b"")
                c.free()
            gc.collect()
            seen.append(rss())
        print(f"{what}: KB in use after each 1,000 made, used and freed: {seen}")


def size():
    log = open(sys.argv[3], "rb").read()
    for what, l in (("new", b""), ("restored from the whole log", log)):
        before = rss()
        keep = [connected(bs.GEMINI, l)[0] for _ in range(2000)]
        print(f"{what}: {(rss() - before) / 2000:.1f} KB each, over 2,000 held at once")
        [c.free() for c in keep]


def lock():
    go, c = slow_step(3000)
    for name, loader in [("CDLL, which lets go", ctypes.CDLL), ("PyDLL, which does not", ctypes.PyDLL)]:
        go, c = slow_step(3000, bs.load(sys.argv[1], loader))
        t = threading.Thread(target=go)
        worst = beats = 0
        at = start = time.perf_counter()
        t.start()
        while t.is_alive():
            time.sleep(0.001)
            now = time.perf_counter()
            worst, at, beats = max(worst, now - at), now, beats + 1
        print(f"{name}: a call of {(at - start) * 1e3:.0f} ms; the other thread ran {beats} times, longest wait {worst * 1e3:.1f} ms")
        c.free()


def long():
    for n in (100, 300, 1000, 3000):
        log = long_log(n)
        t = time.perf_counter()
        go, c = slow_step(n)
        a = time.perf_counter()
        go()
        print(f"a log of {n} replies ({len(log) // 1024} KB): restore {(a - t) * 1e3:.1f} ms, the step that tells a new session the history {(time.perf_counter() - a) * 1e3:.1f} ms")


def game():
    c = bs.Core(lib, bs.GAME_FLOW, [("walk", False)])
    conn = [o for o in c.step(bs.OPEN)][0]
    conn = c.step(bs.SAVED, 1)[0][1]
    c.step(bs.CONNECTED, conn)
    c.step(bs.MESSAGE, conn, 0, '{"ready":true}')
    c.step(bs.SAVED, 2)
    state = json.dumps({"units": [{"id": i, "kind": "orc", "x": i * 7 % 100, "y": i, "hp": 50} for i in range(78)]}).encode()
    took = []
    for i in range(20000):
        t = time.perf_counter_ns()
        outs = c.step(bs.STATE, 0, 0, state)
        took.append(time.perf_counter_ns() - t)
        assert outs[0][0] == "send", outs
    took.sort()
    print(f"one state of {len(state)} bytes, 20,000 times: p50 {took[10000] / 1e3:.1f} us, p99 {took[19800] / 1e3:.1f}, longest {took[-1] / 1e3:.1f}")


if sys.argv[2] != "none":
    globals()[sys.argv[2]]()
