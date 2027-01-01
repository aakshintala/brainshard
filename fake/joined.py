"""Throwaway: a voice assistant that talks, makes clips and hands work to a second agent, with one log.

Host is the program around the core. It reads no clock and opens no socket itself: a clock, a store and a network
are given to it, so the same code runs in made-up time (`Sim`) and for real (`assistant.py`).
Outside is everything the program does not own, and keeps its own records: the services, and what functions did.
"""
import ctypes
import heapq
import json
import os
import random
import sys

sys.path[:0] = [__file__.rsplit("/", 1)[0] + "/../embed"]
import brainshard as bs

TOOLS = [
    {"name": "weather"}, {"name": "look", "safe": True},
    {"name": "make_clip", "does": "job"},
    {"name": "make_picture", "does": "job", "want": "picture", "news": True},
    {"name": "hand_over", "does": "agent", "news": True},
    {"name": "stop_work", "does": "stop"},
]
AGENT_TOOLS = [{"name": "find", "safe": True, "needs": ["n"]}, {"name": "post_letter", "needs": ["n"]}]
UNSAFE = ("weather", "post_letter")
SERVICES = ("kling", "bedrock", "transcribe", "runway")


def config(kind, name, service="runway"):
    want = "words" if service == "transcribe" else None
    tools = [dict(t, service=service, want=want or t.get("want", "clip")) if t.get("does") == "job" else t for t in TOOLS]
    return {"kind": kind, "name": name, "tools": tools, "agent_tools": AGENT_TOOLS}


class Killed(BaseException):
    pass


# Made-up time.
class Clock:
    def __init__(self):
        self.now, self.heap, self.n = 1_000_000, [], 0

    def after(self, ms, f, *a):
        self.n += 1
        heapq.heappush(self.heap, (self.now + max(0, int(ms)), self.n, f, a))

    def run(self, until=None):
        """To this time, or until nothing is left to happen."""
        while self.heap and (until is None or self.heap[0][0] <= until):
            self.now, _, f, a = heapq.heappop(self.heap)
            f(*a)
        if until is not None:
            self.now = max(self.now, until)


# The outside.
def load_fake(path):
    lib = ctypes.CDLL(path)
    u32, u64, text, size = ctypes.c_uint32, ctypes.c_uint64, ctypes.c_char_p, ctypes.c_size_t
    for name, args, res in [
        ("fk_create", [u32, text, size], u64), ("fk_open", [u64], None), ("fk_close", [u64], None), ("fk_free", [u64], None),
        ("fk_receive", [u64, text, size], None), ("fk_person", [u64, u64, text, size, u64], None), ("fk_busy", [u64], u32),
        ("fk_plan", [u64, text, size], None), ("fk_tick", [u64, u64, text, size], u64), ("fk_got", [u64, text, size], u64),
        ("sh_create", [text, size], u64), ("sh_receive", [u64, u64] + [text, size] * 4, u64), ("sh_sold", [u64, text, size], u64), ("sh_free", [u64], None),
    ]:
        f = getattr(lib, name)
        f.argtypes, f.restype = args, res
    return lib


_out = ctypes.create_string_buffer(1 << 22)


def _said(n):
    if n == 0:
        raise AssertionError("the fake stopped on a fault of its own")
    return json.loads(ctypes.string_at(_out, n))


class LiveFake:
    """`sim.Service`, asked every 20 ms for as long as it has something to say."""

    def __init__(self, lib, clock, gemini):
        script = b'{"plans":[],"events":[],"end":0}'
        self.lib, self.clock, self.h = lib, clock, lib.fk_create(gemini, script, len(script))
        self.link, self.ticking, self.got, self.errors, self.sent = None, False, [], [], 0

    def open(self, link):
        self.close()
        self.link = link
        self.lib.fk_open(self.h)
        self.kick()

    def close(self):
        if self.link:
            self.link = None
            self.lib.fk_close(self.h)

    def receive(self, text):
        b = text.encode()
        self.lib.fk_receive(self.h, b, len(b))
        self.note()
        self.kick()

    def note(self):
        got, errors = _said(self.lib.fk_got(self.h, _out, len(_out)))
        self.got += [(self.clock.now, t) for t in got]
        self.errors += errors

    def person(self, text, ms, plan):
        p = json.dumps(plan).encode()
        self.lib.fk_plan(self.h, p, len(p))
        t = text.encode()
        self.lib.fk_person(self.h, self.clock.now, t, len(t), ms)
        self.kick()

    def kick(self):
        if not self.ticking:
            self.ticking = True
            self.clock.after(20, self.tick)

    def tick(self):
        self.ticking = False
        for m in _said(self.lib.fk_tick(self.h, self.clock.now, _out, len(_out))):
            self.sent += 1
            if self.link:
                self.link(m)
        if self.link and self.lib.fk_busy(self.h):
            self.kick()


