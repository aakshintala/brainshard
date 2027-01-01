"""Throwaway: the voice assistant on OpenAI's own service, one scene for each command. See RUN.md.

scenes.py ledger --ledger FILE: makes the ledger that all runs share.
scenes.py SCENE --key-file FILE --speech FOLDER --out FOLDER --ledger FILE [--base http://127.0.0.1:PORT/v1]
SCENE is talk, work, late, drop, kill, history or errors. `check FOLDER` holds a finished run against its recording again."""
import argparse
import asyncio
import json
import os
import signal
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "fake")]
import check
import money
import wire
from assistant import FileBlobs, FileStore, Heard, RealClock
from joined import bs, records
from net import OpenAiNet, RealHost
from record import Recorder

RUN_S, CLOSE_S = 240, 222
MOST, KEEP = 800, 6000  # Tokens: the output of one live reply, and what the service may reread for one.
TEXT_MOST = 400
SCENES = ("talk", "work", "late", "drop", "kill", "history", "errors")


def schema(**fields):
    return json.dumps({"type": "object", "properties": {k: {"type": "string", "description": v} for k, v in fields.items()}, "required": list(fields), "additionalProperties": False})


def config(name, keep=KEEP):
    return {
        "kind": "openai", "name": name,
        "live": {"instructions": "You are a friendly voice assistant. Speak English. Keep answers to one or two sentences, unless you are asked for a long story: then tell it at length. "
                                 "When you are asked for the weather, a picture or a written note, call the function for it at once, and do not make up its result. "
                                 "A system message that starts with \"news:\" says how work you started has ended: tell the person in one sentence.",
                 "voice": "marin", "hear": money.HEAR_MODEL, "effort": "low", "most": MOST, "keep": keep, "silence_ms": 500},
        "agent": {"model": money.TEXT_MODEL, "instructions": "You do one written task. First look up a fact with look_up. Then store the text with write_note, once. Then answer with the text alone.", "effort": "none", "most": TEXT_MOST},
        "tools": [
            {"name": "get_weather", "about": "The weather in a city now. It can take a while.", "schema": schema(city="The city, in English")},
            {"name": "make_picture", "about": "Starts making a picture. It returns at once, and news follows when the picture is there.", "schema": schema(text="What the picture shows"),
             "does": "job", "service": "openai", "want": "picture", "news": True, "model": money.IMAGE_MODEL,
             "extra": '"size":"1536x1024","quality":"low","complexity":"low","output_format":"jpeg","output_compression":50'},
            {"name": "hand_over", "about": "Gives a written task, such as a note, to a colleague who writes. It returns at once, and news follows when the text is there.", "schema": schema(text="The whole task"),
             "does": "agent", "news": True},
            {"name": "stop_work", "about": "Stops all work that was started.", "schema": schema(), "does": "stop"},
        ],
        "agent_tools": [
            {"name": "look_up", "safe": True, "needs": ["topic"], "about": "A short fact about a topic.", "schema": schema(topic="One or two words")},
            {"name": "write_note", "needs": ["text"], "about": "Stores a finished note.", "schema": schema(text="The whole note")},
        ],
    }


class Tools:
    """What functions do here. Each run is written down, and safe, before it does anything."""

    def __init__(self, folder):
        self.folder, self.wait = folder, {"get_weather": 1.0}
        self.fd = os.open(os.path.join(folder, "ran.jsonl"), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)

    async def __call__(self, who, name, args):
        os.write(self.fd, json.dumps({"who": who, "name": name, "args": args}).encode() + b"\n")
        os.fsync(self.fd)
        v = json.loads(args)
        await asyncio.sleep(self.wait.get(name, 0.2))
        if name == "get_weather":
            return json.dumps({"city": v.get("city"), "temp_c": 11, "sky": "light rain"})
        if name == "look_up":
            return json.dumps({"fact": "Lighthouses used to burn whale oil, and a keeper trimmed the wick every four hours."})
        if name == "write_note":
            with open(os.path.join(self.folder, f"note-{who.replace('/', '-')}.txt"), "w") as f:
                f.write(str(v.get("text")))
            return '{"stored":true}'
        return '{"error":"no such function"}'


