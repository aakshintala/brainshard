"""Throwaway: the assistant as a real program: asyncio, loopback sockets, a log file and fsync.
assistant.py LIB PORT FOLDER openai|gemini SERVICE talk SECONDS SEED: a scripted person talks for so long, then it finishes what is under way, closes and prints measurements.
assistant.py ... task: no conversation to speak of, only one long task, to measure what saving costs.
It can be killed at any moment and started again on the same folder."""
import array
import asyncio
import json
import os
import queue
import random
import sys
import threading
import time

from joined import *

from joined import bs


class RealClock:
    def __init__(self, loop):
        self.loop = loop

    @property
    def now(self):
        return int(time.time() * 1000)

    def after(self, ms, f, *a):
        self.loop.call_later(max(0, ms) / 1000, f, *a)


class FileStore:
    """Lines in a file. A thread writes what has come together since the last time, makes it safe, and says so."""
    EVERY = 64

    def __init__(self, path, loop):
        self.path, self.loop, self.host, self.wait = path, loop, None, queue.SimpleQueue()
        new = not os.path.exists(path)
        self.fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_APPEND, 0o600)
        if new:
            d = os.open(os.path.dirname(path), os.O_RDONLY)
            os.fsync(d)
            os.close(d)
        # Where every 64th line starts, so finding one reads at most 63 others.
        self.index, self.lines, self.size = array.array("Q"), 0, 0
        self.asked, self.took, self.cut = {}, [], 0
        threading.Thread(target=self.work, daemon=True).start()

    def count(self, data):
        at = 0
        while (end := data.find(b"\n", at)) >= 0:
            if self.lines % self.EVERY == 0:
                self.index.append(self.size + at)
            self.lines += 1
            at = end + 1
        return at

    def pieces(self):
        at, rest = 0, b""
        while p := os.pread(self.fd, 65536, at):
            at += len(p)
            data = rest + p
            n = self.count(data)
            self.size += n
            rest = data[n:]
            yield p

    def keep(self, good):
        end = os.fstat(self.fd).st_size
        self.cut = end - good
        if end != good:
            os.ftruncate(self.fd, good)
            os.fsync(self.fd)
        assert self.size == good

    def save(self, n, line):
        if '"turns":{"Asking"' in line:
            self.asked[n] = time.perf_counter()
        self.wait.put((n, line.encode() + b"\n"))

    def work(self):
        while True:
            batch = [self.wait.get()]
            while not self.wait.empty():
                batch.append(self.wait.get())
            data = b"".join(b for _, b in batch)
            view = memoryview(data)
            while view:
                view = view[os.write(self.fd, view):]
            os.fsync(self.fd)
            self.loop.call_soon_threadsafe(self.safe, batch[-1][0], data)

    def safe(self, n, data):
        self.count(data)
        self.size += len(data)
        for k in [k for k in self.asked if k <= n]:
            self.took.append(time.perf_counter() - self.asked.pop(k))
        self.host.feed(bs.SAVED, 0, n)

    def read(self, entries):
        out, runs = [], []
        for n in entries:
            if runs and runs[-1][1] == n - 1:
                runs[-1][1] = n
            else:
                runs.append([n, n])
        for a, b in runs:
            i = (a - 1) // self.EVERY
            skip, need, at, data = (a - 1) % self.EVERY, b - a + 1, self.index[i], b""
            while data.count(b"\n") < skip + need:
                data += os.pread(self.fd, 8192, at + len(data))
            out += data.split(b"\n")[skip:skip + need]
        return b"\n".join(out) + b"\n"


class FileBlobs:
    def __init__(self, folder):
        self.folder = os.path.join(folder, "blobs")
        os.makedirs(self.folder, exist_ok=True)

    def keep(self, raw):
        n = len(os.listdir(self.folder)) + 1
        with open(os.path.join(self.folder, str(n)), "x") as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        return n


class TcpNet:
    def __init__(self, port):
        self.port, self.host, self.conn, self.writer, self.gone, self.tasks = port, None, 0, None, set(), set()

    def go(self, work):
        t = asyncio.create_task(work)
        self.tasks.add(t)
        t.add_done_callback(self.tasks.discard)

    def connect(self, conn):
        self.conn = conn
        self.go(self.link(conn))

    async def link(self, conn):
        try:
            reader, writer = await asyncio.open_connection("127.0.0.1", self.port, limit=1 << 24)
            if conn != self.conn:
                return writer.close()
            self.writer = writer
            writer.write(b'"live"\n')
            self.host.connected(conn)
            while line := await reader.readline():
                if conn != self.conn:
                    return
                self.host.message(conn, line.decode().rstrip("\n"))
        except ConnectionError:
            pass
        if conn == self.conn:
            self.lose()

    def lose(self):
        conn, self.conn = self.conn, 0
        if self.writer:
            self.writer.close()
            self.writer = None
        if conn:
            self.host.dropped(conn)

    def hangup(self, conn):
        if conn == self.conn:
            self.conn = 0
            if self.writer:
                self.writer.close()
                self.writer = None

    def send(self, conn, text):
        if conn == self.conn and self.writer:
            self.writer.write(text.encode() + b"\n")

    async def ask(self, *a):
        reader, writer = await asyncio.open_connection("127.0.0.1", self.port, limit=1 << 24)
        writer.write(json.dumps(a).encode() + b"\n")
        line = await reader.readline()
        writer.close()
        return json.loads(line)

    def abort(self, of, req):
        self.gone.add((of, req))

    def http(self, of, req, verb, url, body, done):
        async def work():
            b = await self.ask("http", of, verb, url, body)
            if (of, req) not in self.gone:
                done(b)
        self.go(work())

    def model(self, of, ask, body, done):
        async def work():
            b = await self.ask("model", of, body)
            if (of, ask) not in self.gone:
                done(*b)
        self.go(work())

    def function(self, of, call, name, args, done):
        async def work():
            done(await self.ask("function", f"{of}/{call}", name, args))
        self.go(work())