class ModelFake:
    """An ordinary text model with one reply for each request. What it says follows from the task and the round alone."""

    def __init__(self, clock, rounds=None, ms=(100, 900)):
        self.clock, self.rounds, self.ms, self.paid, self.trouble = clock, rounds, ms, [], 0

    def receive(self, of, body):
        """Status, text and how long it takes."""
        v = json.loads(body)
        task = v["messages"][0]["text"]
        i = sum(m["role"] == "assistant" for m in v["messages"])
        self.paid.append({"of": of, "ask": v["ask"], "task": task, "messages": len(v["messages"]), "max": v["max"], "at": self.clock.now, "body": v})
        d = random.Random(f"{task}/{i}")
        took = d.randint(*self.ms)
        if self.trouble and d.randrange(self.trouble) == 0 and not any(p is not self.paid[-1] and p["task"] == task and p["messages"] == len(v["messages"]) for p in self.paid):
            return 503, "busy", took
        last = self.rounds if self.rounds is not None else 1 + random.Random(task).randrange(4)
        if i >= last:
            return 200, json.dumps({"text": f"finished {task}", "calls": [], "usage": {"input": 200, "output": 20}}), took
        calls = []
        for k in range(1 + d.randrange(3)):
            name = d.choice(["find", "find", "post_letter", "post_letter", "post_letter", "no_such"])
            args = json.dumps({"n": f"{task}/{i}/{k}"}) if d.randrange(12) else d.choice(["{}", "[1]", "{nonsense"])
            calls.append({"id": f"c{i}-{k}", "name": name, "args": args})
        return 200, json.dumps({"text": f"round {i}", "calls": calls, "usage": {"input": 100, "output": 30}}), took


class Outside:
    def __init__(self, lib, clock, kind, shop, **model):
        self.lib, self.clock, self.kind = lib, clock, kind
        self.live = LiveFake(lib, clock, int(kind == "gemini"))
        s = json.dumps(shop).encode()
        self.shop = lib.sh_create(s, len(s))
        self.model = ModelFake(clock, **model)
        # Each start that reached the shop: whose, and whether it made a job. Each function that ran.
        self.starts, self.ran, self.asked = [], [], []

    def sold(self):
        return _said(self.lib.sh_sold(self.shop, _out, len(_out)))

    def http(self, of, verb, url, body):
        before = len(self.sold())
        self.asked.append((self.clock.now, of, verb, url))
        # The core follows whatever link or id it was given. The fake knows only its own.
        p = url.split("/")
        if not (url in ("jobs", "answers", "uploads") or url.startswith("jobs?name=") or p[0] == "jobs" and len(p) > 1 or p[0] == "link" and len(p) == 3):
            return {"after": 0, "status": 404, "text": "{}", "raw": "", "lost": False, "piece": False}
        args = []
        for x in (verb, url, body):
            b = x.encode()
            args += [b, len(b)]
        back = _said(self.lib.sh_receive(self.shop, self.clock.now, *args, _out, len(_out)))[0]
        if verb == "POST" and url == "jobs":
            self.starts.append({"of": of, "made": len(self.sold()) - before, "at": self.clock.now})
        return back

    def function(self, who, name, args):
        self.ran.append({"who": who, "name": name, "args": args, "at": self.clock.now})
        return json.dumps({"ok": name, "n": len(self.ran)})

    def free(self):
        self.lib.fk_free(self.live.h)
        self.lib.sh_free(self.shop)