class Blobs(FileBlobs):
    def keep(self, raw):
        n = len(os.listdir(self.folder)) + 1
        with open(os.path.join(self.folder, str(n)), "xb") as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        return n


def policy(host, of, q, what, args):
    """The ready-made rule: nothing starts that the ledger has no room for. The ledger itself is asked again at the door."""
    worst = {"live session": host.net.budget.worst(more_sound=300, more_text=4000), "job": money.image_worst(1000), "model": money.text_worst(8000, TEXT_MOST)}.get(what, 0)
    if not host.net.ledger.room(worst):
        return False, 0, f"the budget has no room for {money.dollars(worst)}"
    return True, TEXT_MOST if what == "model" else 0, "within the budget"


class Stuck(Exception):
    pass


class Run:
    """One life of the program."""

    def __init__(self, a, folder, name, keep=KEEP, most_wait=45):
        self.a, self.folder, self.name, self.most_wait = a, folder, name, most_wait
        os.makedirs(folder, exist_ok=True)
        self.loop = asyncio.get_running_loop()
        self.rec = Recorder(os.path.join(folder, "recording.jsonl"), a.key.scrub)
        self.tools = Tools(folder)
        self.net = OpenAiNet(a.address, a.key, a.ledger, self.rec, money.LIVE_MODEL, MOST, keep, self.tools)
        self.store = FileStore(os.path.join(folder, "log.jsonl"), self.loop)
        self.heard = Heard(os.path.join(folder, "heard"))
        self.host = RealHost(bs.load(a.lib), config(name, keep), RealClock(self.loop), self.store, self.net, Blobs(folder), self.heard, policy)
        # A reply that began and was not written down has no number: the next one will have it.
        known = {v["reply"] for v in records(open(self.store.path, "rb"), "live", "ReplyBegan")}
        for n in [n for n in self.heard if n not in known]:
            self.heard[n] = 0
            del self.heard[n]
        self.net.host = self.host
        self.t0 = time.time()

    def start(self):
        self.host.start()
        self.loop.call_later(max(1, self.a.deadline - time.time() - (RUN_S - CLOSE_S)), self.net.stop, "time is up")
        return self

    async def until(self, what, test, most=None):
        end = time.time() + (most or self.most_wait)
        while not test():
            if self.net.fatal:
                raise Stuck(self.net.fatal)
            if time.time() > end:
                raise Stuck(f"waited in vain for {what}")
            await asyncio.sleep(0.02)

    async def ready(self):
        await self.until("the session", lambda: self.host.ready)

    def began(self):
        return [v["reply"] for v in self.host.all("ReplyBegan")]

    def over(self, reply):
        return self.host.all("ReplyHeard", reply=reply) and self.host.all("ReplyMade", reply=reply)

    def quiet(self):
        """Nothing is being said, made or asked for."""
        h = self.host
        return h.ready and all(self.over(r) for r in self.began()) and not h.queue and not self.net.budget.asks and not self.net.budget.unanswered and not self.net.budget.speaking

    async def calm(self, most=None):
        since = None

        def test():
            nonlocal since
            if not self.quiet():
                since = None
            elif since is None:
                since = time.time()
            return since is not None and time.time() - since > 1.2
        await self.until("quiet", test, most)

    async def speak(self, name):
        n = len(self.began())
        pcm = open(os.path.join(self.a.speech, name + ".pcm"), "rb").read()
        print(f"  {time.time() - self.t0:5.1f} s  person: {name}.pcm, {len(pcm) / 48000:.1f} s")
        if not await self.net.mic(pcm):
            raise Stuck(self.net.fatal or "the connection was lost while somebody spoke")
        return n

    async def reply(self, n, what="a reply"):
        """The first reply after the first `n`, when it is made and heard."""
        await self.until(what, lambda: len(self.began()) > n)
        r = self.began()[n]
        await self.until(f"the end of {what}", lambda: self.over(r), 60)
        made, heard = self.host.all("ReplyMade", reply=r)[0], self.host.all("ReplyHeard", reply=r)[0]
        print(f"  {time.time() - self.t0:5.1f} s  reply {r}: {made['how']}, {made['ms']} ms made, {heard['ms']} ms heard ({heard['why']}): {made['text'][:90]!r}")
        return r

    async def ask(self, text):
        """For what no speech file covers."""
        n = len(self.began())
        print(f"  {time.time() - self.t0:5.1f} s  text: {text[:80]!r}")
        self.host.feed(bs.SAY, 0, 1, 0, text)
        return n

    async def playing(self, n, ms):
        """Until so much of the reply after the first `n` was heard."""
        await self.until("a long reply", lambda: len(self.began()) > n and self.heard.get(self.began()[n], 0) >= ms)
        return self.began()[n]

    def called(self, name):
        return self.host.all("Called", name=name)

    async def finish(self):
        """Close, and wait for the last usage reports and for the log."""
        if not self.host.over:
            if not self.net.fatal:
                # Words of the person can come late, and their cost with them.
                end = time.time() + 5
                while time.time() < end and (self.net.budget.mic or any(h["items"] for h in self.net.budget.hears)):
                    self.net.budget.rest()
                    await asyncio.sleep(0.05)
            self.host.feed(bs.CLOSE)
            end = time.time() + 8
            while not self.host.over and time.time() < end:
                await asyncio.sleep(0.02)
        end = time.time() + 5
        while self.net.ws and time.time() < end:
            await asyncio.sleep(0.02)
        self.net.budget.gone()
        self.rec.note("the program ended by itself")


