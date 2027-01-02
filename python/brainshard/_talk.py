from base64 import b64decode, b64encode
from collections import deque
import json
import queue
import threading
import time
from types import SimpleNamespace

from . import _functions
from ._errors import Error, TalkError
from ._host import UNSUPPORTED, use_log, why

#: How long to wait before each connection, in seconds. If all are lost before the session is ready, it ends.
PAUSES = (0, 1, 2, 4, 8)
#: How much sound of the microphone can wait to be sent, in bytes: two seconds. What comes on top of that is dropped.
MOST_UNSENT = 2 * 24_000 * 2
#: How long a connection that is to be closed has to send what waits, in seconds.
LAST_WORDS = 1


class Talk:
    """A live session, from `Agent.talk` or `Agent.resume_talk`. Use it in a `with` block, and iterate over it for its events:

        with agent.talk(model="...", voice="...", connect=connect, player=player) as talk:
            for event in talk:
                if event.kind == "live_ready":
                    start_microphone(talk.send_audio)

    An event has a `kind`, and the fields that the core gives it. The last is `live_closed`. After it the loop ends, or
    raises TalkError if neither you nor a limit ended the session. Leaving the block ends the session too.

    The session goes on only while the loop asks for the next event, so keep its body short. The methods can be called
    from any thread, and return at once.
    """

    def __init__(self, agent, opening: dict | None, connect, player):
        self._agent, self._opening, self._connect, self._player = agent, opening, connect, player
        #: Inputs for the core, and things to do on the thread that iterates.
        self._inbox = queue.SimpleQueue()
        self._events, self._requests = deque(), deque()
        self._links: dict[int, _Link] = {}
        #: The connection that takes sound now.
        self._ready: _Link | None = None
        self._last: _Link | None = None
        #: The connection of each reply whose sound may still be playing.
        self._sounding: dict[str, _Link] = {}
        #: Connections that were lost since the session was last ready.
        self._lost = 0
        self._closed = None
        self._entered = self._leaving = False

    def send_audio(self, sound: bytes) -> bool:
        """Sends sound from the microphone: 16-bit PCM, 24,000 samples a second, one channel. It is
        sent on another thread, so this never waits for the network. Returns False if the sound was dropped, because
        there is no connection that takes sound, or because two seconds of earlier sound still wait to be sent."""
        link = self._ready
        return link is not None and link.send(json.dumps({"type": "input_audio_buffer.append", "audio": b64encode(sound).decode()}), len(sound))

    def ask_reply(self):
        """Asks the model to speak, now or once its reply has ended."""
        self._inbox.put({"kind": "ask_reply"})

    def news(self, text: str):
        """Tells the model something at once, and asks for a reply."""
        text.encode()
        self._inbox.put({"kind": "news", "text": text})

    def interrupt(self):
        """Stops what the model is saying. The session goes on."""
        self._inbox.put({"kind": "interrupt"})

    def played(self, reply: str, ms: int):
        """Says that so much of a reply was heard so far. Call it about once a second, and at the end of the sound."""
        self._inbox.put(lambda: self._heard(reply, ms))

    def stop(self):
        """Ends the session."""
        self._inbox.put({"kind": "stop_live"})

    def __enter__(self):
        if self._entered:
            raise RuntimeError("a talk can be used once")
        agent = self._agent
        if not agent._busy.acquire(blocking=False):
            raise RuntimeError("the agent is busy")
        try:
            if agent._core is None:
                raise Error("the agent is closed; a new one can go on with the same log")
            self._entered = True
            if self._opening is None:
                self._resume()
            else:
                agent._end_open_talk()
                self._act({"kind": "open_live", **self._opening})
        except BaseException:
            self._end()
            raise
        return self

    def _resume(self):
        """Takes over what the core asked for when the agent opened its log."""
        request, events, calls = self._agent._take_open_talk()
        self._events.extend(events)
        self._requests += [request, *calls]
        self._settle()
        # The session was lost with the program, so this is a connection that is made again.
        self._lost = 1

    def __exit__(self, *_):
        self._leaving = True
        try:
            if self._agent._core is not None and not self._closed:
                self.stop()
                while not self._closed:
                    self._act(self._inbox.get())
        finally:
            self._end()

    def __iter__(self):
        return self

    def __next__(self) -> SimpleNamespace:
        if not self._entered or self._leaving:
            raise RuntimeError("a talk gives its events inside its with block")
        while not self._events:
            if self._closed:
                if self._closed["how"] in ("stopped", "limit"):
                    raise StopIteration
                raise TalkError(self._closed["how"], self._closed["why"])
            if self._agent._core is None:
                raise Error("the agent is closed; a new one can go on with the same log")
            self._act(self._inbox.get())
        return self._events.popleft()

    def _end(self):
        """Whatever happened, no connection stays, and an agent in the middle of a session is of no more use."""
        for link in self._links.values():
            link.close()
        if not self._closed:
            self._agent._drop()
        self._agent._busy.release()

    def _act(self, given):
        """Does one thing from the inbox, and all that the core then asks for."""
        if callable(given):
            given()
        else:
            self._give(given)
        self._settle()

    def _settle(self):
        while self._requests:
            self._do(self._requests.popleft())

    def _give(self, given: dict):
        try:
            outputs = self._agent._core.step(**given)
        except BaseException:
            self._agent._drop()
            raise
        for output in outputs:
            kind = output["kind"]
            if "id" in output:
                self._requests.append(output)
                continue
            if kind == "live_ready":
                self._ready, self._lost = self._last, 0
            elif kind == "live_resuming":
                self._ready = None
            elif kind == "live_closed":
                self._ready, self._closed = None, output
            elif kind in ("live_reply_heard", "live_reply_interrupted"):
                self._sounding.pop(output["reply"], None)
            self._events.append(SimpleNamespace(**output))

    def _do(self, request: dict):
        id, kind = request["id"], request["kind"]
        if kind in UNSUPPORTED:
            self._give({"kind": "failed", "id": id, "why": UNSUPPORTED[kind]})
        elif kind == "clock":
            self._give({"kind": "time_is", "id": id, "seconds": int(time.time())})
        elif kind in ("connect", "reconnect"):
            self._last = self._links[id["n"]] = _Link(self, request, PAUSES[self._lost])
        elif kind == "send_live":
            self._links[request["on"]["n"]].send(request["message"])
        elif kind == "stop_sound":
            self._stop_sound(id, self._links[request["on"]["n"]], request["reply"])
        elif kind == "close_live":
            self._close(self._links[request["on"]["n"]])
        elif kind == "run":
            threading.Thread(target=self._run, args=(request,), daemon=True).start()
        else:
            try:
                answer = use_log(self._agent.log, request)
            except Exception as error:
                answer = {"kind": "failed", "why": why(error)}
            self._give({"id": id, **answer})

    def _run(self, request: dict):
        """On a thread of its own, because the conversation goes on meanwhile."""
        try:
            output = _functions.run(self._agent._functions[request["name"]], request["arguments"])
        except BaseException as error:
            self._inbox.put(lambda error=error: self._broke(request, error))
        else:
            self._inbox.put({"kind": "result", "id": request["id"], "output": output})

    def _broke(self, request: dict, error: BaseException):
        self._give({"kind": "failed", "id": request["id"], "why": f"{type(error).__name__}: {why(error)}"})
        self._agent._on_function_error(request["name"], error)

    def _raise(self, error: Exception):
        if not self._leaving:
            raise error

    def _heard(self, reply: str, ms: int):
        link = self._sounding.get(reply) or self._last
        self._give({"kind": "played", "id": link.id, "reply": reply, "ms": ms})

    def _stop_sound(self, id: dict, link: "_Link", reply: str):
        try:
            if self._player is None:
                raise Error("there is no player")
            answer = {"kind": "sound_stopped", "ms": link.silence(reply)}
        except Exception as error:
            answer = {"kind": "failed", "why": why(error)}
        self._give({"id": id, **answer})

    def _close(self, link: "_Link"):
        link.close()
        for reply in [reply for reply, one in self._sounding.items() if one is link]:
            try:
                link.silence(reply)
            except Exception:
                # The session is over, and nothing more is asked about its sound.
                pass
            self._sounding.pop(reply, None)

    def _hang_up(self, link: "_Link", ending: dict):
        """The connection is over, or was never made."""
        if link is self._ready:
            self._ready = None
        # Until a session is taken up again, `failed` means that the host gives up.
        if self._lost:
            if self._lost + 1 == len(PAUSES):
                ending = {"kind": "failed", "why": ending.get("why") or ending.get("reason") or "the connection can't be had back"}
            elif ending["kind"] == "failed":
                ending = {"kind": "live_closed", "code": 1006, "reason": ending["why"]}
        self._lost += 1
        self._give({"id": link.id, **ending})