def allow(_host, _of, _q, _what, _args):
    return True, 0, "no rule against it"


class Host:
    """One life of the program."""

    def __init__(self, lib, cfg, clock, store, net, blobs, heard, policy=allow, live=True):
        self.clock, self.store, self.net, self.blobs, self.policy, self.cfg = clock, store, net, blobs, policy, cfg
        self.heard, self.queue, self.last, self.unsaid, self.playing = heard, [], 0, False, False
        self.conn, self.ready, self.over, self.ended, self.alive = 0, False, False, "", True
        self.again = 300
        self.calls = self.longest = 0
        self.wrong, self.news = [], []
        self.hear = None  # Told of every request, for tests and measurements.
        store.host = self
        self.hub = bs.Hub(lib, cfg, store.pieces())
        store.keep(self.hub.good)
        self.live = live

    def start(self):
        self.feed(bs.START, 0, int(self.live))

    def step(self, kind, of, a, b, text):
        self.calls += 1
        return self.hub.step(self.clock.now, kind, of, a, b, text)

    def feed(self, kind, of=0, a=0, b=0, text=b""):
        if not self.alive or self.over:
            return
        for o in self.step(kind, of, a, b, text):
            if self.hear:
                self.hear(o)
            self.act(*o)

    def later(self, ms, f, *a):
        self.clock.after(ms, lambda: self.alive and f(*a))

    def act(self, what, *a):
        getattr(self, "on_" + what)(*a)

    # The log.
    def on_save(self, n, line):
        self.store.save(n, line)

    def on_fetch(self, conn, first, upto):
        self.feed_later(bs.LINES, 0, conn, first, self.store.read(range(first, upto + 1)))

    def on_agent_fetch(self, of, ask, entries):
        self.feed_later(bs.LINES, of, ask, 0, self.store.read(entries))

    def feed_later(self, *a):
        self.later(0, self.feed, *a)

    # The policy. One function for all of it.
    def decide(self, of, q, what, args):
        a = self.policy(self, of, q, what, args)
        if a is None:
            return  # It waits. Whoever decides calls `answer`.
        self.later(0, self.answer, of, q, *a)

    def answer(self, of, q, yes, limit, why):
        self.feed(bs.YES if yes else bs.NO, of, q, limit, why)

    def on_ask(self, q, what, args):
        self.decide(0, q, what, args)

    def on_ask_start(self, of):
        self.decide(of, 0, "job", "{}")

    def on_agent_ask(self, of, q, what, args):
        self.decide(of, q, what, args)

    # The conversation.
    def on_connect(self, conn):
        self.ready = False
        self.conn = conn
        # The first time at once. After a loss the host waits, and doubles it, up to a few seconds.
        self.later(0 if self.calls < 12 else self.again, self.dial, conn)

    def dial(self, conn):
        if conn == self.conn:
            self.net.connect(conn)
            self.later(10_000, self.stuck, conn)

    def stuck(self, conn):
        """A service that never says it is ready is as good as gone. Only the host can know: the core has no clock."""
        if conn == self.conn and not self.ready and not self.over:
            self.net.hangup(conn)
            self.dropped(conn)

    def connected(self, conn):
        if conn == self.conn:
            self.feed(bs.CONNECTED, 0, conn)

    def message(self, conn, text):
        if conn == self.conn:
            self.feed(bs.MESSAGE, 0, conn, 0, text)

    def dropped(self, conn):
        if conn == self.conn:
            self.conn, self.ready = 0, False
            self.again = min(self.again * 2, 4000)
            self.feed(bs.DROPPED, 0, conn)

    def on_ready(self):
        self.ready, self.again = True, 300

    def on_hangup(self, conn):
        if conn == self.conn:
            self.conn, self.ready = 0, False
        self.net.hangup(conn)

    def on_send(self, conn, text):
        if conn != self.conn:
            self.wrong.append("sent on a dead connection")
        self.net.send(conn, text)

    def on_ended(self, why):
        self.ended = why

    def on_play(self, reply, ms):
        self.queue.append([reply, ms])
        if not self.playing:
            self.playing = True
            self.later(20, self.play)

    def on_stop_sound(self):
        self.queue = []
        self.later(20, self.stopped, self.last, self.heard.get(self.last, 0))

    def stopped(self, reply, ms):
        self.feed(bs.SOUND_STOPPED, 0, reply, ms)

    def play(self):
        left = 20
        while left > 0 and self.queue:
            reply, ms = self.queue[0][0], min(left, self.queue[0][1])
            if reply != self.last and self.unsaid:
                self.say_played()
            self.heard[reply] = self.heard.get(reply, 0) + ms
            self.last, self.unsaid = reply, True
            left -= ms
            if not self.queue:
                break
            if ms == self.queue[0][1]:
                self.queue.pop(0)
            else:
                self.queue[0][1] -= ms
        if self.unsaid and (not self.queue or self.heard[self.last] % 200 < 20):
            self.say_played()
        self.playing = bool(self.queue)
        if self.playing:
            self.later(20, self.play)

    def say_played(self):
        self.unsaid = False
        self.feed(bs.PLAYED, 0, self.last, self.heard.get(self.last, 0))

    def on_run(self, call, name, args):
        self.net.function(0, call, name, args, lambda r: self.feed(bs.RESULT, 0, call, bs.IDLE, r))

    def on_cancel_run(self, call):
        pass  # A letter that was posted is posted. The core ignores a late result.

    def on_change(self, *_):
        self.wrong.append("changed a function in a conversation")

    # Jobs.
    def on_http(self, of, req, verb, url, body, take):
        self.net.http(of, req, verb, url, body, lambda back: self.reply(of, req, take, back))

    def reply(self, of, req, take, back):
        if back["lost"]:
            return self.feed(bs.JOB_BROKE, of, req, 1)
        if take == "*" and back["status"] == 200:
            return self.feed(bs.JOB_BLOB, of, req, self.blobs.keep(back["raw"]))
        text = back["text"]
        if take and take != "*":
            try:
                v = json.loads(text)
                if isinstance(v["output"]["b64"], str):
                    v["output"]["b64"] = {"blob": self.blobs.keep(v["output"]["b64"]), "bytes": 1}
                    text = json.dumps(v)
            except (ValueError, KeyError, TypeError):
                pass
        self.feed(bs.JOB_REPLY, of, req, back["status"], text)

    def on_wait(self, of, i, ms):
        self.later(ms, self.feed, bs.JOB_WOKE, of, i)

    def on_abort(self, of, req):
        self.net.abort(of, req)

    def on_cost(self, *_): pass
    def on_step(self, *_): pass
    def on_cancel_said(self, *_): pass
    def on_job_ended(self, *_): pass

    # The second agent.
    def on_model(self, of, ask, body):
        def back(status, text):
            if status:
                self.feed(bs.MODEL_REPLY, of, ask, status, text)
            else:
                self.feed(bs.MODEL_BROKE, of, ask, 1)
        self.net.model(of, ask, body, back)

    def on_agent_run(self, of, call, name, args):
        self.net.function(of, call, name, args, lambda r: self.feed(bs.FN_RESULT, of, call, 0, r))

    def on_agent_cancel_run(self, *_): pass
    def on_agent_ended(self, *_): pass

    def on_agent_wait(self, of, i, ms):
        self.later(ms, self.feed, bs.AGENT_WOKE, of, i)

    def on_over(self):
        self.over = True

    def die(self):
        self.alive = False
        self.hub.free()


