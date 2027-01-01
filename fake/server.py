"""Throwaway: the fake service of `sim` on loopback, for a page (WebSocket) and for Python (a JSON text on each line).

server.py LIBFAKE SCRIPT ROOT OUT: prints its port. It also serves the files in ROOT and OUT to a page,
and keeps what a page posts to /result in OUT.
The caller's frames carry the time. The answer to the frame for time t is what the service sent at t.
"""
import asyncio
import base64
import ctypes
import hashlib
import json
import os
import sys

TICK, NET = 20, 40
libfake, script_path, root, out = sys.argv[1:5]
script = open(script_path, "rb").read()
events = json.loads(script)["events"]
DROPS = {e["at"] for e in events if e["do"] == "drop"}
PEOPLE = {e["at"]: e for e in events if e["do"] == "person"}
TYPES = {".html": "text/html", ".js": "text/javascript", ".wasm": "application/wasm", ".json": "application/json"}

lib = ctypes.CDLL(libfake)
u64, text, size = ctypes.c_uint64, ctypes.c_char_p, ctypes.c_size_t
for name, args, res in [("create", [ctypes.c_uint32, text, size], u64), ("open", [u64], None), ("close", [u64], None),
                        ("receive", [u64, text, size], None), ("person", [u64, u64, text, size, u64], None),
                        ("tick", [u64, u64, text, size], u64), ("errors", [u64], u64), ("free", [u64], None)]:
    f = getattr(lib, "fk_" + name)
    f.argtypes, f.restype = args, res
room = ctypes.create_string_buffer(1 << 20)


class Session:
    def __init__(self, gemini):
        self.h = lib.fk_create(gemini, script, len(script))
        self.now, self.ups, self.owner = 0, [], None

    def step(self):
        self.now += TICK
        later = []
        for at, t in self.ups:
            if at <= self.now:
                lib.fk_receive(self.h, t, len(t))
            else:
                later.append((at, t))
        self.ups = later
        msgs = json.loads(ctypes.string_at(room, lib.fk_tick(self.h, self.now, room, len(room))))
        if self.now in PEOPLE:
            e = PEOPLE[self.now]
            t = e["text"].encode()
            lib.fk_person(self.h, self.now, t, len(t), e["n"])
        return msgs

    def close(self):
        if self.owner:
            self.owner, self.ups = None, []
            lib.fk_close(self.h)


sessions = {}


def frame(link, line):
    """One frame from a host. The answer, or None to cut the connection."""
    m = json.loads(line)
    if "id" in m:
        if m["id"] not in sessions:
            sessions[m["id"]] = Session(m["gemini"])
        s = link["s"] = sessions[m["id"]]
        s.close()
        while s.now < m["t"] - TICK:
            s.step()
        s.owner = link
        lib.fk_open(s.h)
    s = link["s"]
    if s.owner is not link:
        return None
    msgs = s.step()
    s.ups += [(m["t"] + NET, t.encode()) for t in m["send"]]
    if s.now != m["t"]:
        raise ValueError(f"frame for {m['t']} at {s.now}")
    if s.now + TICK in DROPS:
        s.step()
        s.close()
        return None
    return json.dumps({"t": m["t"], "msgs": msgs}).encode() + b"\n"


def gone(link):
    s = link.get("s")
    if s and s.owner is link:
        s.close()


async def lines(first, reader, writer):
    link, line = {}, first
    try:
        while line:
            a = frame(link, line)
            if a is None:
                break
            writer.write(a)
            line = await reader.readline()
    finally:
        gone(link)


async def websocket(key, reader, writer):
    ok = base64.b64encode(hashlib.sha1(key.encode() + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest()).decode()
    writer.write(f"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: {ok}\r\n\r\n".encode())
    link = {}
    try:
        while True:
            op, n = await reader.readexactly(2)
            n &= 127
            if n > 125:
                n = int.from_bytes(await reader.readexactly(2 if n == 126 else 8))
            mask = await reader.readexactly(4)
            body = await reader.readexactly(n)
            body = (int.from_bytes(body) ^ int.from_bytes((mask * (n // 4 + 1))[:n])).to_bytes(n)
            if op & 15 == 8:
                return
            a = frame(link, body)
            if a is None:
                return
            n = len(a)
            head = bytes([op]) + (bytes([n]) if n < 126 else b"\x7e" + n.to_bytes(2) if n < 65536 else b"\x7f" + n.to_bytes(8))
            writer.write(head + a)
    finally:
        gone(link)


async def http(first, reader, writer):
    method, path, _ = first.decode().split()
    head = {}
    while (line := (await reader.readline()).strip()):
        k, v = line.decode().split(":", 1)
        head[k.lower()] = v.strip()
    if "sec-websocket-key" in head:
        return await websocket(head["sec-websocket-key"], reader, writer)
    path, _, query = path.partition("?")
    status, kind, body = "404 Not Found", "text/plain", b""
    if method == "POST":
        data = await reader.readexactly(int(head["content-length"]))
        with open(os.path.join(out, f"page-{os.path.basename(query)}.json"), "wb") as f:
            f.write(data)
        status = "204 No Content"
    folder, name = os.path.split(path)
    p = os.path.join({"/fake": os.path.join(root, "fake"), "/embed": os.path.join(root, "embed"), "/out": out}.get(folder, ""), name)
    ext = os.path.splitext(name)[1]
    if method == "GET" and folder in ("/fake", "/embed", "/out") and ext in TYPES and os.path.isfile(p):
        status, kind, body = "200 OK", TYPES[ext], open(p, "rb").read()
    # The two Cross-Origin headers give the page a finer clock.
    writer.write(f"HTTP/1.1 {status}\r\nContent-Type: {kind}\r\nContent-Length: {len(body)}\r\nConnection: close\r\n"
                 "Cross-Origin-Opener-Policy: same-origin\r\nCross-Origin-Embedder-Policy: require-corp\r\n\r\n".encode() + body)


async def serve(reader, writer):
    try:
        first = await reader.readline()
        await (lines if first.startswith(b"{") else http)(first, reader, writer)
        await writer.drain()
    except (asyncio.IncompleteReadError, ConnectionError):
        pass
    finally:
        writer.close()


async def main():
    s = await asyncio.start_server(serve, "127.0.0.1", 0, limit=1 << 22)
    print(s.sockets[0].getsockname()[1], flush=True)
    await s.serve_forever()


asyncio.run(main())
