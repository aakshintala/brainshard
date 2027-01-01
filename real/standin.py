"""Throwaway: a stand-in for OpenAI on this machine: the same HTTP and WebSocket, made-up words, silence for sound.

Shapes and order follow the documentation and the recordings of 2027-01-01. It shares no code with the client.
It refuses what the documentation does not allow. Prints its port. `--records` gets what it was asked and what it took.
--quirk takes a list: no-usage, bad-key-after-open, busy-once, unusual-frames."""
import argparse
import array
import asyncio
import base64
import hashlib
import json
import math
import os
import random
import ssl
import struct
import time

SAID = {300: "Hi there, what is the capital of France?", 400: "Please tell me a long story about a lighthouse keeper and a whale.", 500: "Stop, please. That is enough.",
        600: "What is the weather in Paris?", 700: "What was the first thing I asked you?"}
STORY = "At the edge of a weather-beaten island there stood a lighthouse, and its keeper lived alone with the wind, a kettle and a journal. One night a whale came into the bay and sang, and the lamp went out. " * 12
SPEED = 6  # Times as fast as real time, as recorded.
ACCOUNT = {"openai-organization": "org-standin0000000001", "openai-project": "proj_standin0000000001", "openai-version": "2020-10-01"}


class Bad(Exception):
    def __init__(self, message, code=None, param=None, status=400, kind="invalid_request_error"):
        self.status, self.body = status, {"type": kind, "code": code, "message": message, "param": param}


def only(v, allowed, where=""):
    for k in v:
        if k not in allowed.split():
            raise Bad(f"Unknown parameter: '{where}{k}'.", "unknown_parameter", where + k)


def new_id(kind):
    return f"{kind}_{random.randrange(10**11, 10**12)}{os.urandom(6).hex()}"


class Out:
    """Frames as a server sends them, without a mask."""

    def __init__(self, writer, odd):
        self.w, self.odd, self.n = writer, odd, 0

    def frame(self, op, data, fin=True):
        n = len(data)
        head = struct.pack("!BB", (128 if fin else 0) | op, n) if n < 126 else struct.pack("!BBH", (128 if fin else 0) | op, 126, n) if n < 65536 else struct.pack("!BBQ", (128 if fin else 0) | op, 127, n)
        if not self.w.is_closing():
            self.w.write(head + data)

    def text(self, v):
        d = json.dumps(v).encode()
        self.n += 1
        if self.odd and self.n % 3 == 0:
            # In pieces, with a ping between two of them. Every client has to bear this.
            a, b = len(d) // 3, 2 * len(d) // 3
            self.frame(1, d[:a], False)
            self.frame(9, b"ping")
            self.frame(0, d[a:b], False)
            self.frame(0, d[b:])
        else:
            self.frame(1, d)


