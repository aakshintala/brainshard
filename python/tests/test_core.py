"""Cases of the core itself, through the installed package: single calls, jobs and live talk, without a key, a network
or a socket. The cases are read from the core's own test files. To run one more here, add its name to
CALLS, TALKS or RESTARTS."""
from base64 import b64decode, b64encode
from concurrent.futures import ThreadPoolExecutor
import json
import queue
import re
import threading
from types import SimpleNamespace
import unittest
from unittest import mock
from zlib import crc32

import blood
import brainshard

CALLS = [
    "a call that is done",
    "a crash before it was sent",
    "a crash after it was sent",
    "cancelled while the reply comes",
    "an image",
    "speech",
    "a transcript",
    "a job that was made while the program was down",
    "a job that was about to be collected",
    "a lost start is found by its name",
    "a lost start that is not found is sent again where a used name is refused",
    "a lost start that is not found is not sent again where a used name can be taken",
    "a key that has run out",
    "a cancel that is accepted, and the video is made and can cost money all the same",
]
TALKS = [
    "a reply that is heard to its end: it began, was finished, was played for a while and was heard",
    "a person interrupts before the reply is finished, and the sound stops before anything is saved",
    "an error of the service closes the session, and the app gets it",
    "a lost connection closes the session, and what was under way is unknown",
    "a function runs beside the conversation, and its result is handed over once it is saved",
    "an empty service is told as items what was said, heard, called and returned",
]
#: Live talk that a crash cut off, and that goes on in a new program.
RESTARTS = [
    "an empty service is told the history from the beginning, also if the crash came while another was told it",
]
TESTS = blood.Tests("single_tests.blood", "live_tests.blood", "core_tests.blood")
#: How the data of a kind begins, and what the core's cases call the one of that kind.
BEGINNINGS = {"image/png": b"\x89PNG", "audio/mpeg": b"ID3", "video/mp4": b"\0\0\0\x18ftypisom"}
NAMES = {"png": "pic-1", "mp3": "snd-1", "mp4": "vid-1"}
LONG = 20


def data_of(media) -> bytes:
    return BEGINNINGS[media["media_type"]].ljust(media["bytes"], b"\0")


def with_defaults(figures):
    """Blood leaves out what is not there, and so does a case."""
    return {key: value for key, value in (figures or {}).items() if value is not None}


class Service:
    """Plays the replies of a case, and keeps what it is asked for in the case's own words."""

    def __init__(self, case, log, media):
        self.case, self.log, self.media = case, log, media
        self.looks, self.starts = list(case.get("looks", [])), list(case.get("starts", []))
        self.sent, self.gets = [], []

    def __call__(self, path, body):
        if body is None or path.endswith("/cancel"):
            self.gets.append(path)
            return self.play(self.looks.pop(0) if self.looks else self.usual(path))
        if isinstance(body, brainshard.Form):
            sound, = (id for id, data in self.media.items() if data == body.data)
            body = "&".join(f"{name}={value}" for name, value in [*body.fields, ("file", sound)])
        self.sent.append(body if path == "/v1/responses" else f"{path} {body}")
        if json.loads(self.log[-1])["kind"] == "single_restart":
            return self.play({"reply": self.starts.pop(0)})
        return self.play(self.case)

    @staticmethod
    def usual(path):
        if path.endswith("/content"):
            return {"reply": {}, "stores": [TESTS.constant("VIDEO")]}
        return {"reply": {"body": TESTS.constant("JOB_FOUND" if "?name=" in path else "JOB_MADE")}}

    def play(self, look):
        reply, data = look["reply"], [data_of(media) for media in look.get("stores", [])]
        if reply.get("status", 200) == 0:
            raise ConnectionError("connection lost")
        body = reply.get("body", "").encode()
        if body and data:
            body = body.replace(b'"b64_json":""', b'"b64_json":"' + b64encode(data[0]) + b'"')
        else:
            body += b"".join(data)
        return reply.get("status", 200), self.pieces(body, reply.get("breaks"))

    def pieces(self, body, breaks):
        yield body
        if breaks:
            raise ConnectionError("connection lost")


