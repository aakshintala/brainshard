"""Throwaway: tests.py LIB wire|guard|edge|key|breaks. Each starts a stand-in of its own, and they can run side by side."""
import asyncio
import base64
import json
import os
import random
import shutil
import signal
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "fake")]
import check
import money
import tones
import wire
from net import MIC_SLOTS, QUIET_MS, LiveBudget

LIB, bad = sys.argv[1], 0


def say(what, good, more=""):
    global bad
    bad += not good
    print(f"{'ok  ' if good else 'BAD '} {what}{f': {more}' if more and not good else ''}", flush=True)


def dummy(path):
    k = "sk-proj-" + base64.b64encode(os.urandom(60), b"AB").decode().rstrip("=")
    with open(path, "w", opener=lambda p, f: os.open(p, f, 0o600)) as f:
        f.write(k + "\n")
    return k


class StandIn:
    def __init__(self, folder, key_file, quirk="", *more):
        self.records = os.path.join(folder, f"records-{time.time_ns()}")
        self.p = subprocess.Popen([sys.executable, f"{HERE}/standin.py", "--key-file", key_file, "--records", self.records, "--quirk", quirk, *more], stdout=subprocess.PIPE, text=True)
        self.port = int(self.p.stdout.readline())
        self.base = f"http://127.0.0.1:{self.port}/v1"

    def took(self):
        return [json.loads(x) for x in open(self.records)]

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.p.terminate()
        self.p.wait()