async def talk(r):
    await r.ready()
    await r.reply(await r.speak("hello"), "the answer")
    n = await r.speak("story")
    await r.playing(n, 4000)
    m = await r.speak("stop")
    await r.reply(n, "the story")
    await r.reply(m, "the answer to the interruption")
    await r.calm()
    cut = [v for v in r.host.all("ReplyHeard") if v["why"] == "person"]
    return [("a person cut a reply off", bool(cut)), ("the service was told where", check.sent(r.folder, "conversation.item.truncate") > 0)]


async def both(r, text, *names):
    """Ask for work, and once more if the model only talked about it."""
    for _ in range(2):
        missing = [x for x in names if not r.called(x)]
        if missing:
            await r.reply(await r.ask(text if len(missing) == len(names) else f"Please call {' and '.join(missing)} now, as I asked."), "the answer")
    for x in names:
        if not r.called(x):
            raise Stuck(f"the model never called {x}")


async def work(r):
    await r.ready()
    await both(r, "Two things at once, please: make a picture of a lighthouse at dusk, and have a note of two sentences written about lighthouse keepers. Then just say that both are under way.", "make_picture", "hand_over")
    await r.reply(await r.speak("hello"), "the answer, while work goes on")
    await r.until("both results", lambda: len(r.host.all("News")) >= 2, 120)
    await r.calm(60)
    how = [json.loads(v["text"]) for v in r.host.all("News")]
    for v in how:
        print("  news:", v["name"], v["how"], v["text"][:90] if v["text"] else f"files {v.get('files')}")
    files = [os.path.getsize(os.path.join(r.folder, "blobs", f)) for f in os.listdir(os.path.join(r.folder, "blobs"))]
    return [("the picture is there", any(v["name"] == "make_picture" and v["how"] == "done" for v in how) and bool(files)), ("the note is there", any(v["name"] == "hand_over" and v["how"] == "done" for v in how)),
            ("the service was given both", len(r.host.all("News")) == 2 and check.sent(r.folder, "conversation.item.create", "news: ") == 2)]