def play_call(case):
    """What a case of a single call led to in Python, and what the case says."""
    given = {**TESTS.constant("ONE_CALL"), **case.get("call", {})}
    makes = given.pop("makes", {"kind": "text"})
    if "sound" in makes:
        given["sound"] = data_of(makes["sound"])
    if "jobs" in given:
        given["jobs"] = brainshard.JobRules(**given["jobs"])
    log, media, said = list(case.get("before", [])), {}, []
    service = Service(case, log, media)

    def hear(text):
        said.append(text)
        if {"at": "send", "input": "cancel"} in case.get("acts", []):
            call.cancel()

    clocks = case.get("clocks", []) + [1000] * LONG
    with mock.patch("brainshard._call.time.time", side_effect=clocks), \
            brainshard.Call(**given, makes=makes["kind"], voice=makes.get("voice", ""), log=log, media=media,
                            service=service, on_text=hear) as call:
        call.check()
        for act in case.get("acts", []):
            if act["at"] == "wait":
                call.cancel() if act["input"] == "cancel" else call.check()
        try:
            # The looks that the case does not ask for are those of an app that waits.
            result = call.result(timeout=5, every=0)
            ended = {"how": "done", "why": "", "text": result.text, "media": result.media, "saved": result.saved}
        except brainshard.CallError as error:
            how = type(error).__name__.removeprefix("Call").lower()
            ended = {"how": how, "why": str(error), "text": "", "media": error.media, "saved": error.saved}
    ended["media"] = [vars(one) for one in ended["media"]]
    cost = {"basis": call.cost.basis, "saved": call.cost.saved, "tokens": call.cost.figures and call.cost.figures.tokens}
    played = json.dumps({"said": said, "ended": ended, "cost": cost, "job": call.job, "cancel_answer": call.cancel_answer,
                         "log": log, "sent": service.sent, "gets": service.gets, "unused": service.starts + service.looks})
    for id in media:
        played = played.replace(id, NAMES[id.rpartition(".")[2]])

    events = {event["kind"]: event for event in case["events"] if isinstance(event, dict)}
    cost = events["cost"]
    tokens = with_defaults(cost["cost"].get("figures")).get("tokens")
    ended = {key: value for key, value in events["ended"].items() if key != "kind"}
    sends = (case.get("reply") is not None) + len(case.get("starts", []))
    # Most cases leave to others what exactly is sent. How often matters in each.
    sent = case.get("sent", "").rpartition(", keep ")[0] or case.get("sent")
    return json.loads(played), {
        "said": [event["text"] for event in case["events"] if isinstance(event, dict) and event["kind"] == "text"],
        "ended": ended, "cost": {"basis": cost["cost"]["basis"], "saved": cost["saved"], "tokens": tokens and list(tokens.values())},
        "job": events.get("started", {}).get("job"), "cancel_answer": events.get("cancel_answered", {}).get("how"),
        # What the package itself must do with a reply, such as to store it, is no matter of the service.
        "log": case["log"], "sent": [sent or one for one in service.sent[:sends]] + ["not sent"] * (sends - len(service.sent)),
        "gets": [get.rpartition(", keep ")[0] for get in case.get("gets", [])], "unused": [],
    }


class HungUp(Exception):
    """As the errors of `websockets` do, it has what the other side said as it closed."""

    def __init__(self, code, reason):
        super().__init__(reason)
        self.rcvd = SimpleNamespace(code=code, reason=reason)


