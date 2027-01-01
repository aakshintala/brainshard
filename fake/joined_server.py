"""Throwaway: the services of `joined.Outside` on loopback, in real time. joined_server.py LIBFAKE openai|gemini CONFIG
Prints its port. A JSON text on each line. The first line of a connection says what it is:
"live" stays open both ways; a request gets one line back. Its records outlive every program that talks to it."""
import asyncio
import json
import sys

from joined import *


class RealClock:
    def __init__(self, loop):
        import time
        self.loop, self.time = loop, time.time

    @property
    def now(self):
        return int(self.time() * 1000)

    def after(self, ms, f, *a):
        self.loop.call_later(max(0, ms) / 1000, f, *a)


async def main():
    c = json.loads(sys.argv[3])
    clock = RealClock(asyncio.get_running_loop())
    out = Outside(load_fake(sys.argv[1]), clock, sys.argv[2], c["shop"], **c.get("model", {}))
    out.live.sent = 0

    async def serve(reader, writer):
        try:
            first = json.loads(await reader.readline())
            if first == "live":
                def link(m):
                    if not writer.is_closing():
                        writer.write(m.encode() + b"\n")
                out.live.open(link)
                while line := await reader.readline():
                    if not line.endswith(b"\n") or out.live.link is not link:
                        break
                    if line.startswith(b'{"person"'):
                        v = json.loads(line)
                        out.live.person(v["person"], v["ms"], v["plan"])
                    else:
                        out.live.receive(line.decode().rstrip("\n"))
                if out.live.link is link:
                    out.live.close()
                return
            what, *a = first
            if what == "http":
                b = out.http(*a)
                await asyncio.sleep(b["after"] / 1000)
                r = b
            elif what == "model":
                status, text, took = out.model.receive(*a)
                if took:
                    await asyncio.sleep(took / 1000)
                r = [status, text]
            elif what == "function":
                r = out.function(*a)
                if c.get("fn_ms", 200):
                    await asyncio.sleep(c.get("fn_ms", 200) / 1000)
            elif what == "records":
                r = {"starts": out.starts, "ran": out.ran, "paid": [{k: v for k, v in p.items() if k != "body"} for p in out.model.paid], "got": out.live.got, "errors": out.live.errors, "sold": out.sold()}
            writer.write(json.dumps(r).encode() + b"\n")
            await writer.drain()
        except (ConnectionError, asyncio.IncompleteReadError, ValueError):
            pass
        finally:
            writer.close()

    s = await asyncio.start_server(serve, "127.0.0.1", 0, limit=1 << 24)
    print(s.sockets[0].getsockname()[1], flush=True)
    await s.serve_forever()


asyncio.run(main())