async def late(r):
    r.tools.wait["get_weather"] = 30
    r.net.hold = []
    await r.ready()
    n = await r.speak("weather")
    await r.reply(n, "the answer")
    if not r.called("get_weather"):
        raise Stuck("the model never called get_weather")
    await r.calm()
    await r.reply(await r.speak("hello"), "another turn")
    n = await r.speak("first")
    early = not r.host.all("Returned", call=r.called("get_weather")[0]["call"])
    await r.reply(n, "one more turn")
    n += 1  # The result can come, and be answered, while the last reply is still played.
    await r.until("the late result", lambda: r.host.all("Returned", call=r.called("get_weather")[0]["call"]))
    await r.reply(n, "what it says of the late result")
    # News in mid-reply. Its outcome is held back until a long reply has begun.
    await both(r, "Have a note of one sentence written about whales. Say only that it is under way.", "hand_over")
    await r.until("the second agent", lambda: r.net.hold, 60)
    n = await r.speak("story")
    await r.until("the story", lambda: len(r.began()) > n and r.heard.get(r.began()[n], 0) > 300)
    made = bool(r.host.all("ReplyMade", reply=r.began()[n]))
    hold, r.net.hold = r.net.hold, None
    [f() for f in hold]
    await r.until("the news", lambda: r.host.all("News"))
    cut = bool(r.host.all("ReplyHeard", reply=r.began()[n]))
    await r.playing(n, 4000)
    r.host.feed(bs.STOP_NOW)
    await r.reply(n + 1, "what it says of the news")
    await r.calm()
    return [("the result came after other turns", early), ("the news came while the service was making a reply", not made), ("the news did not cut the reply off", not cut)]


async def drop(r):
    r.tools.wait["get_weather"] = 3
    await r.ready()
    await r.reply(await r.speak("hello"), "the answer")
    n = await r.speak("story")
    # By then no further reply could start by itself, so only this one's cost stays unknown.
    await r.until("the story", lambda: len(r.began()) > n and r.heard.get(r.began()[n], 0) > 1000 and not r.net.budget.mic)
    making = not r.host.all("ReplyMade", reply=r.began()[n])
    r.net.lose()
    await r.reply(n, "the story, cut by the lost connection")
    await r.ready()
    await r.reply(await r.speak("first"), "what it remembers")
    # And again, just after a result was handed over.
    done = asyncio.Event()

    def sent(m):
        if m["type"] == "conversation.item.create" and m["item"]["type"] == "function_call_output":
            r.net.on_sent = None
            r.loop.call_soon(lambda: (r.net.lose(), done.set()))
    r.net.on_sent = sent
    n = await r.speak("weather")
    await r.reply(n, "the answer")
    if not r.called("get_weather"):
        raise Stuck("the model never called get_weather")
    n += 1
    await asyncio.wait_for(done.wait(), 20)
    await r.ready()
    await r.reply(n, "what it says of the result, after the second loss")
    await r.calm()
    return [("the first cut came in mid-reply", making), ("three sessions", len(r.host.all("Opened")) == 3), ("one result in the log", len(r.host.all("Returned")) == 1)]


async def kill_1(r):
    """Killed from outside. It never comes to its end."""
    r.tools.wait["look_up"] = 25
    await r.ready()
    await both(r, "Have a note of two sentences written about lighthouse keepers. Say only that it is under way.", "hand_over")
    await r.speak("story")
    await asyncio.sleep(60)
    raise Stuck("nobody killed it")


async def kill_2(r):
    await r.ready()
    await r.until("the note", lambda: r.host.all("News"), 60)
    await r.calm(60)
    await r.reply(await r.speak("first"), "what it remembers")
    await r.calm()
    v = json.loads(r.host.all("News")[0]["text"])
    print("  news:", v["name"], v["how"], v["text"][:90])
    return [("the note was finished after the restart", v["how"] == "done")]


