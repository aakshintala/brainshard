"""Throwaway: the host's side of a real service: sockets, the guard at every door, and the recording.

Every byte that can cost money leaves through `send`, `mic` or `paid`, and each of them asks the ledger first."""
import asyncio
import base64
import json
import os
import sys

sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "fake")]
import money
import wire
from joined import Host, bs

CHUNK_MS = 100
MIC_SLOTS = 2
QUIET_MS = 2000
MANY = 5  # Connections in a row that fail before it gives up.


class LiveBudget:
    """Money for replies that the service starts by itself.

    A reply can start only from a request of ours or from sound of ours. So before either leaves, a slot is set aside for
    each reply it could start, each big enough for the dearest reply possible. A reply takes a slot when it begins, and its
    usage report settles it. While somebody speaks there are two free ones: a pause in a sentence can end a turn."""

    def __init__(self, ledger, most, keep, now):
        self.ledger, self.most, self.keep, self.now = ledger, most, keep, now
        self.free, self.running, self.over = [], {}, False
        self.hears, self.hear_of = [], {}
        self.fresh(0)

    def fresh(self, _=0):
        self.sound, self.text, self.setup = 0, 0, 0
        self.asks = self.unanswered = 0
        self.speaking, self.mic, self.mic_end = False, False, None

    def worst(self, more_sound=0, more_text=0):
        # A reply under way will be reread too, with all it may yet say.
        sound = self.sound + more_sound + len(self.running) * self.most
        return money.reply_worst(sound, self.text + more_text, self.setup, self.most, self.keep)

    def need(self):
        return self.asks + (MIC_SLOTS if self.mic else 0)

    def fit(self, need, **more):
        """At least so many free slots, each big enough. Or Refused, and then nothing may leave."""
        nano = self.worst(**more)
        for x in self.free:
            self.ledger.lift(x, nano, "a live reply with more to reread")
        while len(self.free) < need:
            self.free.append(self.ledger.reserve("live reply", nano))

    def trim(self):
        while len(self.free) > self.need():
            self.ledger.release(self.free.pop(), "no reply can start now")

    # What we send.
    def set_up(self, size):
        self.setup = size

    def add_text(self, size):
        self.fit(self.need(), more_text=size)
        self.text += size

    def ask(self):
        self.fit(self.need() + 1)
        self.asks += 1

    def speak(self, ms):
        """Before the first piece of it leaves. All of it is counted now, so nothing has to be added on the way."""
        tokens = ms // 100 + 20
        mic, self.mic = self.mic, True
        try:
            self.fit(self.need(), more_sound=tokens)
            self.hears.append({"id": self.ledger.reserve("transcription", money.hear_worst(ms)), "items": set(), "nano": 0, "done": False})
        except money.Refused:
            self.mic = mic
            self.trim()
            raise
        self.sound += tokens
        self.mic_end = None

    def spoken(self):
        self.mic_end = self.now()

    def rest(self):
        """Called now and then. When all that was said has had its answer, no reply can start by itself."""
        if self.mic and self.mic_end is not None and self.now() - self.mic_end > QUIET_MS and not self.speaking and not self.unanswered:
            self.mic = False
            if self.hears:
                self.hears[-1]["done"] = True
                self.hear_settle(self.hears[-1])
            self.trim()

    # What we hear.
    def event(self, m):
        """Returns True when a reply runs, and there is no money for it or for one that could follow."""
        kind = m.get("type")
        if kind == "response.created":
            r = (m.get("response") or {}).get("id")
            # A turn of the person's that waits for its answer comes first. Were it our request instead, a slot too many stays.
            if self.unanswered:
                self.unanswered = 0
            else:
                self.asks = max(0, self.asks - 1)
            loose = not self.free
            self.running[r] = self.ledger.reserve("live reply nobody expected", self.worst(), force=True) if loose else self.free.pop(0)
            if not loose:
                try:
                    self.fit(self.need())
                except money.Refused:
                    return True
            self.trim()
            return loose
        if kind == "response.done":
            r = m.get("response") or {}
            x, u = self.running.pop(r.get("id"), None), r.get("usage")
            self.sound += money.n_of(u, "output_tokens") if u else self.most
            # Without a report the money stays set aside.
            if x and isinstance(u, dict) and "output_tokens" in u:
                self.ledger.settle(x, money.reply_cost(u), what="live reply")
        elif kind == "input_audio_buffer.speech_started":
            self.speaking = True
        elif kind == "input_audio_buffer.speech_stopped":
            self.speaking = False
        elif kind == "input_audio_buffer.committed":
            self.unanswered += 1
            if self.hears:
                self.hears[-1]["items"].add(m.get("item_id"))
                self.hear_of[m.get("item_id")] = self.hears[-1]
        elif kind == "conversation.item.input_audio_transcription.completed":
            h, u = self.hear_of.get(m.get("item_id")), m.get("usage") or {}
            s = u.get("seconds")
            if h and u.get("type") == "duration" and isinstance(s, (int, float)) and s >= 0:
                h["nano"] += int(s * money.HEAR_SECOND + 1)
                h["items"].discard(m.get("item_id"))
                h["any"] = True
                self.hear_settle(h)
        elif kind == "error":
            e = m.get("error") or {}
            # Our request started nothing, and the service says so.
            if e.get("code") == "conversation_already_has_active_response" or str(e.get("event_id") or "").startswith("ask_"):
                self.asks = max(0, self.asks - 1)
                self.trim()
        return False

    def hear_settle(self, h):
        if h["done"] and not h["items"] and h.get("any") and h["id"]:
            self.ledger.settle(h["id"], h["nano"], what="transcription")
            h["id"] = None

    def gone(self):
        """The connection is over. What may still have started there stays set aside."""
        for h in self.hears:
            h["done"] = True
            self.hear_settle(h)
        self.trim()
        self.free, self.running, self.hears, self.hear_of = [], {}, [], {}
        self.fresh()