# The store and the network of made-up time.
class Blobs:
    def __init__(self):
        self.all = []

    def keep(self, raw):
        self.all.append(raw)
        return len(self.all)


class SimStore:
    def __init__(self, clock, save_ms):
        self.clock, self.save_ms = clock, save_ms
        self.disk, self.half, self.coming, self.host, self.at = [], b"", [], None, 0
        self.seen = set()

    def pieces(self):
        """The file, in pieces cut anywhere."""
        data = b"".join(self.disk) + self.half
        for i in range(0, len(data), 4099):
            yield data[i:i + 4099]

    def keep(self, good):
        if good != sum(map(len, self.disk)):
            raise AssertionError("the core kept another length than what was whole")
        self.half = b""

    def save(self, n, line):
        if n != len(self.disk) + len(self.coming) + 1:
            self.host.wrong.append(f"save {n} out of order")
        self.coming.append(line.encode() + b"\n")
        self.at = max(self.at, self.clock.now + self.save_ms())
        host = self.host
        self.clock.after(self.at - self.clock.now, lambda: host.alive and self.land(n))

    def land(self, n):
        self.write(self.coming.pop(0))
        self.host.feed(bs.SAVED, 0, n)

    def write(self, line):
        self.disk.append(line)
        e = json.loads(line)
        of = e.get("of", 0)
        for k in ("live", "one", "turns"):
            r = e.get(k)
            if isinstance(r, dict):
                (name, v), = r.items()
                self.seen.add((name, of, 0 if k == "one" else v.get("ask") or v.get("call") or v.get("conn") or 0))

    def read(self, entries):
        return b"".join(self.disk[n - 1] for n in entries)

    def kill(self, d):
        """Some of the saves under way reached the disk, and perhaps a part of the next one."""
        for _ in range(d.randint(0, len(self.coming))):
            self.write(self.coming.pop(0))
        if self.coming and d.randrange(2):
            line = self.coming[0]
            self.half = line[:d.randrange(len(line))]
        self.coming, self.at = [], 0