class Place:
    """A folder with a key, tones and a ledger."""

    def __init__(self, folder):
        self.f = folder
        self.key_file, self.ledger = f"{folder}/key", f"{folder}/ledger"
        self.key = dummy(self.key_file)
        tones.make(f"{folder}/speech")
        money.Ledger.create(self.ledger)

    def args(self, scene, base, *more, key=None):
        return [sys.executable, f"{HERE}/scenes.py", scene, "--key-file", key or self.key_file, "--speech", f"{self.f}/speech", "--out", f"{self.f}/out", "--ledger", self.ledger, "--base", base, "--lib", LIB, *more]

    def start(self, *a, **k):
        return subprocess.Popen(self.args(*a, **k), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

    def run(self, *a, **k):
        p = self.start(*a, **k)
        out = p.communicate(timeout=120)[0]
        with open(f"{self.f}/printed-{time.time_ns()}", "w") as f:
            f.write(out)
        return p.returncode, out

    def fill(self, dollars):
        """As if so much had been spent before."""
        led = money.Ledger(self.ledger)
        led.settle(led.reserve("before", int(dollars * money.NANO)), int(dollars * money.NANO))


# The transport.
async def hostile(answer, n=1):
    """What the client makes of a server that says this after the handshake."""
    import hashlib

    async def serve(r, w):
        h = (await r.readuntil(b"\r\n\r\n")).decode().lower().split("sec-websocket-key: ")
        raw = h[1].split("\r\n")[0]
        # The head was lowered only to find it.
        serve.sent = raw
        w.write(answer(raw) if callable(answer) else answer)
        try:
            serve.back = await asyncio.wait_for(r.read(200), 1)
        except TimeoutError:
            serve.back = b""
        w.close()
    srv = await asyncio.start_server(serve, "127.0.0.1", 0)
    port = srv.sockets[0].getsockname()[1]
    real, fixed = os.urandom, b"0123456789abcdef"
    wire.os.urandom = lambda k: fixed[:k]
    try:
        accept = base64.b64encode(hashlib.sha1(base64.b64encode(fixed) + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest())
        serve_head = b"HTTP/1.1 101 X\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: " + accept + b"\r\n\r\n"
        body = answer
        answer = (lambda _raw: serve_head + body) if not callable(body) else body
        try:
            ws = await wire.WebSocket.open(wire.Address(f"http://127.0.0.1:{port}"), wire.Key("sk-test-12345678"), "/x")
        except (wire.NotSent, wire.Denied) as e:
            return type(e).__name__, None
        got = [m async for m in ws.messages()]
        return got, ws.code
    finally:
        wire.os.urandom = real
        srv.close()


def refuses(f, *a):
    try:
        f(*a)
    except SystemExit:
        return True
    return False


async def wires(f):
    say("RFC 6455's own example of a masked frame", wire.frame(1, b"Hello", bytes.fromhex("37fa213d")) == bytes.fromhex("818537fa213d7f9f4d5158"))
    for n in (0, 1, 125, 126, 65535, 65536, 200_001):
        d = os.urandom(n)
        x = wire.frame(2, d)
        k = 2 if n < 126 else 4 if n < 65536 else 10
        m = x[k:k + 4]
        if bytes(b ^ m[i % 4] for i, b in enumerate(x[k + 4:])) != d:
            say(f"a frame of {n} bytes", False)
    say("frames of every size of length field can be read back", True)
    for name, data, want in [
        ("pieces with a ping between them", b"\x01\x03abc" + b"\x89\x02hi" + b"\x80\x03def" + b"\x88\x02\x03\xe8", (["abcdef"], 1000)),
        ("a masked frame from a server", b"\x81\x81aaaab", ([], 1002)),
        ("a piece of nothing", b"\x80\x01a", ([], 1002)),
        ("a ping in pieces", b"\x09\x01a", ([], 1002)),
        ("a reserved bit", b"\xc1\x01a", ([], 1002)),
        ("text that is not UTF-8", b"\x81\x01\xff", ([], 1007)),
        ("a frame of 2^60 bytes", b"\x81\x7f\x10" + bytes(7), ([], 1009)),
        ("an end in mid-frame", b"\x81\x05ab", ([], None)),
        ("a handshake with a wrong answer", lambda _: b"HTTP/1.1 101 X\r\nUpgrade: websocket\r\nSec-WebSocket-Accept: abc\r\n\r\n", ("NotSent", None)),
        ("an ordinary page in its place", lambda _: b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nhi", ("Denied", None)),
    ]:
        got = await hostile(data)
        say(name, got == want, got)
    for base in ("http://example.com/v1", "https://10.0.0.1/v1", "http://localhost/v1", "http://127.0.0.1@example.com/v1", "ftp://127.0.0.1/v1", "https://api.openai.com/v2", "http://127.0.0.1.example.com/v1"):
        say(f"no other address than a loopback number: {base}", refuses(wire.Address, base))
    say("a certificate of our own is not for the real service", refuses(wire.Address, None, "x"))
    k = f"{f}/open-key"
    with open(k, "w") as g:
        g.write("sk-12345678")
    os.chmod(k, 0o644)
    say("a key file that others can read is refused", refuses(wire.Key.read, k))
    # TLS. The stand-in gets a certificate from nobody we trust.
    p = Place(tempfile.mkdtemp(dir=f))
    for who, san in (("good", "IP:127.0.0.1"), ("other", "DNS:api.openai.com")):
        subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-days", "2", "-subj", "/CN=standin", "-addext", f"subjectAltName={san}", "-keyout", f"{f}/{who}.key", "-out", f"{f}/{who}.pem"], check=True, capture_output=True)
        with StandIn(f, p.key_file, "unusual-frames", "--cert", f"{f}/{who}.pem", "--cert-key", f"{f}/{who}.key") as s:
            base, key = s.base.replace("http:", "https:"), wire.Key.read(p.key_file)
            for ca in (None, f"{f}/{who}.pem"):
                try:
                    ws = await wire.WebSocket.open(wire.Address(base, ca), key, "/realtime?model=gpt-realtime-2.1")
                    first = json.loads(await anext(ws.messages()))["type"]
                    ws.cut()
                    status = (await wire.post(wire.Address(base, ca), key, "/responses", b'{"model":"gpt-6-luna","input":"x"}'))[0]
                    got = first, status
                except wire.NotSent as e:
                    got = str(e)
                if ca and who == "good":
                    say("TLS with a certificate we trust, live and HTTPS", got == ("session.created", 200), got)
                else:
                    say(f"TLS with {'a name that is not its own' if ca else 'a certificate nobody signed'} is refused before the key is sent", isinstance(got, str) and "certificate" in got and not s.took(), got)
                    print("      ", got)


# The guard by itself.
def guards(f):
    path, cap = f"{f}/l", money.CAP

    def new():
        nonlocal path
        path = f"{f}/l{time.time_ns()}"
        money.Ledger.create(path)
        return money.Ledger(path)

    def no(g, *a, **k):
        try:
            g(*a, **k)
        except money.Refused:
            return True
        return False
    a = new()
    x = a.reserve("all of it", cap)
    say("exactly the limit is allowed", a.held == cap)
    say("one nano-dollar more is not", no(a.reserve, "x", 1) and not a.room(1) and a.room(0))
    a.settle(x, cap - 10)
    say("what was not used can be used again, to the last nano-dollar", no(a.reserve, "x", 11) and not no(a.reserve, "x", 10))
    y = new()
    x = y.reserve("a", cap - 5)
    say("raising stops at the limit too", no(y.lift, x, cap + 1) and not no(y.lift, x, cap) and y.held == cap)
    say("a run cannot raise the limit", bool(raises(money.BadLedger, money.Ledger, path, cap + 1)))
    b = money.Ledger(path)
    say("a second program sees what the first set aside", b.held == cap and no(b.reserve, "x", 1))
    say("with no ledger nothing starts", bool(raises(money.BadLedger, money.Ledger, f"{f}/none")))
    # A kill between setting aside and the report.
    new()
    code = f"import sys;sys.path[:0]=[{HERE!r}];import money,time;l=money.Ledger({path!r});l.reserve('a',3*10**9);print('set',flush=True);time.sleep(60)"
    p = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE)
    p.stdout.readline()
    p.send_signal(signal.SIGKILL)
    p.wait()
    c = money.Ledger(path)
    say("what was set aside outlives SIGKILL", c.held == 3 * money.NANO and no(c.reserve, "x", money.NANO + 1) and not no(c.reserve, "x", money.NANO))
    # Half a line, from a kill while it was written.
    with open(path, "ab") as g:
        g.write(b'{"at":1,"do":"reserve","id":"z","na')
    d = money.Ledger(path)
    say("half a line is cut off, and the rest holds", d.held == cap and open(path, "rb").read().endswith(b"\n"))
    with open(path, "ab") as g:
        g.write(b"nonsense\n")
    say("a damaged line stops everything", bool(raises(money.BadLedger, money.Ledger, path)) and bool(raises(money.BadLedger, d.reserve, "x", 0)))
    # Many programs at the last dollar.
    new()
    code = f"import sys;sys.path[:0]=[{HERE!r}];import money\nl=money.Ledger({path!r});n=0\nfor _ in range(60):\n try: l.reserve('r',{cap // 100});n+=1\n except money.Refused: pass\nprint(n)"
    ps = [subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True) for _ in range(4)]
    n = sum(int(p.communicate()[0]) for p in ps)
    say("four programs at once take 100 of 100 places", n == 100 and money.Ledger(path).held == cap // 100 * 100, n)
    # A live conversation that does as it likes, as far as the service's rules let it.
    worst = ends = 0
    for seed in range(300):
        r, now = random.Random(seed), [0]
        led = new()
        if seed % 3:
            led.settle(led.reserve("before", x := r.randrange(3 * money.NANO, cap)), x)
        g = LiveBudget(led, 800, 6000, lambda: now[0])
        g.set_up(3000)
        asked = turns = 0
        running = None
        for i in range(40):
            now[0] += r.choice((50, 700, 2500))
            g.rest()
            k = r.randrange(6)
            try:
                if k == 0:
                    g.ask()
                    asked += 1
                elif k == 1 and not g.mic:
                    g.speak(r.randint(500, 9000))
                    turns = r.randint(0, MIC_SLOTS)
                    g.speaking = False
                    if turns == 0:
                        g.spoken()
                elif k == 2:
                    g.add_text(r.randint(10, 3000))
                elif k == 3 and running is None and (asked or turns):
                    if turns:
                        turns -= 1
                        g.event({"type": "input_audio_buffer.committed", "item_id": f"i{i}"})
                        if not turns:
                            g.spoken()
                    else:
                        asked -= 1
                    running = i
                    most = g.ledger.open[g.free[0]] if g.free else 0
                    inp = {"text_tokens": min(6000, g.text) + 800, "audio_tokens": min(g.sound, 6000)}
                    real = {"input_tokens": min(6000, g.text + g.sound) + 800, "output_tokens": 800, "input_token_details": inp, "output_token_details": {"audio_tokens": 800, "text_tokens": 0}}
                    if sum(inp.values()) > real["input_tokens"]:
                        inp["text_tokens"] = real["input_tokens"] - inp["audio_tokens"]
                    none = not g.free
                    stop = g.event({"type": "response.created", "response": {"id": i}})
                    if none:
                        worst = 1
                        say(f"seed {seed}: a reply began with nothing set aside", False)
                    elif stop:
                        # There is money for this one, and none for the next.
                        ends += 1
                        break
                    if money.reply_cost(real) > most:
                        worst = 1
                        say(f"seed {seed}: a reply could cost more than was set aside", False, (money.reply_cost(real), most))
                elif k == 4 and running is not None:
                    g.event({"type": "response.done", "response": {"id": running, "usage": real if r.randrange(4) else None}})
                    running = None
                elif k == 5 and r.randrange(6) == 0:
                    g.gone()
                    asked = turns = 0
                    running = None
                    g.set_up(3000)
            except money.Refused:
                ends += 1
                break
            if led.spent + led.held > cap:
                worst = 1
                say("over the limit", False)
    say("300 made-up conversations: no reply without money set aside, none dearer than that, never over the limit", not worst and ends)
    print(f"       {ends} of them were stopped by the limit")


def raises(kind, f, *a):
    try:
        f(*a)
    except kind as e:
        return str(e) or "yes"


# The guard in the whole program.
def edge(f):
    places = [Place(tempfile.mkdtemp(dir=f)) for _ in range(5)]
    a, b, c, d, e = places
    with StandIn(f, a.key_file) as s, StandIn(f, b.key_file) as t, StandIn(f, c.key_file, "no-usage") as u, StandIn(f, d.key_file, "busy-once") as v, StandIn(f, e.key_file) as w:
        a.fill(3.97)
        b.fill(3.70)
        e.fill(3.95)
        ps = [a.start("talk", s.base), b.start("talk", t.base), c.start("talk", u.base), d.start("work", v.base), e.start("work", w.base, "--deadline", str(time.time() + 20))]
        outs = [p.communicate(timeout=100)[0] for p in ps]
        for p, o in zip(places, outs):
            with open(f"{p.f}/printed", "w") as g:
                g.write(o)
        la, lb, lc, ld, le = [money.Ledger(p.ledger) for p in places]
        say("$3.97 spent: refused before anything was sent", ps[0].returncode == 4 and not s.took() and la.spent == int(3.97 * money.NANO) and la.held == 0, outs[0])
        cost = sum(money.reply_cost(x["usage"]) for x in t.took() if x["what"] == "live reply") + sum(x["usage"]["seconds"] * money.HEAR_SECOND for x in t.took() if x["what"] == "transcription")
        say("$3.70 spent: it starts, and stops on the way, under the limit", ps[1].returncode == 4 and cost > 0 and 3.70 * money.NANO + cost <= money.CAP and lb.spent + lb.held <= money.CAP, outs[1])
        print("       it says:", next((x.strip() for x in outs[1].split("\n") if "STOPPED" in x), "?")[:170])
        say("no usage reported: nothing counts as spent, and all of it stays set aside", lc.spent == 0 and lc.held > 0, outs[2])
        true = sum(money.reply_cost(x["usage"]) for x in u.took() if x["what"] == "live reply") + sum(x["usage"]["seconds"] * money.HEAR_SECOND for x in u.took() if x["what"] == "transcription")
        say("   and that is more than it really cost", lc.held > true, (lc.held, true))
        print(f"       set aside {money.dollars(lc.held)}, really {money.dollars(true)}")
        say("429 once: asked again after a wait, and done", ps[3].returncode in (0, 1) and sum(x["what"] == "request" for x in v.took()) >= 4, outs[3])
        say("$3.95 spent: no picture, no reply", ps[4].returncode == 4 and not any(x["what"] == "request" for x in w.took()), outs[4])
    # The time limit.
    p = Place(tempfile.mkdtemp(dir=f))
    with StandIn(f, p.key_file) as s:
        t = time.time()
        code, out = p.run("talk", s.base, "--deadline", str(t + 22))
        say("when the time is up it closes by itself", "time is up" in out and time.time() - t < 15 and code != 0, out)
        t = time.time()
        code, out = p.run("talk", s.base, "--deadline", str(t + 0.9))
        say("and if that does not work it ends at once", code == 3 and time.time() - t < 3, out)


# The key.
def find(folder, key):
    """Every file under it that holds the key, a good part of it, or another writing of it."""
    forms = [key.encode(), key[:14].encode(), key[-10:].encode(), key[8:24].encode(), base64.b64encode(key.encode())[4:40], base64.b64encode(b"Bearer " + key.encode())[12:40], key.encode().hex().encode()[:40]]
    hit, n = [], 0
    for d, _, files in os.walk(folder):
        for x in files:
            if x == "key":
                continue
            n += 1
            data = open(os.path.join(d, x), "rb").read()
            if any(form in data for form in forms):
                hit.append(x)
    return hit, n


def keys(f):
    with open(f"{f}/planted", "w") as g:
        g.write("x" + base64.b64encode(b"Bearer sk-proj-abcdefghijklmnopqrstuvwxyz0123456789").decode())
    say("the search finds a key that is there", find(f, "sk-proj-abcdefghijklmnopqrstuvwxyz0123456789")[0] == ["planted"])
    os.remove(f"{f}/planted")
    p = Place(tempfile.mkdtemp(dir=f))
    other = Place(tempfile.mkdtemp(dir=f))
    with StandIn(p.f, p.key_file, "unusual-frames") as s, StandIn(p.f, other.key_file) as t, StandIn(p.f, other.key_file, "bad-key-after-open") as u:
        ps = [p.start("talk", s.base), p.start("errors", s.base), p.start("drop", s.base), p.start("kill", s.base), p.start("talk", t.base), p.start("talk", u.base), p.start("talk", "http://127.0.0.1:9/v1")]
        time.sleep(2)
        seen, looked = [], 0
        for d in os.listdir("/proc"):
            if d.isdigit():
                try:
                    args, env = open(f"/proc/{d}/cmdline", "rb").read(), open(f"/proc/{d}/environ", "rb").read()
                except OSError:
                    continue
                looked += b"scenes.py" in args
                if p.key.encode() in args + env:
                    seen.append(d)
        say("no process has it as an argument or in its environment", not seen and looked >= 5, (seen, looked))
        outs = [x.communicate(timeout=100)[0] for x in ps]
    for i, o in enumerate(outs):
        with open(f"{p.f}/printed-{i}", "w") as g:
            g.write(o)
    say("the good runs were good", [x.returncode for x in ps[:4]] == [0] * 4, [o[-300:] for o in outs[:4]])
    for i, name in ((4, "a login that fails at once (401)"), (5, "a login that fails after the connection is open"), (6, "nobody there")):
        say(f"{name} ends the run", ps[i].returncode == 5, outs[i])
        print("       it says:", next((x.strip() for x in outs[i].split("\n") if "STOPPED" in x), "?")[:150])
    hit, n = find(p.f, p.key)
    say(f"the key is in none of {n} files: logs, recordings, ledger, pictures, notes, and all that was printed", not hit and n > 30, hit)
    text = open(f"{p.f}/out/" + sorted(x for x in os.listdir(f"{p.f}/out") if x.startswith("errors"))[0] + "/wrong-key/recording.jsonl").read()
    say("the quoted piece of a wrong key was taken out of the error", "[key]" in text and "wxyz" not in text and "made-up" not in text, text[-400:])


# Each check, broken once.
def breaks(f):
    p = Place(f)
    with StandIn(f, p.key_file) as s:
        ps = [p.start("talk", s.base), p.start("work", s.base)]
        outs = [x.communicate(timeout=100)[0] for x in ps]
        say("two good runs to break", [x.returncode for x in ps] == [0, 0], outs)
    names, made = {}, []

    def broken(name, scene, file, change, want):
        folder, led = f"{f}/broken-{len(made)}", p.ledger
        made.append(name)
        shutil.copytree(f"{f}/out/{scene}-1", folder)
        path = os.path.join(folder, file) if file != "ledger" else f"{folder}/ledger"
        if file == "ledger":
            shutil.copy(p.ledger, path)
            led = path
        ls = open(path).read().split("\n")[:-1]
        new = change(ls)
        assert new != ls, name
        with open(path, "w") as g:
            g.writelines(x + "\n" for x in new)
        l = money.Ledger(led, tag=f"{scene}-1")
        reds = [n for n, good, *_ in check.compare(folder, l) if not good]
        names[want] = names.get(want, 0) + (want in reds)
        say(f"{name}  ->  {want!r}", want in reds, reds)

    def first(ls, has, f, last=False):
        i = [i for i, x in enumerate(ls) if all(h in x for h in ([has] if isinstance(has, str) else has))][-1 if last else 0]
        r = f(ls[i])
        return ls[:i] + (r if isinstance(r, list) else [r]) + ls[i + 1:]

    def put(*path_and_value):
        *path, value = path_and_value

        def g(line):
            v = at = json.loads(line)
            for k in path[:-1]:
                at = at[k]
            at[path[-1]] = value(at[path[-1]]) if callable(value) else value
            return json.dumps(v)
        return g
    each, usage, text = "each reply of the service is in the log once, with its three endings", "usage is what the service reported", "the text of each reply is what was sent"
    broken("a reply the log does not have", "talk", "recording.jsonl", lambda l: first(l, "response.created", lambda x: [x, x.replace('"resp_', '"resp_9')], True), each)
    broken("a second ending", "talk", "log.jsonl", lambda l: first(l, '"Used"', lambda x: x.replace('"Used"', '"ReplyHeard"').replace('"input"', '"ms"')[:-3] + ',"why":"all","exact":false,"text":""}}}'), each)
    broken("one token too many", "talk", "log.jsonl", lambda l: first(l, '"Used"', put("live", "Used", "input", lambda n: n + 1)), usage)
    broken("the second agent's usage", "work", "log.jsonl", lambda l: first(l, '"Replied"', put("turns", "Replied", "output", 1)), usage)
    broken("the picture's usage", "work", "log.jsonl", lambda l: first(l, '"one":{"Used"', put("one", "Used", "output", 1)), usage)
    broken("another word", "talk", "log.jsonl", lambda l: first(l, '"ReplyMade"', put("live", "ReplyMade", "text", "something else")), text)
    broken("another word of the person's", "talk", "log.jsonl", lambda l: first(l, '"PersonSaid"', put("live", "PersonSaid", "text", "?")), "the person's words are what was transcribed")
    broken("20 ms more heard than played", "talk", "log.jsonl", lambda l: first(l, ['"ReplyHeard"', '"person"'], put("live", "ReplyHeard", "ms", lambda n: n + 20)), "what was heard is what was played")
    broken("another position sent", "talk", "recording.jsonl", lambda l: first(l, 'item.truncate"', put("msg", "audio_end_ms", lambda n: n + 20)), "the service was told the same position")
    broken("no position sent", "talk", "recording.jsonl", lambda l: [x for x in l if "item.truncate" not in x], "the service was told the same position")
    broken("a result twice", "work", "recording.jsonl", lambda l: first(l, "function_call_output", lambda x: [x, x]), "each function call has one result")
    broken("a call nobody wrote down", "work", "recording.jsonl", lambda l: first(l, "response.function_call_arguments.done", lambda x: [x, x.replace('"call_1"', '"call_91"')]), "each function call has one result")
    broken("a note written twice", "work", "ran.jsonl", lambda l: first(l, "write_note", lambda x: [x, x]), "nothing was run or sent twice")
    broken("a request sent twice", "work", "recording.jsonl", lambda l: first(l, '"http": "POST /images', lambda x: [x, x.replace("-http", "-http9")]), "nothing was run or sent twice")
    def halved(ls):
        mine = [json.loads(x)["id"] for x in ls if '"talk-1"' in x and '"live reply"' in x]
        i = next(i for i, x in enumerate(ls) if '"settle"' in x and json.loads(x)["id"] in mine)
        return ls[:i] + [put("nano", lambda n: n // 2)(ls[i])] + ls[i + 1:]
    broken("too little in the ledger", "talk", "ledger", halved, "the ledger holds what the usage reports come to")
    broken("a real id in the recording", "talk", "recording.jsonl", lambda l: [x.replace('"resp_1"', '"resp_Dx81kd93kdk2Ls0"') for x in l], "no id, limit or key is in the recording")
    broken("a piece of a key in the recording", "talk", "recording.jsonl", lambda l: [x.replace('"resp_1"', '"sk-abcd"') for x in l], "no id, limit or key is in the recording")
    every = [n for n, *_ in check.compare(f"{f}/out/talk-1", money.Ledger(p.ledger, tag="talk-1"))]
    say("every check went red at least once", all(names.get(n) for n in every), [n for n in every if not names.get(n)])


with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as folder:
    what = sys.argv[2]
    if what == "wire":
        asyncio.run(wires(folder))
    else:
        {"guard": guards, "edge": edge, "key": keys, "breaks": breaks}[what](folder)
print(f"{what}: {'all good' if not bad else f'{bad} BAD'}")
sys.exit(bool(bad))