class OpenAiNet:
    def __init__(self, address, key, ledger, recorder, model, most, keep, tools):
        self.address, self.key, self.ledger, self.rec, self.model_name, self.most = address, key, ledger, recorder, model, most
        self.tools, self.host, self.conn, self.ws, self.gone, self.tasks = tools, None, 0, None, set(), set()
        self.loop = asyncio.get_running_loop()
        self.budget = LiveBudget(ledger, most, keep, lambda: self.loop.time() * 1000)
        self.fails, self.fatal, self.letter, self.reqs = 0, "", "", 0
        self.on_sent = self.on_live = None  # For scenes: told of each message after it was sent or heard.
        self.hold = None  # While this is a list, the second agent's answers wait in it.
        self.retry_ms = 0

    def go(self, work):
        t = asyncio.create_task(work)
        self.tasks.add(t)
        t.add_done_callback(self.ended)

    def ended(self, t):
        self.tasks.discard(t)
        if not t.cancelled() and t.exception():
            e = t.exception()
            self.stop(f"a fault of the host's own: {type(e).__name__}: {self.key.scrub(str(e))[:200]}")

    def stop(self, why):
        """Refuse to go on. What was sent is paid for; nothing more is sent."""
        if not self.fatal:
            self.fatal = why
            self.rec.note(f"stopped: {why}")
            if self.host and not self.host.over:
                self.loop.call_soon(self.host.feed, bs.CLOSE)

    # The live connection.
    def connect(self, conn):
        self.conn = conn
        self.go(self.link(conn))

    async def link(self, conn):
        letter = f"{self.rec.life}-{conn}"
        try:
            ws = await wire.WebSocket.open(self.address, self.key, f"/realtime?model={self.model_name}")
        except wire.Denied as e:
            self.rec.add(letter, "in", self.body(e.text), status=e.status, headers=self.rec.headers(e.headers))
            if e.status in (400, 401, 403, 404):
                code = (self.body(e.text).get("error") or {}).get("code") if isinstance(self.body(e.text), dict) else None
                self.stop(f"the service refused the connection: {e.status} {code or ''}".strip())
            return self.failed(conn)
        except wire.NotSent as e:
            self.rec.note(str(e))
            return self.failed(conn)
        if conn != self.conn:
            return ws.cut()
        self.ws, self.letter = ws, letter
        self.rec.add(letter, "open", None)
        self.go(self.alive(ws))
        self.host.connected(conn)
        async for text in ws.messages():
            # Also while it is being closed: a last usage report still counts.
            if ws is self.ws:
                self.heard(conn, letter, text)
        self.rec.add(letter, "close", {"code": ws.code, "why": self.key.scrub(ws.why)})
        if ws is self.ws:
            self.budget.gone()
            self.ws = None
        if conn == self.conn:
            if ws.code in (3000, 3003, 4001):  # Seen in the wild for a bad key. The documentation names none.
                self.stop(f"the service closed the connection: {ws.code}")
            self.failed(conn)

    def failed(self, conn):
        if conn == self.conn:
            self.conn = 0
            self.fails += 1
            if self.fails >= MANY:
                self.stop("the service cannot be reached")
            self.host.dropped(conn)

    async def alive(self, ws):
        """A connection on which nothing comes back is dead, even if nobody said so. TCP alone can take many minutes."""
        while not ws.ended:
            await asyncio.sleep(0.5)
            if ws is self.ws:
                self.budget.rest()
            quiet = self.loop.time() - ws.heard_at
            if quiet > 8 and not getattr(ws, "asked_at", 0) > ws.heard_at:
                ws.ping()
                ws.asked_at = self.loop.time()
            if quiet > 25:
                self.rec.note("nothing came for 25 s, so the connection is taken to be dead")
                return ws.cut()

    @staticmethod
    def body(text):
        try:
            return json.loads(text)
        except ValueError:
            return text[:2000]

    def heard(self, conn, letter, text):
        m = self.body(text)
        if isinstance(m, dict):
            kind = m.get("type")
            if kind == "response.output_audio.delta" and isinstance(m.get("delta"), str):
                # Sound goes to the speaker and not to the core. Here nobody listens, so only its length is kept.
                d = m["delta"]
                m["delta"] = {"audio_bytes": len(d) * 3 // 4 - d[-2:].count("=")}
                text = json.dumps(m)
            elif kind == "error" or kind == "response.done" or kind.endswith(".failed") if isinstance(kind, str) else False:
                text = self.key.scrub(text)
                m = json.loads(text)
            if kind == "session.updated":
                self.fails = 0
            self.rec.add(letter, "in", m)
            if self.budget.event(m):
                # It runs already, and there is no money for it or for what may follow.
                self.ws.send('{"type":"response.cancel"}')
                self.stop("the guard refused: there is no money for this reply, or for one that could follow it")
        else:
            self.rec.add(letter, "in", m)
        self.host.message(conn, text)
        if self.on_live and isinstance(m, dict):
            self.on_live(m)

    def lose(self):
        """The connection is cut from our side, without a word, as by a pulled cable."""
        conn, self.conn, ws = self.conn, 0, self.ws
        if ws:
            self.rec.note("the connection is cut")
            self.budget.gone()
            self.ws = None
            ws.cut()
        if conn:
            self.host.dropped(conn)

    def hangup(self, conn):
        if conn == self.conn:
            self.conn = 0
            if self.ws:
                self.go(self.ws.close())

    def raw(self, text):
        """Past the core. Everything live goes out here."""
        m = json.loads(text)
        kind = m["type"]
        try:
            if self.fatal:
                return False
            if kind == "session.update":
                self.budget.set_up(len(text.encode()))
            elif kind == "conversation.item.create":
                self.budget.add_text(len(text.encode()))
            elif kind == "response.create":
                self.budget.ask()
        except money.Refused as e:
            self.stop(f"the guard refused: {e}")
            return False
        self.rec.add(self.letter, "out", m)
        self.ws.send(text)
        if self.on_sent:
            self.on_sent(m)
        return True

    def send(self, conn, text):
        if conn == self.conn and self.ws:
            self.raw(text)

    async def mic(self, pcm):
        """A person speaks: 24 kHz, 16 bits, one channel, at the speed of speech. Then silence, or the service waits for more."""
        size = CHUNK_MS * 48
        pcm = pcm + bytes(1000 * 48)
        pcm += bytes(-len(pcm) % size)
        ws = self.ws
        if not ws or self.fatal:
            return False
        try:
            self.budget.speak(len(pcm) // 48)
        except money.Refused as e:
            self.stop(f"the guard refused: {e}")
            return False
        start = self.loop.time()
        for i in range(0, len(pcm), size):
            await asyncio.sleep(max(0, start + i / 48000 - self.loop.time()))
            if ws is not self.ws or self.fatal:
                return False
            # Each reply that has begun took a slot. Nothing more is said until it was replaced.
            if len(self.budget.free) < MIC_SLOTS:
                self.stop("the guard refused: no money for a reply that this could start")
                return False
            piece = pcm[i:i + size]
            self.rec.add(self.letter, "out", {"type": "input_audio_buffer.append", "audio": {"audio_bytes": len(piece)}})
            ws.send('{"type":"input_audio_buffer.append","audio":"' + base64.b64encode(piece).decode() + '"}')
        self.budget.spoken()
        return True

    # One request, one answer.
    async def paid(self, what, path, body, worst, cost):
        """Status and text, or (0, whether it was sent). `worst` is set aside before it leaves."""
        if self.fatal:
            return 0, False
        try:
            x = self.ledger.reserve(what, worst)
        except money.Refused as e:
            self.stop(f"the guard refused: {e}")
            return 0, False
        self.reqs += 1
        letter = f"{self.rec.life}-http{self.reqs}"
        self.rec.add(letter, "out", self.body(body), http=f"POST {path}")
        try:
            status, headers, text = await wire.post(self.address, self.key, path, body.encode())
        except wire.NotSent as e:
            self.ledger.release(x, "never sent")
            self.rec.note(f"{letter}: {e}")
            return 0, False
        except wire.Lost as e:
            self.rec.note(f"{letter}: no answer: {e}. What it cost is not known")
            return 0, True
        v = self.body(text)
        self.rec.add(letter, "in", v, status=status, headers=self.rec.headers(headers))
        u = v.get("usage") if isinstance(v, dict) else None
        if isinstance(u, dict) and "output_tokens" in u:
            self.ledger.settle(x, cost(u), what=what)
        after = headers.get("retry-after-ms") or headers.get("retry-after", "")
        self.retry_ms = min(30_000, int(after) * (1 if "retry-after-ms" in headers else 1000)) if after.isdigit() else 0
        return status, text

    def abort(self, of, req):
        self.gone.add((of, req))

    def http(self, of, req, verb, url, body, done):
        async def work():
            b = body.encode()
            status, text = await self.paid("picture", "/" + url, body, money.image_worst(len(b)), money.image_cost)
            if (of, req) not in self.gone:
                done(status, text)
        self.go(work())

    def model(self, of, ask, body, done):
        async def work():
            most = json.loads(body).get("max_output_tokens", 0)
            status, text = await self.paid("second agent", "/responses", body, money.text_worst(len(body.encode()), most), money.text_cost)
            if (of, ask) in self.gone:
                return
            if self.hold is not None and status == 200 and '"function_call"' not in text:
                self.hold.append(lambda: done(status, text))
            else:
                done(status, text)
        self.go(work())

    def function(self, of, call, name, args, done):
        async def work():
            done(await self.tools(f"{of}/{call}", name, args))
        self.go(work())


class RealHost(Host):
    """`joined.Host`, with what a real service needs differently. The core's side of it is the same."""

    def __init__(self, *a, **k):
        self.seen = []
        super().__init__(*a, **k)

    def on_save(self, n, line):
        e = json.loads(line)
        for kind in ("live", "one", "turns"):
            if kind in e:
                r = e[kind]
                name, v = (r, {}) if isinstance(r, str) else next(iter(r.items()))
                self.seen.append((n, e.get("of", 0), kind, name, v))
        super().on_save(n, line)

    def all(self, entry, /, kind="live", **want):
        return [v for _, _, k, x, v in self.seen if k == kind and x == entry and all(v.get(a) == b for a, b in want.items())]

    def on_http(self, of, req, verb, url, body, take):
        def back(status, text):
            if status == 0:
                return self.feed(bs.JOB_BROKE, of, req, int(text))
            # The picture is stored before the core hears of it, and the core gets its number.
            try:
                v = at = json.loads(text)
                *path, last = [int(k) if k.isdigit() else k for k in take.split(".")]
                for k in path:
                    at = at[k]
                at[last] = {"blob": self.blobs.keep(base64.b64decode(at[last], validate=True)), "bytes": len(at[last]) * 3 // 4}
                text = json.dumps(v)
            except (ValueError, KeyError, TypeError, IndexError):
                pass
            self.feed(bs.JOB_REPLY, of, req, status, text)
        self.net.http(of, req, verb, url, body, back)

    def on_model(self, of, ask, body):
        def back(status, text):
            if status == 0:
                return self.feed(bs.MODEL_BROKE, of, ask, int(text))
            self.feed(bs.MODEL_REPLY, of, ask, status, text)
        self.net.model(of, ask, body, back)

    def on_agent_wait(self, of, i, ms):
        # The service may have said how long to wait. The core does not know, and need not.
        self.later(max(ms, self.net.retry_ms), self.feed, bs.AGENT_WOKE, of, i)