class SimNet:
    def __init__(self, clock, out, store, host_of, ms=40):
        self.clock, self.out, self.store, self.host_of, self.ms = clock, out, store, host_of, ms
        self.conn, self.wrong, self.gone, self.down = 0, [], set(), False
        self.change = None  # Changes what a service says on its way: a list of what arrives instead.
        self.hold = None  # While this is a list, outcomes of work wait in it.

    def need(self, *key):
        if key not in self.store.seen:
            self.wrong.append(f"{key} was acted on before it was saved")

    def back(self, ms, f, *a):
        """Towards the program, if the life that asked is still the one that runs."""
        host = self.host_of()
        self.clock.after(ms, lambda: host.alive and f(*a))

    def connect(self, conn):
        self.need("Opening", 0, conn)
        host = self.host_of()
        self.conn = conn
        if self.down:
            return self.back(self.ms * 2, self.lose, conn)

        def up():
            if self.conn == conn and host.alive:
                self.out.live.open(lambda m: self.back(self.ms, self.say, host, conn, m))
                host.connected(conn)
        self.back(self.ms * 2, up)

    def say(self, host, conn, m):
        if conn == self.conn:
            for x in self.change("live", m, 200) if self.change else [m]:
                host.message(conn, x)

    def send(self, conn, text):
        host = self.host_of()
        self.clock.after(self.ms, lambda: host.alive and conn == self.conn and self.out.live.receive(text))

    def hangup(self, conn):
        if conn == self.conn:
            self.conn = 0
            self.out.live.close()

    def lose(self, conn=None):
        conn = conn or self.conn
        if conn and conn == self.conn:
            self.conn = 0
            self.out.live.close()
            self.host_of().dropped(conn)

    def abort(self, of, req):
        self.gone.add((of, req))

    def pass_on(self, f):
        if self.hold is None:
            f()
        else:
            self.hold.append(f)

    # A request that has left arrives, whether or not the program still lives.
    def http(self, of, req, verb, url, body, done):
        if url == "jobs":
            self.need("Starting", of, 0)
            self.need("Allowed", of, 0)
        host = self.host_of()

        def arrive():
            b = self.out.http(of, verb, url, body)
            if self.change:
                b = dict(b, text=self.change("job", b["text"], b["status"])[0] if b["text"] else "")
            self.clock.after(self.ms + b["after"], self.pass_on, lambda: host.alive and (of, req) not in self.gone and done(b))
        self.clock.after(self.ms, arrive)

    def model(self, of, ask, body, done):
        self.need("Asking", of, ask)
        host = self.host_of()

        def arrive():
            status, text, took = self.out.model.receive(of, body)
            if self.change:
                text = self.change("model", text, status)[0]
            self.clock.after(self.ms + took, self.pass_on, lambda: host.alive and (of, ask) not in self.gone and done(status, text))
        self.clock.after(self.ms, arrive)

    def function(self, of, call, name, args, done):
        self.need("Approved" if of else "Allowed", of, call)
        r = self.out.function(f"{of}/{call}", name, args)
        self.back(300 + len(args) * 37 % 2500, done, r)