class Line:
    """Stands in for the live service, for the app's player and for its functions, and does the steps of a case. Each
    connection of the case reads from it, one after another."""

    def __init__(self, does=()):
        #: What the case says is done.
        self.expected = [one for one in does if one != "close"]
        self.plays = []
        #: While it is not set, the service takes no sound.
        self.takes_sound = threading.Event()
        self.takes_sound.set()
        self.sounds = []
        self.does, self.coming, self.stops, self.returns = [], queue.Queue(), queue.Queue(), queue.Queue()
        self.changed = threading.Condition()
        self.reads = self.handed = self.opened = self.closed = 0
        self.over = False

    def until(self, true):
        with self.changed:
            if not self.changed.wait_for(lambda: true() or self.over, LONG):
                raise TimeoutError("the package does not go on")

    def note(self, **change):
        with self.changed:
            for name, by in change.items():
                setattr(self, name, getattr(self, name) + by)
            self.changed.notify_all()

    # What the package calls.
    def connect(self, model):
        self.does.append("connect")
        self.note(opened=1)
        return self

    def recv(self):
        self.note(reads=1)
        message = self.coming.get(timeout=LONG)
        if isinstance(message, Exception):
            raise message
        return message

    def send(self, message):
        message = json.loads(message)
        match message["type"]:
            case "input_audio_buffer.append":
                self.takes_sound.wait(LONG)
                self.sounds.append(b64decode(message["audio"]))
            case "conversation.item.create":
                kind, _, rest = message["event_id"].partition("_")
                item = message["item"]
                if kind == "result":
                    self.does.append(f"result of {item['call_id']}")
                    self.note(handed=1)
                elif kind == "history":
                    self.does.append("tell " + json.dumps(item, separators=(",", ":")))
                else:
                    self.does.append("news " + json.dumps(item["content"][0]["text"])[1:-1])
            case "conversation.item.truncate":
                self.does.append(f"shorten {message['item_id']} to {message['audio_end_ms']}")
            case "response.create":
                self.does.append("reply")
        self.note()

    def close(self):
        # All connections read from one queue, and only the last one still does.
        self.note(closed=1)
        if self.closed == self.opened:
            self.coming.put(HungUp(1000, ""))

    def play(self, reply, sound):
        self.plays.append((reply, len(sound), crc32(sound)))

    def stop(self, reply):
        self.does.append(f"stop {reply}")
        answer = self.stops.get(timeout=LONG)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def look(self, at: str):
        """Looks."""
        return self.returns.get(timeout=LONG)

    def wait_for_end(self):
        """What is sent last is sent before the connection is closed."""
        with self.changed:
            if not self.changed.wait_for(lambda: self.closed >= self.opened, LONG):
                raise TimeoutError("a connection stays open")

    # What the case does.
    def act(self, talk, steps):
        for step in steps:
            if self.over:
                return
            match step:
                case {"kind": "hears", "message": message}:
                    self.come(with_sound(message))
                case {"kind": "breaks", "why": why}:
                    self.until_sent()
                    self.come(ConnectionError(why))
                case {"kind": "hangs_up", "code": code, "reason": reason}:
                    self.until_sent()
                    self.come(HungUp(code, reason))
                case {"kind": "plays", "reply": reply, "ms": ms}:
                    talk.played(reply, ms)
                case {"kind": "stops", "ms": ms}:
                    self.stops.put(ms)
                case {"kind": "returns", "output": output}:
                    handed = self.handed
                    self.returns.put(output)
                    self.until(lambda: self.handed > handed)
                case {"kind": "give", "input": {"kind": "news", "text": text}}:
                    talk.news(text)
                case {"kind": "give", "input": str(name)}:
                    {"stop_live": talk.stop, "interrupt": talk.interrupt, "ask_reply": talk.ask_reply}[name]()
                case "hold" | "go_on" | "answer":
                    # A Python log answers before the package goes on.
                    pass
                case _:
                    raise ValueError(f"a step that is not known here: {step}")

    def until_sent(self, before="connect"):
        """In a case a message is sent at once, and here by a thread. This waits for what the case sends before the
        next connection, which is lost if the connection ends first, or before something else that it does."""
        def sent(does):
            return [one for one in does if one != "connect" and not one.startswith(("stop ", "run "))]
        places = [at for at, one in enumerate(self.expected) if one == before] + [len(self.expected)]
        due = len(sent(self.expected[:places[self.does.count(before)]]))
        self.until(lambda: len(sent(self.does)) >= due)

    def come(self, message):
        """Returns once the package has taken it and wants the next."""
        self.until(lambda: self.reads > 0)
        reads = self.reads
        self.coming.put(message)
        self.until(lambda: self.reads > reads)


