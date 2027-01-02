from collections import deque
import logging
import secrets
import threading
import time
from types import SimpleNamespace

from . import _functions
from ._errors import Error, NotSaved, OpenFailed, TurnError, TurnFailed, TurnUnknown
from ._host import UNSUPPORTED, use_log, why
from ._native import Conversation
from ._openai import OpenAI
from ._talk import Talk


def _show(name: str, error: Exception):
    logging.getLogger("brainshard").error("the function %s raised an error", name, exc_info=error)


class Agent:
    """One conversation with a model that can call your functions.

    log: a list, or anything with `append(line)`, `len(log)` and `log[i]`. `append` returns once the line is safe, and
        raises only if the line is not in the log. A log that is not empty goes on where it stopped, with the
        instructions it holds. By default the log is a new list, which is gone when the program ends.
    reasons: whether the model is one that reasons.
    service: called as `service(path, body)`, it posts the JSON text `body` and returns the HTTP status and the
        pieces of the reply, as bytes. By default `OpenAI()`.
    on_text: called with each piece of text as the model says it.
    on_function_error: called as `on_function_error(name, error)` when a function of yours raises. The model is told of
        the error too, and the turn goes on. By default it goes to the logger "brainshard" with its traceback.

    Everything runs on the thread that calls, functions one after another. An error that comes out of a callback, or an
    interrupt, closes the agent in the middle of its turn. A new agent with the same log finishes that turn.
    """

    def __init__(self, *, model: str, instructions: str, functions=(), log=None, reasons: bool = False, service=None,
                 on_text=None, on_function_error=_show):
        if not model:
            raise ValueError("the agent needs a model")
        self.log = [] if log is None else log
        #: How a turn ended that the log held unfinished: the model's text, or a TurnError. None if there was none.
        self.resumed: str | TurnError | None = None
        self._declared = [_functions.declare(call) for call in functions]
        self._functions = {call.__name__: call for call in functions}
        self._instructions = instructions
        self._service = OpenAI() if service is None else service
        self._on_text = on_text
        self._on_function_error = on_function_error
        self._busy = threading.Lock()
        self._requests, self._calls = deque(), deque()
        #: The request to connect again of a live session that the log holds open, and the events that led to it.
        self._open_talk: dict | None = None
        self._talk_events = []
        # A random number is one that no earlier conversation over this log had.
        self._core: Conversation | None = Conversation(secrets.randbits(63), model, reasons)
        self._go("open")
        if self._problem:
            self._drop()
            raise self._problem from self._cause
        if self._ended:
            self.resumed = self._ending() or self._text

    def ask(self, text: str) -> str:
        """Sends a message and returns the model's answer: what it says after its last function call. A talk that
        could be resumed is ended first.

        Raises TurnFailed or TurnUnknown if the turn ends that way, and NotSaved if it could not begin.
        """
        text.encode()
        if not self._busy.acquire(blocking=False):
            raise RuntimeError("the agent is busy with another message")
        try:
            if self._core is None:
                raise Error("the agent is closed; a new one can go on with the same log")
            self._end_open_talk()
            self._go("message", text=text)
            problem = self._problem or self._ending()
            if problem:
                raise problem from self._cause
            return self._text
        finally:
            self._busy.release()

    def talk(self, *, model: str, voice: str, connect, player=None, history: str | None = None) -> Talk:
        """A live session of this conversation, to use in a `with` block. See Talk. Until it ends, `ask` can't be used.

        connect: called as `connect(model)`, it opens a WebSocket to the live service and returns it: an object with
            `send(text)`, `recv()` and `close()`, such as one of `websockets.sync.client`. It is called on a thread of
            its own, and again if the connection is lost and `history` is given.
        player: an object that plays sound, in the format of `Talk.send_audio`. `play(reply, sound)` takes the next
            piece of a reply and returns without waiting for it to be heard, and `stop(reply)` plays no more of it and
            returns how many milliseconds of it were heard. Without one, no sound is played.
        history: how a new connection is told what was said before one was lost: "items" or "text". Then the session
            can also go on after a restart of the program, with `resume_talk`. By default it ends with its connection.

        Your functions run on threads of their own, side by side, while the talk goes on. A talk that could be resumed is
        ended first.
        """
        if not model or not voice:
            raise ValueError("a talk needs a model and a voice")
        if history not in (None, "items", "text"):
            raise ValueError(f"history can't be {history!r}")
        opening = {"model": model, "voice": voice}
        if history:
            opening["history"] = history
        return Talk(self, opening, connect, player)

    @property
    def can_resume_talk(self) -> bool:
        """Whether the program stopped during a talk that can go on. The log held it when this agent was made."""
        return self._open_talk is not None

    def resume_talk(self, *, connect, player=None) -> Talk:
        """Goes on with the talk that the program stopped in, to use in a `with` block. See `can_resume_talk`.

        `connect` and `player` are as for `talk`. The model, the voice and the history are those of the log.
        """
        if not self.can_resume_talk:
            raise RuntimeError("there is no talk to go on with")
        return Talk(self, None, connect, player)

    def _take_open_talk(self) -> tuple[dict, list, list]:
        if not self.can_resume_talk:
            raise RuntimeError("there is no talk to go on with")
        taken = self._open_talk, self._talk_events, list(self._calls)
        self._open_talk, self._talk_events = None, []
        self._calls.clear()
        return taken

    def _end_open_talk(self):
        if self._open_talk:
            id, self._open_talk = self._open_talk["id"], None
            self._go("failed", id=id, why="the program stopped during the session")

    def close(self):
        """Frees the conversation. The log stays."""
        if not self._busy.acquire(blocking=False):
            raise RuntimeError("the agent is busy with a message")
        try:
            self._drop()
        finally:
            self._busy.release()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def _drop(self):
        if self._core:
            self._core.free()
            self._core = None

    def _go(self, kind: str, **fields):
        """Gives the core an input and does all that it asks for, until it waits for the next message."""
        self._text, self._ended, self._problem, self._cause = "", None, None, None
        try:
            self._take(self._core.step(kind, **fields))
            # Functions come last, so that every call that can start is saved before one of them takes its time.
            # Those of a talk that can go on wait for it, or for its end.
            while self._requests or self._calls and not self._open_talk:
                self._do((self._requests or self._calls).popleft())
        except BaseException:
            self._drop()
            raise

    def _ending(self) -> TurnError | None:
        if not self._ended:
            raise Error("the turn has no ending")
        kinds = {"done": None, "failed": TurnFailed, "unknown": TurnUnknown}
        kind = kinds[self._ended["how"]]
        return kind and kind(self._ended["why"], self._text)

    def _take(self, outputs: list):
        for output in outputs:
            match output["kind"]:
                case "run":
                    self._calls.append(output)
                case "connect" | "reconnect" | "ask_policy" | "timer" | "clock" | "read" | "save" | "fetch" | "send" | "needs_instructions":
                    self._requests.append(output)
                case "text":
                    self._text += output["text"]
                    if self._on_text:
                        self._on_text(output["text"])
                case "turn_ended":
                    self._ended = output
                case "opened":
                    held = {function["name"] for function in output["functions"]}
                    if held != self._functions.keys():
                        raise ValueError(f"the log was begun with other functions: {', '.join(sorted(held)) or 'none'}")
                case "message_saved":
                    pass
                case "message_failed":
                    self._problem = NotSaved(output["why"])
                case "open_failed" | "start_failed":
                    self._problem = OpenFailed(output["why"])
                case "log_refused":
                    self._problem = OpenFailed(f"entry {output['entry']}: {output['why']}")
                case "function_refused":
                    self._problem = ValueError(f"the function {output['name']} can't be used: {output['why']}")
                case "close_live" | "send_live":
                    # There is no connection here.
                    pass
                case kind if kind.startswith("live_"):
                    self._talk_events.append(SimpleNamespace(**output))
                    if kind == "live_closed":
                        self._open_talk = None
                case kind:
                    raise Error(f"the library said {kind}: {output.get('why', '')}")

    def _do(self, request: dict):
        if request["kind"] == "needs_instructions":
            self._take(self._core.step("start", instructions=self._instructions, functions=self._declared))
            return
        id = request["id"]
        if request["kind"] in ("connect", "reconnect") and not request.get("handle"):
            # A live session that the log holds open. The app says whether it goes on.
            self._open_talk = request
            return
        if request["kind"] == "send":
            self._send(id, request)
            return
        try:
            match request["kind"]:
                case "run":
                    answer = {"kind": "result", "output": _functions.run(self._functions[request["name"]], request["arguments"])}
                case "clock":
                    answer = {"kind": "time_is", "seconds": int(time.time())}
                case "connect" | "reconnect":
                    answer = {"kind": "failed", "why": "the Python package can't show a service the handle of a session"}
                case kind if kind in UNSUPPORTED:
                    answer = {"kind": "failed", "why": UNSUPPORTED[kind]}
                case _:
                    answer = use_log(self.log, request)
        except Exception as error:
            if request["kind"] == "run":
                answer = {"kind": "failed", "why": f"{type(error).__name__}: {why(error)}"}
                self._on_function_error(request["name"], error)
            else:
                self._cause = error
                answer = {"kind": "failed", "why": why(error)}
        self._take(self._core.step(id=id, **answer))

    def _send(self, id: dict, request: dict):
        self._text = ""
        pieces = None
        try:
            try:
                status, pieces = self._service(request["path"], request["body"])
                pieces = iter(pieces)
            except Exception as error:
                self._lose(id, error)
                return
            self._take(self._core.step("status", id=id, status=status))
            while True:
                # Only the service's own errors are a lost reply, and not those of `on_text`.
                try:
                    piece = next(pieces, None)
                except Exception as error:
                    self._lose(id, error)
                    return
                if piece is None:
                    break
                self._take(self._core.bytes(id, piece))
            self._take(self._core.step("end", id=id))
        finally:
            if hasattr(pieces, "close"):
                pieces.close()

    def _lose(self, id: dict, error: Exception):
        self._cause = error
        self._take(self._core.step("failed", id=id, why=why(error)))