class Heard(dict):
    """What was played, written down at once. Not made safe: it has to outlive the program, not the machine."""

    def __init__(self, path):
        super().__init__()
        if os.path.exists(path):
            for line in open(path):
                if line.endswith("\n"):
                    n, ms = line.split()
                    super().__setitem__(int(n), int(ms))
        self.fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)

    def __setitem__(self, n, ms):
        super().__setitem__(n, ms)
        os.write(self.fd, b"%d %d\n" % (n, ms))


def spread(all_, k=1e3):
    a = sorted(all_)
    return {"n": len(a), "p50": round(a[len(a) // 2] * k, 3), "p99": round(a[len(a) * 99 // 100] * k, 3), "max": round(a[-1] * k, 3)} if a else {}


async def main():
    path, port, folder, kind, service, way, seconds, seed = (sys.argv[1:] + ["0", "0"])[:8]
    loop, d = asyncio.get_running_loop(), random.Random(f"{seed}/{os.getpid()}")
    # Gaps in a tick of the app's own.
    gaps = []

    async def beat():
        at = time.perf_counter()
        while True:
            await asyncio.sleep(0.01)
            now = time.perf_counter()
            gaps.append(now - at - 0.01)
            at = now
    ticking = asyncio.create_task(beat())
    store, net = FileStore(os.path.join(folder, "log.jsonl"), loop), TcpNet(int(port))
    t = time.perf_counter()
    host = Host(bs.load(path), config(kind, "real", service), RealClock(loop), store, net, FileBlobs(folder), Heard(os.path.join(folder, "heard")))
    opened = time.perf_counter() - t
    net.host = host
    took, by = [], {}
    step = host.step

    def timed(k, *a):
        t = time.perf_counter()
        outs = step(k, *a)
        e = time.perf_counter() - t
        took.append(e)
        by[k] = max(by.get(k, 0), e)
        return outs
    host.step = timed
    host.start()
    gaps.clear()
    count = 0

    def person(text, ms, talks, asks):
        if host.ready and net.writer:
            net.writer.write(json.dumps({"person": text, "ms": ms, "plan": {"talks": [{"text": x, "ms": n} for x, n in talks], "asks": [{"name": n, "args": a} for n, a in asks]}}).encode() + b"\n")
            return True
        return False
    if way == "task":
        while not person("write it all up", 100, [], [("hand_over", '{"text":"the long task"}')]):
            await asyncio.sleep(0.05)
        while not records(open(store.path, "rb"), "turns", "Ended"):
            await asyncio.sleep(0.5)
        host.feed(bs.CLOSE)
    else:
        end = time.perf_counter() + float(seconds)
        while time.perf_counter() < end:
            # In short lives there is no time for long talk.
            short = float(seconds) > 900
            await asyncio.sleep(d.uniform(0.3, 0.9) if short else d.uniform(0.05, 1.2))
            count += 1
            tool = d.choice(("weather", "look", "make_clip", "make_clip", "make_picture", "hand_over", "hand_over", "stop_work" if d.randrange(4) == 0 else "look"))
            args = {} if tool == "stop_work" else {"text": f"{os.getpid()}-{count}", "n": f"{os.getpid()}-{count}"}
            person("go on then", d.randint(100, 200) if short else d.randint(100, 500), [] if short and d.randrange(3) else [("once there was a lamp that nobody lit and so", d.randint(300, 2500))] * d.randrange(3), [(tool, json.dumps(args))] * (d.randrange(3) > 0))
            if d.randrange(12) == 0:
                net.lose()
            if d.randrange(15) == 0:
                host.feed(bs.STOP_NOW)
        # Until nothing has been written for a while, and nothing is owed.
        size, quiet = 0, 0
        while quiet < 6:
            await asyncio.sleep(0.5)
            quiet = quiet + 1 if store.size == size and host.ready and not host.queue and host.hub.held() == 0 else 0
            size = store.size
        host.feed(bs.CLOSE)
    while not host.over:
        await asyncio.sleep(0.05)
    ticking.cancel()
    late = sum(g > 0.005 for g in gaps)
    print(json.dumps({"entries": store.lines, "cut_bytes": store.cut, "open_ms": round(opened * 1e3, 1), "steps": spread(took), "longest_by_kind_ms": {k: round(v * 1e3, 3) for k, v in sorted(by.items(), key=lambda x: -x[1])[:5]},
                      "late_ticks_ms": spread(gaps), "ticks_over_5_ms_late": late, "asking_to_safe_ms": spread(store.took), "wrong": host.wrong}))


if __name__ == "__main__":
    asyncio.run(main())