class Live:
    def __init__(self, out, server):
        self.out, self.server, self.items, self.active, self.done = out, server, [], None, False
        self.setup, self.sound, self.silent, self.speech, self.item, self.total = {}, [], 0, False, None, 0
        self.seen, self.tasks, self.cached = 0, set(), 0
        self.send("session.created", session={"type": "realtime", "object": "realtime.session", "id": new_id("sess"), "model": "gpt-realtime-2.1", "expires_at": int(time.time()) + 3600})

    def send(self, kind, **v):
        if not self.done:
            self.out.text({"type": kind, "event_id": new_id("event"), **v})

    def go(self, work):
        t = asyncio.create_task(work)
        self.tasks.add(t)
        t.add_done_callback(self.tasks.discard)

    def close(self):
        self.done = True
        for t in self.tasks:
            t.cancel()

    def take(self, m):
        try:
            if not isinstance(m, dict) or not isinstance(m.get("type"), str):
                raise Bad("The 'type' field is missing.", "invalid_event")
            f = getattr(self, "on_" + m["type"].replace(".", "_"), None)
            if not f:
                raise Bad(f"Invalid value: '{m['type']}'.", "invalid_value", "type")
            if m["type"] != "session.update" and not self.setup:
                raise Bad("the stand-in wants session.update first", "not_set_up")
            f(m)
        except Bad as e:
            self.send("error", error=e.body | {"event_id": m.get("event_id") if isinstance(m, dict) else None})

    def on_session_update(self, m):
        only(m, "type event_id session")
        s = m["session"]
        only(s, "type instructions output_modalities max_output_tokens tools tool_choice audio reasoning truncation model parallel_tool_calls", "session.")
        if s.get("type") != "realtime":
            raise Bad("Missing required parameter: 'session.type'.", "missing_required_parameter", "session.type")
        a = s.get("audio", {})
        only(a, "input output", "session.audio.")
        only(a.get("input", {}), "format turn_detection transcription noise_reduction", "session.audio.input.")
        only(a.get("output", {}), "format voice speed", "session.audio.output.")
        for side in a.values():
            if side.get("format", {"type": "audio/pcm", "rate": 24000}) != {"type": "audio/pcm", "rate": 24000}:
                raise Bad("Invalid value for format.", "invalid_value", "session.audio.format")
        for t in s.get("tools", ()):
            only(t, "type name description parameters", "session.tools.")
            if t["type"] != "function" or t["parameters"].get("type") != "object":
                raise Bad("Invalid tool.", "invalid_value", "session.tools")
        most = s.get("max_output_tokens", "inf")
        if most != "inf" and not (isinstance(most, int) and 1 <= most <= 4096):
            raise Bad("Invalid max_output_tokens.", "invalid_value", "session.max_output_tokens")
        self.setup |= s
        self.send("session.updated", session=self.setup | {"id": new_id("sess"), "object": "realtime.session"})

    def on_input_audio_buffer_append(self, m):
        only(m, "type event_id audio")
        pcm = array.array("h", base64.b64decode(m["audio"], validate=True))
        for i in range(0, len(pcm), 480):  # 20 ms
            p = pcm[i:i + 480]
            self.total += len(p) / 24
            loud = max(map(abs, p)) > 1000
            if loud and not self.speech:
                self.speech, self.sound, self.item = True, [], new_id("item")
                self.send("input_audio_buffer.speech_started", audio_start_ms=max(0, int(self.total) - 300), item_id=self.item)
                if self.active:
                    self.cancel("turn_detected")
            if self.speech:
                self.sound.append(p)
                self.silent = 0 if loud else self.silent + len(p) / 24
                if self.silent >= self.setup["audio"]["input"]["turn_detection"]["silence_duration_ms"]:
                    self.turn()

    def turn(self):
        self.speech = False
        item, ms = self.item, sum(map(len, self.sound)) / 24
        whole = array.array("h")
        for p in self.sound:
            whole.extend(p)
        loud = [x for x in whole if abs(x) > 300]
        flips = sum((a < 0) != (b < 0) for a, b in zip(loud, loud[1:]))
        hz = flips / 2 / max(0.001, (ms - self.silent) / 1000)
        text = SAID[min(SAID, key=lambda f: abs(f - hz))]
        self.silent = 0
        self.send("input_audio_buffer.speech_stopped", audio_end_ms=int(self.total), item_id=item)
        self.send("input_audio_buffer.committed", previous_item_id=None, item_id=item)
        v = {"id": item, "type": "message", "status": "completed", "role": "user", "content": [{"type": "input_audio", "transcript": None}]}
        self.send("conversation.item.added", previous_item_id=None, item=v)
        self.send("conversation.item.done", previous_item_id=None, item=v)
        self.items.append({"id": item, "who": "user", "text": text, "sound": math.ceil(ms / 100), "new": True})
        self.go(self.transcribe(item, text, ms))
        self.go(self.reply())

    async def transcribe(self, item, text, ms):
        if not self.setup["audio"]["input"].get("transcription"):
            return
        await asyncio.sleep(0.3)
        self.send("conversation.item.input_audio_transcription.delta", item_id=item, content_index=0, delta=text[:9])
        self.send("conversation.item.input_audio_transcription.delta", item_id=item, content_index=0, delta=text[9:])
        u = {"type": "duration", "seconds": math.ceil(ms / 1000)}
        self.server.took("transcription", u)
        self.send("conversation.item.input_audio_transcription.completed", item_id=item, content_index=0, transcript=text, **({} if "no-usage" in self.server.quirks else {"usage": u}))

    def on_conversation_item_create(self, m):
        only(m, "type event_id previous_item_id item")
        i = m["item"]
        x = new_id("item")
        if i["type"] == "function_call_output":
            only(i, "type id object call_id output status", "item.")
            if not any(c.get("call") == i["call_id"] for c in self.items):
                raise Bad(f"Tool call ID '{i['call_id']}' not found in conversation.", "invalid_tool_call_id", "item.call_id")
            self.items.append({"id": x, "who": "result", "text": i["output"], "new": True})
        elif i["type"] == "message":
            only(i, "type id object role content status", "item.")
            for c in i["content"]:
                if c["type"] != ("output_text" if i["role"] == "assistant" else "input_text"):
                    raise Bad("Invalid content type.", "invalid_value", "item.content")
            self.items.append({"id": x, "who": i["role"], "text": "".join(c["text"] for c in i["content"]), "new": True})
        else:
            raise Bad("Invalid item.", "invalid_value", "item.type")
        self.send("conversation.item.added", previous_item_id=None, item={**i, "id": x, "status": "completed"})
        self.send("conversation.item.done", previous_item_id=None, item={**i, "id": x, "status": "completed"})

    def on_conversation_item_truncate(self, m):
        only(m, "type event_id item_id content_index audio_end_ms")
        i = next((i for i in self.items if i["id"] == m["item_id"]), None)
        if not i:
            raise Bad(f"Item with item_id not found: {m['item_id']}", "item_truncate_invalid_item_id", "item_id")
        if m["audio_end_ms"] > i["ms"]:
            raise Bad(f"Audio content of {i['ms']}ms is already shorter than {m['audio_end_ms']}ms", "invalid_value")
        i["sound"], i["text"] = m["audio_end_ms"] // 50, ""

        async def later():
            await asyncio.sleep(random.choice((0.02, 0.5)))  # Before the end of the reply, or after it.
            self.send("conversation.item.truncated", item_id=m["item_id"], content_index=0, audio_end_ms=m["audio_end_ms"])
        self.go(later())

    def on_response_create(self, m):
        only(m, "type event_id response")
        if self.active:
            raise Bad(f"Conversation already has an active response in progress: {self.active['id']}. Wait until the response is finished before creating a new one.", "conversation_already_has_active_response")
        self.go(self.reply())

    def on_response_cancel(self, m):
        if not self.active:
            raise Bad("Cancellation failed: no active response found", "response_cancel_not_active")
        self.cancel("client_cancelled")

    def cancel(self, why):
        self.active["stop"] = self.active["stop"] or why

    def plan(self):
        """What to say, in parts, and what to call."""
        new = [i for i in self.items if i["new"]]
        for i in self.items:
            i["new"] = False
        text = " ".join(i["text"] for i in new if i["who"] == "user")
        everything = "\n".join(i["text"] for i in self.items)
        news = [i["text"] for i in new if i["who"] == "result" and "started" not in i["text"] or i["text"].startswith("news: ") or i["who"] == "system" and i["text"].split("\n")[-1].startswith("result (done): {\"city")]
        if "boat" in text:
            return ["Your boat is called Marigold." if "Marigold" in everything else "You have not told me that."], []
        if "Two things" in text or "Please call" in text or "Have a note" in text:
            calls = []
            if "picture" in text:
                calls.append(("make_picture", {"text": "a lighthouse at dusk"}))
            if "note" in text or "hand_over" in text:
                calls.append(("hand_over", {"text": text[:200]}))
            return ["I will see to it now."], calls
        if "Count" in text:
            return ["One, two, three, four, five, six, seven, eight, nine, ten, eleven, twelve, thirteen, fourteen, fifteen."], []
        if "story" in text:
            return ["Alright, let us settle in for a tale by the sea. ", STORY], []
        if "weather" in text:
            return ["Let me look that up. "], [("get_weather", {"city": "Paris"})]
        if "first thing" in text:
            first = next((i["text"] for i in self.items if i["who"] == "user" and i["text"] != text), "nothing")
            for l in everything.split("\n"):
                if l.startswith("person: "):
                    first = l[8:]
                    break
            return [f"First you asked me this: {first}"], []
        if news:
            return [f"Here is some news. {' And '.join(n[:150] for n in news)}"], []
        if "capital" in text:
            return ["The capital of France is Paris, and the Eiffel Tower is a fine thing to see there."], []
        if "Stop" in text:
            return ["Of course. I will stop there."], []
        return ["Both are under way."], []

    async def reply(self):
        if self.active:
            # A turn ended while the reply before it was still being wound up.
            while self.active:
                await asyncio.sleep(0.01)
        r = self.active = {"id": new_id("resp"), "stop": ""}
        base = {"object": "realtime.response", "id": r["id"], "output": [], "conversation_id": "conv_standin0001", "output_modalities": ["audio"], "max_output_tokens": self.setup.get("max_output_tokens", "inf"), "metadata": None}
        self.send("response.created", response={**base, "status": "in_progress", "status_details": None, "usage": None})
        words = sum(len(i["text"]) // 4 + 4 for i in self.items if not i.get("sound")) + len(json.dumps(self.setup)) // 5 + 250
        heard = sum(i.get("sound", 0) for i in self.items)
        parts, calls = self.plan()
        most = self.setup.get("max_output_tokens", "inf")
        most = 10**9 if most == "inf" else most
        sound = text = 20
        out, how, why = [], "completed", None
        await asyncio.sleep(0.25)
        for k, t in enumerate(parts):
            if r["stop"] or how != "completed":
                break
            i = {"id": new_id("item"), "who": "assistant", "text": "", "sound": 0, "ms": 0, "new": False}
            self.items.append(i)
            at = {"response_id": r["id"], "item_id": i["id"], "output_index": k, "content_index": 0}
            v = {"id": i["id"], "type": "message", "status": "in_progress", "role": "assistant", "content": [], "phase": "final_answer" if k == len(parts) - 1 else "commentary"}
            self.send("response.output_item.added", response_id=r["id"], output_index=k, item=v)
            self.send("conversation.item.added", previous_item_id=None, item=v)
            self.send("response.content_part.added", **at, part={"type": "audio", "transcript": ""})
            said = ""
            left = list(t[j:j + 6] for j in range(0, len(t), 6))
            while left and not r["stop"]:
                # Six characters take about 400 ms to say. The words come a little before their sound.
                w = left.pop(0)
                if sound + text + 10 > most:
                    how, why = "incomplete", "max_output_tokens"
                    break
                self.send("response.output_audio_transcript.delta", **at, delta=w)
                self.send("response.output_audio.delta", **at, delta=base64.b64encode(bytes(19200)).decode())
                said += w
                i["text"] += w
                i["ms"] += 400
                i["sound"] += 8
                sound, text = sound + 8, text + 2
                await asyncio.sleep(0.4 / SPEED)
            if r["stop"]:
                await asyncio.sleep(0.3)
            self.send("response.output_audio.done", **at)
            self.send("response.output_audio_transcript.done", **at, transcript=said)
            v = {**v, "status": "completed" if how == "completed" and not r["stop"] else "incomplete", "content": [{"type": "output_audio", "transcript": said}]}
            self.send("conversation.item.done", previous_item_id=None, item=v)
            self.send("response.output_item.done", response_id=r["id"], output_index=k, item=v)
            out.append(v)
        for name, args in calls if not r["stop"] else ():
            i, call, a = new_id("item"), new_id("call"), json.dumps(args)
            self.items.append({"id": i, "who": "call", "call": call, "text": a, "new": False})
            self.send("response.function_call_arguments.delta", response_id=r["id"], item_id=i, output_index=len(out), call_id=call, delta=a)
            self.send("response.function_call_arguments.done", response_id=r["id"], item_id=i, output_index=len(out), call_id=call, name=name, arguments=a)
            out.append({"id": i, "type": "function_call", "status": "completed", "name": name, "call_id": call, "arguments": a})
            text += 20
        if r["stop"]:
            how, why = "cancelled", r["stop"]
        old, self.cached = min(self.cached, words), words // 64 * 64
        u = {"total_tokens": words + heard + sound + text, "input_tokens": words + heard, "output_tokens": sound + text,
             "input_token_details": {"text_tokens": words, "audio_tokens": heard, "image_tokens": 0, "cached_tokens": old, "cached_tokens_details": {"text_tokens": old, "audio_tokens": 0, "image_tokens": 0}},
             "output_token_details": {"text_tokens": text, "audio_tokens": sound, "reasoning_tokens": 12}}
        self.server.took("live reply", u)
        self.active = None
        self.send("response.done", response={**base, "status": how, "status_details": {"type": how, "reason": why} if why else None, "output": out, "usage": None if "no-usage" in self.server.quirks else u})
        if how != "cancelled":
            self.send("rate_limits.updated", rate_limits=[{"name": "requests", "limit": 400, "remaining": 399, "reset_seconds": 0.15}, {"name": "tokens", "limit": 200000, "remaining": 199000, "reset_seconds": 0.3}])


class Server:
    def __init__(self, key, quirks, records):
        self.key, self.quirks, self.file, self.busy = key, quirks, open(records, "a") if records else None, "busy-once" in quirks

    def took(self, what, usage, **more):
        if self.file:
            self.file.write(json.dumps({"what": what, "usage": usage, **more}) + "\n")
            self.file.flush()

    async def serve(self, reader, writer):
        try:
            line = (await reader.readuntil(b"\r\n")).decode().split()
            h = {}
            while (l := (await reader.readuntil(b"\r\n")).decode("latin-1").strip()):
                k, _, v = l.partition(":")
                h[k.lower()] = v.strip()
            path, _, query = line[1].partition("?")
            good = h.get("authorization") == "Bearer " + self.key
            live = path == "/v1/realtime" and h.get("upgrade", "").lower() == "websocket"
            if not good and not (live and "bad-key-after-open" in self.quirks):
                raise Bad(self.wrong(h), "invalid_api_key", status=401)
            if live:
                if "model=gpt-realtime-2.1" not in query.split("&"):
                    raise Bad("The model does not exist or you do not have access to it.", "model_not_found", status=404)
                return await self.live(reader, writer, h, good)
            body = json.loads(await reader.readexactly(int(h["content-length"])))
            f = {"/v1/responses": self.responses, "/v1/images/generations": self.image}.get(path)
            if not f or line[0] != "POST":
                raise Bad(f"Invalid URL ({line[0]} {path})", status=404)
            self.took("request", None, path=path, body=body)
            if self.busy:
                self.busy = False
                raise Bad("Rate limit reached for requests", "rate_limit_exceeded", status=429, kind="requests")
            v = await f(body)
            self.answer(writer, 200, v, chunks=path.endswith("responses"))
        except Bad as e:
            self.answer(writer, e.status, {"error": e.body})
        except (OSError, EOFError, asyncio.CancelledError):
            pass
        finally:
            writer.close()

    @staticmethod
    def wrong(h):
        k = h.get("authorization", "")[7:]
        return f"Incorrect API key provided: {k[:8]}{'*' * 20}{k[-4:]}. You can find your API key at https://platform.openai.com/account/api-keys." if k else "You didn't provide an API key."

    @staticmethod
    def answer(writer, status, v, chunks=False):
        d = json.dumps(v, indent=2).encode()
        h = {"Content-Type": "application/json", "x-request-id": "req_" + os.urandom(16).hex(), "openai-processing-ms": "312", **ACCOUNT, "x-ratelimit-limit-requests": "5000", "x-ratelimit-remaining-requests": "4999",
             "x-ratelimit-reset-requests": "12ms", "x-ratelimit-limit-tokens": "200000", "x-ratelimit-remaining-tokens": "199000", "x-ratelimit-reset-tokens": "300ms", "Connection": "close"}
        if status == 429:
            h["Retry-After"] = "1"
        h |= {"Transfer-Encoding": "chunked"} if chunks else {"Content-Length": str(len(d))}
        writer.write(f"HTTP/1.1 {status} X\r\n".encode() + "".join(f"{k}: {x}\r\n" for k, x in h.items()).encode() + b"\r\n")
        if chunks:
            for i in range(0, len(d), 300):
                p = d[i:i + 300]
                writer.write(b"%x\r\n" % len(p) + p + b"\r\n")
            d = b"0\r\n\r\n"
        writer.write(d)

    async def live(self, reader, writer, h, good):
        accept = base64.b64encode(hashlib.sha1((h["sec-websocket-key"] + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
        writer.write(f"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: {accept}\r\n\r\n".encode())
        out = Out(writer, "unusual-frames" in self.quirks)
        if not good:
            out.text({"type": "error", "event_id": new_id("event"), "error": {"type": "invalid_request_error", "code": "invalid_api_key", "message": self.wrong(h), "param": None, "event_id": None}})
            return out.frame(8, struct.pack("!H", 3000) + b"invalid_request_error.invalid_api_key")
        s = Live(out, self)
        try:
            while True:
                a, b = await reader.readexactly(2)
                n = b & 127
                if not b & 128 or a & 0x70 or not a & 128:
                    return out.frame(8, struct.pack("!H", 1002) + b"not masked, or in pieces")
                n = struct.unpack("!H", await reader.readexactly(2))[0] if n == 126 else struct.unpack("!Q", await reader.readexactly(8))[0] if n == 127 else n
                mask = await reader.readexactly(4)
                d = bytearray(await reader.readexactly(n))
                for i in range(4):
                    d[i::4] = bytes(x ^ mask[i] for x in d[i::4])
                op = a & 15
                if op == 8:
                    return out.frame(8, bytes(d[:2]))
                if op == 9:
                    out.frame(10, bytes(d))
                elif op == 1:
                    s.take(json.loads(d.decode()))
        finally:
            s.close()

    async def responses(self, v):
        only(v, "model store instructions reasoning max_output_tokens tools input include")
        if v["model"] != "gpt-6-luna":
            raise Bad(f"The requested model '{v['model']}' does not exist.", "model_not_found", "model")
        if v.get("max_output_tokens", 16) < 16:
            raise Bad("Invalid 'max_output_tokens': integer below minimum value.", "integer_below_min_value", "max_output_tokens")
        for t in v.get("tools", ()):
            only(t, "type name description parameters strict", "tools.")
        items = [{"role": "user", "content": v["input"]}] if isinstance(v["input"], str) else v["input"]
        open_, results = set(), 0
        for i in items:
            if i.get("type") == "function_call":
                open_.add(i["call_id"])
            elif i.get("type") == "function_call_output":
                if i["call_id"] not in open_:
                    raise Bad(f"No tool call found for function call output with call_id {i['call_id']}.", None, "input")
                open_.discard(i["call_id"])
                results += 1
            elif i.get("type", "message") != "message" or not isinstance(i["content"], (str, list)):
                raise Bad("Invalid input item.", "invalid_value", "input")
        if open_:
            raise Bad(f"No tool output found for function call {open_.pop()}.", None, "input")
        await asyncio.sleep(0.8)
        call = [("look_up", {"topic": "lighthouses"}), ("write_note", {"text": "Keepers burned whale oil. They trimmed the wick all night."})][results:results + 1] if v.get("tools") else []
        out = [{"id": new_id("fc"), "type": "function_call", "status": "completed", "call_id": new_id("call"), "name": n, "arguments": json.dumps(a)} for n, a in call] or \
              [{"id": new_id("msg"), "type": "message", "status": "completed", "role": "assistant", "phase": "final_answer", "content": [{"type": "output_text", "text": "Keepers burned whale oil. They trimmed the wick all night.", "annotations": [], "logprobs": []}]}]
        n = len(json.dumps(v)) // 5
        u = {"input_tokens": n, "input_tokens_details": {"cached_tokens": 0, "cache_write_tokens": 0}, "output_tokens": 40, "output_tokens_details": {"reasoning_tokens": 0}, "total_tokens": n + 40}
        self.took("second agent", u)
        return {"id": new_id("resp"), "object": "response", "created_at": int(time.time()), "status": "completed", "error": None, "incomplete_details": None, "model": v["model"], "output": out, "store": False, **({} if "no-usage" in self.quirks else {"usage": u})}

    async def image(self, v):
        only(v, "model prompt n size quality complexity output_format output_compression")
        if v["model"] != "gpt-image-2.6-flare" or v["size"] not in ("1024x1024", "1536x1024", "1024x1536") or v["quality"] not in ("low", "medium", "high"):
            raise Bad("Invalid value.", "invalid_value", "model")
        await asyncio.sleep(3)
        u = {"input_tokens": 20, "input_tokens_details": {"text_tokens": 20, "image_tokens": 0}, "output_tokens": 664, "output_tokens_details": {"image_tokens": 664, "text_tokens": 0}, "total_tokens": 684}
        self.took("picture", u)
        return {"created": int(time.time()), "data": [{"b64_json": base64.b64encode(b"\xff\xd8\xff\xe0 not really a picture \xff\xd9" * 3000).decode(), "encrypted_edit_state": "x" * 400}], "output_format": "jpeg", "quality": "low", "size": v["size"], **({} if "no-usage" in self.quirks else {"usage": u})}


async def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--key-file", required=True)
    for x in ("--records", "--cert", "--cert-key"):
        p.add_argument(x)
    p.add_argument("--quirk", default="")
    p.add_argument("--port", type=int, default=0)
    a = p.parse_args()
    s = Server(open(a.key_file).read().strip(), a.quirk.split(","), a.records)
    tls = None
    if a.cert:
        tls = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        tls.load_cert_chain(a.cert, a.cert_key)
    srv = await asyncio.start_server(s.serve, "127.0.0.1", a.port, ssl=tls, limit=1 << 22)
    print(srv.sockets[0].getsockname()[1], flush=True)
    await srv.serve_forever()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
