"""Throwaway: the same conversation in Python, waiting in three ways.

run.py LIB SCRIPT PORT WAY KIND OUT: WAY is none, thread, loop or own. The log goes to OUT. Prints one line of JSON.
In each the app has a loop of its own with a tick every 10 ms, and the longest time between two is measured.
"""
import asyncio
import json
import os
import queue
import select
import socket
import sys
import threading
import time

sys.path[:0] = [__file__.rsplit("/", 1)[0] + "/../embed"]
import brainshard as bs
from host import TICK, Host


# 1 is an ordinary pace. Faster is for checking logs only, never for measuring.
SPEED = float(os.environ.get("SPEED", 1))


class Gaps:
    """A steady tick in the app's loop."""

    def __init__(self):
        self.at, self.all = time.perf_counter(), []

    def beat(self):
        now = time.perf_counter()
        self.all.append(now - self.at)
        self.at = now

    async def run(self):
        while True:
            await asyncio.sleep(0.01)
            self.beat()

    def report(self):
        a = sorted(self.all)
        return {"gap_ms": round(a[-1] * 1e3, 2), "gap_p99_ms": round(a[len(a) * 99 // 100] * 1e3, 2), "beats": len(a)}


# 1. A thread of its own, which may block. The app's loop is only told what happened.
def own_thread(host, port):
    socks, token = None, 0
    start = time.perf_counter()
    while not host.done:
        for op, t, *data in host.take_net():
            if op == "open":
                socks, token = socket.create_connection(("127.0.0.1", port)), t
                socks.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                host.opened(t)
            elif op == "write":
                socks.sendall(data[0])
            elif socks:
                socks.close()
                socks = None
        left = start + (host.now + TICK) / 1e3 / SPEED - time.perf_counter()
        if left <= 0 and host.ready():
            host.tick()
        elif socks:
            if select.select([socks], [], [], max(left, 0) if host.ready() else None)[0]:
                try:
                    data = socks.recv(65536)
                except ConnectionError:
                    data = b""
                if data:
                    host.received(token, data)
                else:
                    host.closed(token)
                    socks.close()
                    socks = None
        else:
            time.sleep(max(left, 0))


# 2. The app's event loop.
async def in_loop(host, port):
    changed = asyncio.Event()
    writers, tasks = {}, []

    async def link(t):
        reader, writers[t] = await asyncio.open_connection("127.0.0.1", port)
        host.opened(t)
        changed.set()
        try:
            while data := await reader.read(65536):
                host.received(t, data)
                changed.set()
        except ConnectionError:
            pass
        host.closed(t)
        changed.set()

    start = time.perf_counter()
    while not host.done:
        for op, t, *data in host.take_net():
            if op == "open":
                tasks.append(asyncio.create_task(link(t)))
            elif op == "write":
                writers[t].write(data[0])
            elif t in writers:
                writers[t].close()
        left = start + (host.now + TICK) / 1e3 / SPEED - time.perf_counter()
        if left > 0:
            await asyncio.sleep(left)
        elif host.ready():
            host.tick()
        else:
            changed.clear()
            await changed.wait()
    for w in writers.values():
        w.close()
    await asyncio.gather(*tasks)


# 3. The app's own loop and sockets. It owns every byte and every wait, and only hands them over.
def own_network(host, port, gaps, seconds):
    poll = select.poll()
    sock, token, start = None, 0, time.perf_counter()
    beat = start + 0.01
    unsent = b""
    while not host.done if host else time.perf_counter() < start + seconds:
        wait = beat - time.perf_counter()
        if host:
            for op, t, *data in host.take_net():
                if op == "open":
                    sock, token, unsent = socket.socket(), t, b""
                    sock.setblocking(False)
                    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    sock.connect_ex(("127.0.0.1", port))
                    poll.register(sock, select.POLLOUT)
                elif op == "write":
                    # At once if it can be: a close may be next.
                    unsent += data[0]
                    unsent = unsent[sock.send(unsent):]
                elif sock:
                    poll.unregister(sock)
                    sock.close()
                    sock = None
            if sock and unsent:
                unsent = unsent[sock.send(unsent):]
            left = start + (host.now + TICK) / 1e3 / SPEED - time.perf_counter()
            if left <= 0 and host.ready():
                host.tick()
                wait = 0
            elif left > 0:
                wait = min(wait, left)
        for _, flags in poll.poll(max(wait, 0) * 1e3):
            if flags & select.POLLOUT:
                poll.modify(sock, select.POLLIN)
                host.opened(token)
                continue
            try:
                data = sock.recv(65536)
            except ConnectionError:
                data = b""
            if data:
                host.received(token, data)
            else:
                host.closed(token)
                poll.unregister(sock)
                sock.close()
                sock = None
        if time.perf_counter() >= beat:
            gaps.beat()
            beat = max(beat + 0.01, time.perf_counter())


async def with_gaps(gaps, work):
    t = asyncio.create_task(gaps.run())
    await work
    t.cancel()


def main():
    path, script, port, way, kind, out = sys.argv[1:7]
    port, script = int(port), json.load(open(script))
    gaps, told = Gaps(), queue.SimpleQueue()
    host = None
    start = time.perf_counter()
    if way.startswith("none"):
        if way == "none-own":
            own_network(None, port, gaps, 15)
        else:
            asyncio.run(with_gaps(gaps, asyncio.sleep(15)))
    else:
        host = Host(bs.load(path), bs.GEMINI if kind == "gemini" else bs.OPENAI, script, f"py-{way}-{kind}-{out}", told.put)
        if way == "thread":
            async def go():
                t = threading.Thread(target=own_thread, args=(host, port))
                t.start()
                while t.is_alive():
                    await asyncio.sleep(0.05)
            asyncio.run(with_gaps(gaps, go()))
        elif way == "loop":
            asyncio.run(with_gaps(gaps, in_loop(host, port)))
        else:
            own_network(host, port, gaps, 0)
        with open(out, "w") as f:
            f.writelines(line + "\n" for line in host.disk)
    r = {"way": way, "kind": kind, **gaps.report(), "wall_s": round(time.perf_counter() - start, 2)}
    if host:
        r |= {"world_s": host.now / 1e3, "calls": host.calls, "longest_call_us": host.longest / 1e3,
              "mean_call_us": round(host.spent / host.calls / 1e3, 1), "told": told.qsize(), "wrong": host.wrong, "ended": host.ended}
    print(json.dumps(r))


if __name__ == "__main__":
    main()