class Sim:
    """One assistant in made-up time. It can be killed and started again, and the outside goes on."""

    def __init__(self, lib, fake, kind, seed=0, service="runway", save_ms=lambda: 2, policy=allow, shop=(), **model):
        self.lib, self.clock, self.policy = lib, Clock(), policy
        self.cfg = config(kind, f"t{seed}", service)
        s = {"service": service, "think_ms": 20000, "queue_ms": 1000, "price": 50} | dict(shop)
        self.out = Outside(fake, self.clock, kind, s, **model)
        self.store, self.blobs, self.heard = SimStore(self.clock, save_ms), Blobs(), {}
        self.net = SimNet(self.clock, self.out, self.store, lambda: self.host)
        self.wrong, self.host, self.fuse, self.lives = [], None, None, 0

    def begin(self, fuse=None, live=True):
        """A new life, which may end at any step: `fuse` counts inputs to the core and requests acted on."""
        self.fuse = fuse
        self.lives += 1
        self.net.conn = 0
        self.host = h = Host(self.lib, self.cfg, self.clock, self.store, self.net, self.blobs, self.heard, self.policy, live)
        step, act = h.step, h.act

        def burn():
            if self.fuse is not None:
                self.fuse -= 1
                if self.fuse < 0:
                    raise Killed

        def step2(*a):
            burn()
            return step(*a)

        def act2(*a):
            burn()
            act(*a)
        h.step, h.act = step2, act2
        h.start()

    def kill(self, d):
        h = self.host
        self.wrong += h.wrong
        h.die()
        self.fuse = None
        self.net.conn = 0
        self.out.live.close()
        self.store.kill(d)
        # A reply nobody wrote down is not in the log, and its number is used again.
        known = {v["reply"] for v in records(self.store.disk, "live", "ReplyBegan")}
        for n in [n for n in self.heard if n not in known]:
            del self.heard[n]

    def person(self, text, ms=600, talks=(), asks=()):
        """Somebody speaks, if the microphone is open. `asks` are the calls of the reply."""
        if not (self.host.alive and self.host.ready):
            return False
        self.out.live.person(text, ms, {"talks": [{"text": t, "ms": n} for t, n in talks], "asks": [{"name": n, "args": a} for n, a in asks]})
        return True

    def free(self):
        self.host.die()
        self.out.free()


def parse(lines):
    for line in lines:
        e = json.loads(line)
        for k in ("live", "one", "turns", "log"):
            if k in e:
                r = e[k]
                name, v = (r, {}) if isinstance(r, str) else ("log", r) if k == "log" else next(iter(r.items()))
                yield e["n"], e.get("of", 0), k, name, v


def records(lines, kind, name):
    return [v for _, _, k, x, v in parse(lines) if k == kind and x == name]