def sound_of(bytes: int) -> bytes:
    return b"\1\2\3\4" * (bytes // 4)


def with_sound(message: str) -> str:
    """The core's cases have the number of bytes where the service has the sound."""
    return re.sub(r'\{"audio_bytes":(\d+)\}', lambda found: f'"{b64encode(sound_of(int(found[1]))).decode()}"', message)


def sounds_in(steps) -> list:
    """Each piece of a reply that the service sends, as `play` notes it. No case here sends more of a stopped reply."""
    heard = [json.loads(step["message"]) for step in steps if isinstance(step, dict) and step["kind"] == "hears"]
    sounds = [(event["response_id"], sound_of(event["delta"]["audio_bytes"])) for event in heard
              if event["type"] == "response.output_audio.delta"]
    return [(reply, len(sound), crc32(sound)) for reply, sound in sounds]


def play_talk(case):
    """What a case of live talk led to in Python, and what the case says."""
    line, log, events, how = Line(case.get("does", [])), [], [], "stopped"
    opening, *steps = case["steps"]
    opening = {key: value for key, value in opening["input"].items() if key != "kind"}

    def look(at: str):
        """Looks."""
        line.until_sent(before="run look for a")
        line.does.append("run look for a")
        return line.look(at)

    functions = [brainshard.function(safe_to_repeat=True)(look)] if case.get("functions") else []
    with brainshard.Agent(model="m", instructions="Be brief.", functions=functions, log=log, service=line) as agent:
        before = len(log)
        with ThreadPoolExecutor(1) as app, mock.patch("brainshard._talk.PAUSES", (0,) * 5):
            with agent.talk(**opening, connect=line.connect, player=line) as talk:
                acting = app.submit(line.act, talk, steps)
                try:
                    for event in talk:
                        events.append(vars(event))
                except brainshard.TalkError as error:
                    how = error.how
                line.over = True
                line.note()
                acting.result()
    line.wait_for_end()
    return (
        {"plays": line.plays, "does": line.does, "events": events, "log": log[before:], "how": how},
        # A connection is closed on a thread of its own, so when that was is not known here.
        {"plays": sounds_in(steps), "does": [does for does in case.get("does", []) if does != "close"], "events": case["events"], "log": case["log"],
         "how": case["events"][-1]["how"]},
    )


def play_restart(case):
    """What a new program does with the log of a crash, and what the case says."""
    line, log = Line(), [TESTS.constant("FORMAT"), TESTS.constant("BRIEF"), *case["log"]]
    before = len(log)
    with brainshard.Agent(model="m", instructions="Be brief.", log=log, service=line) as agent, ThreadPoolExecutor(1) as app:
        with agent.resume_talk(connect=line.connect, player=line) as talk:
            acting = app.submit(line.act, talk, case["then"])
            events = [vars(next(talk)) for _ in case["events"]]
            acting.result()
    line.wait_for_end()
    *added, last = log[before:]
    return (
        {"does": line.does, "events": events, "log": added, "how": json.loads(last)["how"]},
        {"does": case["does"], "events": case["events"], "log": case["adds"], "how": "stopped"},
    )


class Core(unittest.TestCase):
    maxDiff = None

    def test_calls(self):
        for name in CALLS:
            with self.subTest(name):
                self.assertEqual(*play_call(TESTS.row(name)))

    def test_talks(self):
        for name in TALKS:
            with self.subTest(name):
                self.assertEqual(*play_talk(TESTS.row(name)))

    def test_talks_after_a_restart(self):
        for name in RESTARTS:
            with self.subTest(name):
                self.assertEqual(*play_restart(TESTS.row(name)))

    def test_a_message_ends_a_talk_that_could_go_on(self):
        reply = TESTS.row("a call that is done")["reply"]["body"]
        log = [TESTS.constant("FORMAT"), TESTS.constant("BRIEF"), *TESTS.row(RESTARTS[0])["log"]]
        before = len(log)

        def service(path, body):
            return 200, [reply.encode()]

        with brainshard.Agent(model="m", instructions="Be brief.", log=log, service=service) as agent:
            self.assertTrue(agent.can_resume_talk)
            self.assertTrue(agent.ask("Hi"))
            self.assertFalse(agent.can_resume_talk)
        kinds = [json.loads(entry)["kind"] for entry in log[before:]]
        self.assertLess(kinds.index("live_closed"), kinds.index("message"))

    def test_the_microphone_does_not_wait_for_a_slow_connection(self):
        line, second = Line(), 48_000
        line.takes_sound.clear()
        pieces = [bytes([n]) * second for n in range(3)]
        with brainshard.Agent(model="m", instructions="Be brief.", service=line) as agent, ThreadPoolExecutor(1) as microphone:
            try:
                with agent.talk(model="live", voice="v", connect=line.connect) as talk:
                    line.coming.put('{"type":"session.updated"}')
                    self.assertEqual(next(talk).kind, "live_ready")
                    taken = [microphone.submit(talk.send_audio, piece).result(timeout=5) for piece in pieces]
                    self.assertEqual(taken, [True, True, False])
                    line.takes_sound.set()
                    line.until(lambda: len(line.sounds) == 2)
                    self.assertEqual(line.sounds, pieces[:2])
            finally:
                line.takes_sound.set()


if __name__ == "__main__":
    unittest.main()