def kill(a, folder):
    """The program is killed by another one, while it speaks and while the second agent works."""
    def start(part):
        args = [sys.executable, os.path.abspath(__file__), part, "--folder", folder, "--deadline", str(a.deadline), *a.again]
        return subprocess.Popen(args)
    p, log = start("kill-1"), os.path.join(folder, "log.jsonl")
    while p.poll() is None:
        time.sleep(0.05)
        try:
            lines = [x for x in open(log, "rb").read().split(b"\n")[:-1]]
            heard = dict(map(int, x.split()) for x in open(os.path.join(folder, "heard")) if x.endswith("\n"))
        except OSError:
            continue
        at = next((i for i, x in enumerate(lines) if b'"PersonBegan"' in x), len(lines))
        story = [v["reply"] for v in records(lines[at:], "live", "ReplyBegan")]
        if story and heard.get(story[-1], 0) > 3000:
            working = bool(records(lines, "turns", "Task")) and not records(lines, "turns", "Ended")
            p.send_signal(signal.SIGKILL)
            p.wait()
            print(f"  killed with SIGKILL, {heard[story[-1]]} ms into a reply, the second agent {'at work' if working else 'NOT at work'}", flush=True)
            code = start("kill-2").wait()
            if not working:
                print("  BAD   work ran when it was killed")
            return code or int(not working)
    return p.returncode or 1


def made_up(n, name):
    """A log of `n` entries, as the core itself would have written it."""
    out = [{"n": 1, "log": {"version": 1, "name": name}}]

    def add(what, **v):
        out.append({"n": len(out) + 1, "live": {what: v}})
    k = 0
    while len(out) < n:
        k += 1
        turn, reply = 2 * k, 2 * k + 1
        q = "By the way, my boat is called Marigold. What do you think of the name?" if k == 1 else f"And what happened on day {k} of the voyage, in short?"
        t = "It is a lovely name for a boat." if k == 1 else f"On day {k} the crew saw {k % 7 + 2} whales, mended a sail, and ate soup while the wind came from the {'north east south west'.split()[k % 4]}."
        for x in ((("PersonBegan", {"turn": turn})), ("PersonSaid", {"turn": turn, "text": q}), ("ReplyBegan", {"reply": reply, "continues": 0}), ("Used", {"reply": reply, "input": 0, "output": 0, "known": True}),
                  ("ReplyMade", {"reply": reply, "how": "completed", "ms": 5000, "text": t}), ("ReplyHeard", {"reply": reply, "ms": 5000, "why": "all", "exact": True, "text": t})):
            add(x[0], **x[1])
    return [json.dumps(x) for x in out[:n]]