def faults(lines, out, heard, settled=True, told=True, swapped=False):
    """What is wrong with a log in which nothing is under way, held against the records of the outside."""
    bad = []
    began, calls, asks, jobs, agents, replied = {}, {}, {}, {}, {}, {}
    news, ends = {}, {}
    i = 0
    for n, of, k, name, v in parse(lines):
        i += 1
        if n != i:
            bad.append(f"entry {i} has the number {n}")
            i = n
        if k == "live":
            if name == "ReplyBegan":
                if v["reply"] in began:
                    bad.append(f"reply {v['reply']} began twice")
                began[v["reply"]] = {"made": 0, "heard": 0, "used": 0}
            elif name == "ReplyMade":
                began[v["reply"]]["made"] += 1
                began[v["reply"]]["ms"] = v["ms"]
            elif name == "Used" and v["reply"]:
                began[v["reply"]]["used"] += 1
            elif name in ("ReplyHeard", "HeardSoFar"):
                truth = heard.get(v["reply"], 0)
                if v["ms"] > truth or (v.get("exact") and v["ms"] != truth):
                    bad.append(f"reply {v['reply']}: {v['ms']} ms logged as heard, {truth} played")
                if name == "ReplyHeard":
                    began[v["reply"]]["heard"] += 1
            elif name == "Called":
                calls[v["call"]] = dict(v, results=[])
            elif name == "Returned":
                calls[v["call"]]["results"].append(v["how"])
            elif name == "News":
                news[v["of"]] = news.get(v["of"], 0) + 1
        elif k == "one":
            j = jobs.setdefault(of, {"ends": [], "last": 0, "again": 0, "cost": None})
            if name == "Ended":
                j["ends"].append(v["how"])
            elif name == "Cost" and v["last"]:
                j["last"] += 1
                j["cost"] = (v["amount"], v["sure"])
        elif k == "turns":
            a = agents.setdefault(of, {"ends": []})
            if name == "Ended":
                a["ends"].append(v["how"])
            elif name == "Asking":
                asks[of, v["ask"]] = []
            elif name in ("Replied", "NoReply"):
                asks[of, v["ask"]].append(v.get("how", "replied"))
                for c in v.get("calls", ()):
                    replied[of, c["call"]] = []
            elif name == "Returned":
                replied[of, v["call"]].append(v["how"])
    if settled:
        for r, c in began.items():
            if (c["made"], c["heard"], c["used"]) != (1, 1, 1):
                bad.append(f"reply {r}: {c}")
        for c, v in calls.items():
            if len(v["results"]) != 1:
                bad.append(f"call {c} {v['name']}: results {v['results']}")
        for of, j in jobs.items():
            if len(j["ends"]) != 1 or j["last"] != 1:
                bad.append(f"job {of}: ends {j['ends']}, last costs {j['last']}")
        for of, a in agents.items():
            if len(a["ends"]) != 1:
                bad.append(f"agent {of}: ends {a['ends']}")
        for x, r in asks.items():
            if len(r) != 1:
                bad.append(f"model call {x}: ends {r}")
        for x, r in replied.items():
            if len(r) != 1:
                bad.append(f"agent call {x}: results {r}")
    # What was really paid for, by the services' own records.
    made = {}
    for s in out.starts:
        made[s["of"]] = made.get(s["of"], 0) + s["made"]
    for of, n in made.items():
        if n > 1:
            bad.append(f"job {of} was started {n} times")
        if n and of in jobs and jobs[of]["ends"] == ["failed"] and jobs[of]["cost"] == (0, "Known"):
            bad.append(f"job {of} is said to have been free, and was started")
        if of not in jobs:
            bad.append(f"job {of} is not in the log")
    for of, j in jobs.items():
        if j["ends"] == ["done"] and made.get(of, 0) != 1:
            bad.append(f"job {of} is done, and the service made {made.get(of, 0)}")
    same, once = {}, set()
    for p in out.model.paid:
        x = (p["of"], p["ask"])
        if x in once:
            bad.append(f"model call {x} was sent twice")
        once.add(x)
        if x not in asks:
            bad.append(f"model call {x} is not in the log")
        same.setdefault((p["of"], p["messages"]), []).append(x)
    for x, all_ in same.items():
        kept = [a for a in all_ if asks.get(a) == ["replied"]]
        if len(kept) > 1:
            bad.append(f"model call {x} was paid for {len(all_)} times and the log does not say why")
    runs = {}
    for r in out.ran:
        if r["name"] in UNSAFE:
            # Arguments are never used twice, unless one agent was given another's reply (`swapped`): then each call counts.
            x = (r["name"], r["who"] if swapped else r["args"])
            runs[x] = runs.get(x, 0) + 1
    bad += [f"{x} ran {n} times" for x, n in runs.items() if n > 1]
    if told:
        text = "".join(t for _, t in out.live.got).replace("\\", "")
        for of in [*jobs, *agents]:
            tool = calls[of]["name"]
            as_result = tool == "make_clip" and calls[of]["results"] == ["done"]
            if news.get(of, 0) + as_result != 1:
                bad.append(f"the outcome of {tool} {of} was given {news.get(of, 0) + as_result} times")
            if f'{{"work":{of},' not in text:
                bad.append(f"the live model never heard of {tool} {of}")
    return bad