class _Link:
    """One connection, with a thread that reads from it and one that writes to it."""

    def __init__(self, talk: Talk, request: dict, pause: float):
        self.id = request["id"]
        self._talk, self._request, self._pause = talk, request, pause
        self._connection, self._error = None, None
        #: Messages to send, each with how many bytes of sound it holds, and the sum of those that were not sent yet.
        self._waiting, self._unsent = deque([(request["first"], 0)]), 0
        self._closed = threading.Event()
        #: Set while nobody writes.
        self._written = threading.Event()
        self._written.set()
        self._changed, self._sound = threading.Condition(), threading.Lock()
        self._silenced = set()
        threading.Thread(target=self._read, daemon=True).start()

    def send(self, message: str, sound: int = 0) -> bool:
        """Leaves it to the thread that writes. `sound` is how many bytes of the microphone's sound it holds: that is
        not taken while too much waits, and all else always is."""
        with self._changed:
            if self._closed.is_set() or self._error:
                return False
            if sound and self._unsent and self._unsent + sound > MOST_UNSENT:
                return False
            self._waiting.append((message, sound))
            self._unsent += sound
            self._changed.notify_all()
            return True

    def _write(self):
        """Sends what waits, one after another. Once the connection is to be closed, sound is left out."""
        try:
            while True:
                with self._changed:
                    self._changed.wait_for(lambda: self._waiting or self._closed.is_set() or self._error)
                    if self._error or not self._waiting:
                        return
                    message, sound = self._waiting.popleft()
                if not (sound and self._closed.is_set()):
                    self._connection.send(message)
                with self._changed:
                    self._unsent -= sound
        except Exception as error:
            # The reader tells of it, once it gets no more.
            self._fail(error)
            self._written.set()
            self._hang_up()
        finally:
            self._written.set()

    def _fail(self, error: Exception):
        with self._changed:
            self._error = self._error or error
            self._changed.notify_all()

    def silence(self, reply: str) -> int:
        """Plays no more of it. Returns how much was heard."""
        with self._sound:
            self._silenced.add(reply)
            return self._talk._player.stop(reply)

    def close(self):
        """Returns at once. What still comes is ignored."""
        with self._sound:
            if self._closed.is_set():
                return
            self._closed.set()
        with self._changed:
            self._changed.notify_all()
            connected = self._connection is not None
        if connected:
            threading.Thread(target=self._hang_up, daemon=True).start()

    def _hang_up(self):
        self._written.wait(LAST_WORDS)
        try:
            self._connection.close()
        except Exception:
            pass

    def _read(self):
        connected = False
        try:
            if self._closed.wait(self._pause):
                return
            connection = self._talk._connect(self._request["model"])
            with self._changed:
                late = self._closed.is_set()
                self._connection = connection
                if not late:
                    self._written.clear()
            if late:
                self._hang_up()
                return
            threading.Thread(target=self._write, daemon=True).start()
            connected = True
            while not self._closed.is_set():
                message = connection.recv()
                if not message:
                    ending = {"kind": "live_closed", "code": 1006, "reason": ""}
                    self._fail(EOFError())
                    break
                self._hear(message if isinstance(message, str) else bytes(message).decode(errors="replace"))
        except Exception as error:
            ending = _ending(self._error or error, connected)
            self._fail(error)
        if self._closed.is_set():
            return
        self._talk._inbox.put(lambda: self._talk._hang_up(self, ending))

    def _hear(self, message: str):
        sound = None
        if '"response.output_audio.delta"' in message:
            try:
                event = json.loads(message)
                if event["type"] == "response.output_audio.delta":
                    sound, reply = b64decode(event["delta"], validate=True), event["response_id"]
                    message = json.dumps({**event, "delta": {"audio_bytes": len(sound)}})
            except (ValueError, KeyError, TypeError):
                # The core says what is wrong with it.
                sound = None
        self._talk._inbox.put({"kind": "live", "id": self.id, "message": message})
        if sound is None or self._talk._player is None:
            return
        with self._sound:
            if self._closed.is_set() or reply in self._silenced:
                return
            self._talk._sounding[reply] = self
            try:
                self._talk._player.play(reply, sound)
            except Exception as error:
                self._talk._inbox.put(lambda error=error: self._talk._raise(error))


def _ending(error: Exception, connected: bool) -> dict:
    """What the core is told of an error. `websockets` keeps the closing code and reason in `rcvd`, which is None if none came."""
    if connected and hasattr(error, "rcvd"):
        return {"kind": "live_closed", "code": error.rcvd.code if error.rcvd else 1006, "reason": error.rcvd.reason if error.rcvd else ""}
    return {"kind": "failed", "why": why(error)}