async def history(a, folder):
    bad = 0
    for n in (100, 1000):
        part = os.path.join(folder, str(n))
        os.makedirs(part)
        lines = made_up(n, f"h{n}")
        with open(os.path.join(part, "log.jsonl"), "w") as f:
            f.writelines(x + "\n" for x in lines)
        words = sum(len(v.get("text", "")) + 12 for x in lines for v in json.loads(x).get("live", {}).values())
        keep = 60_000
        worst = money.reply_worst(0, words + 4000, 3500, MOST, keep)
        likely = (words // 4 + 800) * money.LIVE["text"] + 250 * money.LIVE["out_audio"]
        ok = a.ledger.room(worst)
        print(f"{n} entries, {words} characters to tell: about {money.dollars(likely)}, at most {money.dollars(worst)}: the guard says {'yes' if ok else 'no'}")
        if not ok:
            return 4

        async def one(r):
            t = time.time()
            await r.ready()
            told = time.time() - t
            k = await r.ask("What did I say my boat is called?")
            t = time.time()
            reply = await r.reply(k, "the answer")
            used = r.host.all("Used", reply=reply)[0]
            errors = r.host.all("Ignored")
            whole = used["input"] > words / 8
            said = r.host.all("ReplyMade", reply=reply)[0]["text"]
            print(f"  {n} entries: {'accepted' if not errors and whole else 'REFUSED or cut short'}; {told:.2f} s to open and tell it, {time.time() - t:.1f} s to the end of the answer; {used['input']} tokens in")
            return [("the service took all of the history", not errors and whole), ("it knew the name", "marigold" in said.lower())]
        bad |= await live(a, part, one, f"h{n}", keep=keep, entries=n)
    return bad


def told(text):
    """An error body in one line."""
    try:
        e = json.loads(text)["error"]
        return f"{e.get('code') or e.get('type')}: {e.get('message')}"[:150]
    except (ValueError, KeyError, TypeError, AttributeError):
        return repr(text[:100])


async def errors(a, folder):
    # A key that nobody has. It is made up here, so that it is never the real one.
    wrong = wire.Key("sk-made-up-" + "0" * 30 + "wxyz")
    part = os.path.join(folder, "wrong-key")
    os.makedirs(part)
    rec = Recorder(os.path.join(part, "recording.jsonl"), lambda t: wrong.scrub(a.key.scrub(t)))
    net = OpenAiNet(a.address, wrong, a.ledger, rec, money.LIVE_MODEL, MOST, KEEP, None)
    got = []
    try:
        ws = await wire.WebSocket.open(a.address, wrong, f"/realtime?model={money.LIVE_MODEL}")
        async for text in ws.messages():
            m = net.body(wrong.scrub(text))
            rec.add("wrong-key", "in", m)
            if m.get("type") == "error":
                got.append(f"connected, then {m['error'].get('code')}")
                ws.cut()
        got = got or [f"closed: {ws.code}"]
    except wire.Denied as e:
        rec.add("wrong-key", "in", net.body(e.text), status=e.status, headers=rec.headers(e.headers))
        got.append(f"{e.status} {((net.body(e.text) or {}).get('error') or {}).get('code') if isinstance(net.body(e.text), dict) else ''}")
    status, text = await net.paid("second agent", "/responses", json.dumps({"model": money.TEXT_MODEL, "input": "hello", "max_output_tokens": 16}), money.text_worst(100, 16), money.text_cost)
    print(f"  a wrong key: live {got[0]}; responses {status} {told(text)}")
    bad = show([("a wrong key is refused, live", "401" in got[0] or "key" in got[0]), ("a wrong key is refused, responses", status == 401)])

    async def rest(r):
        await r.ready()
        seen = []
        r.net.on_live = lambda m: seen.append(m["error"]) if m.get("type") == "error" else None
        r.net.raw('{"type":"session.update","event_id":"ask_bad","session":{"type":"realtime","no_such_field":1}}')
        await r.until("the error", lambda: seen)
        print(f"  a bad field, live: {seen[0].get('code')}: {seen[0].get('message', '')[:110]}")
        status, text = await r.net.paid("second agent", "/responses", json.dumps({"model": money.TEXT_MODEL, "input": "hello", "max_output_tokens": 16, "no_such_field": 1}), money.text_worst(100, 16), money.text_cost)
        print(f"  a bad field, responses: {status} {told(text)}")
        n = await r.ask("Count slowly from one to twenty, in words.")
        await r.until("a reply", lambda: len(r.began()) > n)
        r.net.raw('{"type":"response.create","event_id":"ask_second"}')
        await r.until("the error", lambda: len(seen) > 1)
        print(f"  a reply asked for while one runs: {seen[1].get('code')}")
        await r.reply(n, "the reply that ran")
        await r.calm()
        return [("a bad field is refused, live", bool(seen)), ("a bad field is refused, responses", status == 400), ("a second reply is refused", seen[1].get("code") == "conversation_already_has_active_response"),
                ("the first reply was not harmed", r.host.all("ReplyMade")[0]["how"] in ("completed", "incomplete: max_output_tokens"))]
    return bad | await live(a, os.path.join(folder, "rest"), rest, "errors")


def show(found):
    for name, good, *more in found:
        print(f"  {'ok   ' if good else 'BAD  '} {name}{': ' + str(more[0]) if more and more[0] else ''}")
    return int(not all(x[1] for x in found))


async def live(a, folder, scene, name, last=True, **more):
    entries = more.pop("entries", 0)
    r = Run(a, folder, name, **more).start()
    found, stuck = [], ""
    try:
        found = await scene(r)
    except (Stuck, TimeoutError) as e:
        stuck = str(e) or "waited in vain"
    await r.finish()
    bad = show(found)
    if stuck:
        print(f"  STOPPED: {stuck}")
    bad |= show(check.compare(folder, a.ledger, made_up=entries))
    if r.host.wrong:
        bad |= show([("the host kept its own rules", False, r.host.wrong)])
    return 4 if "the guard refused" in stuck or "budget" in r.host.ended else 5 if r.net.fatal else 1 if stuck else bad


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("scene", choices=[*SCENES, "ledger", "check", "kill-1", "kill-2"])
    p.add_argument("target", nargs="?")
    for x in ("--key-file", "--speech", "--out", "--ledger", "--base", "--ca-file", "--folder"):
        p.add_argument(x)
    p.add_argument("--lib", default=os.path.join(HERE, "libembed.so"))
    p.add_argument("--deadline", type=float)
    p.add_argument("--cap", type=float, default=4.0, help="dollars; it can only be lowered")
    a = p.parse_args()
    if a.scene == "check":
        return show(check.compare(a.target, None, made_up=check.prefix(a.target)))
    if not a.ledger:
        p.error("--ledger is needed")
    if a.scene == "ledger":
        if os.path.exists(a.ledger):
            old = money.Ledger(a.ledger)
            print(f"ledger: spent {money.dollars(old.spent)}, set aside {money.dollars(old.held)}, limit {money.dollars(money.CAP)}")
        else:
            money.Ledger.create(a.ledger)
            print("ledger: made, nothing spent")
        return 0
    for x in ("key_file", "speech"):
        if not getattr(a, x):
            p.error(f"--{x.replace('_', '-')} is needed")
    a.address = wire.Address(a.base, a.ca_file)
    a.key = wire.Key.read(a.key_file)
    a.deadline = a.deadline or time.time() + RUN_S
    a.again = [v for x in ("key_file", "speech", "ledger", "base", "ca_file", "lib", "cap") if getattr(a, x) is not None for v in (f"--{x.replace('_', '-')}", str(getattr(a, x)))]
    def too_long():
        print("  STOPPED: 4 minutes are over", flush=True)
        os._exit(3)
    t = threading.Timer(max(0.1, a.deadline - time.time()), too_long)
    t.daemon = True
    t.start()
    folder = a.folder
    if not folder:
        if not a.out:
            p.error("--out is needed")
        k = 1
        while os.path.exists(folder := os.path.join(a.out, f"{a.scene}-{k}")):
            k += 1
        os.makedirs(folder)
        print(f"{a.scene}: to {folder}", flush=True)
    try:
        a.ledger = money.Ledger(a.ledger, round(a.cap * money.NANO), os.path.basename(folder))
    except money.BadLedger as e:
        print("the guard refused:", e)
        return 4
    if a.scene == "kill":
        code = kill(a, folder)
    elif a.scene in ("history", "errors"):
        code = asyncio.run(globals()[a.scene](a, folder))
    else:
        code = asyncio.run(live(a, folder, globals()[a.scene.replace("-", "_")], "real"))
    with a.ledger:
        pass
    if a.scene[:5] != "kill-":
        print(f"{a.scene}: {'GOOD' if code == 0 else 'NOT GOOD'}, {time.time() - a.deadline + RUN_S:.0f} s; cost {money.dollars(a.ledger.by.get(a.ledger.tag, 0))}, set aside and never reported {money.dollars(a.ledger.left())}; "
              f"all runs: spent {money.dollars(a.ledger.spent)} and set aside {money.dollars(a.ledger.held)} of {money.dollars(a.ledger.cap)}")
    return code


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    os._exit(code)
