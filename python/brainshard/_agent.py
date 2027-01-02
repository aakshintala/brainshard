from collections import deque
import logging
import secrets
import threading

from . import _functions
from ._errors import Error, NotSaved, OpenFailed, TurnError, TurnFailed, TurnUnknown
from ._native import Conversation
from ._openai import OpenAI

PAGE = 256


def _show(name: str, error: Exception):
    logging.getLogger("brainshard").error("the function %s raised an error", name, exc_info=error)


def _why(error: Exception) -> str:
    return (str(error) or type(error).__name__).encode(errors="replace").decode()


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
        # A random number is one that no earlier conversation over this log had.
        self._core: Conversation | None = Conversation(secrets.randbits(63), model, reasons)
        self._go("open")
        if self._problem:
            self._drop()
            raise self._problem from self._cause
        if self._ended:
            self.resumed = self._ending() or self._text

    def ask(self, text: str) -> str:
        """Sends a message and returns the model's answer: what it says after its last function call.

        Raises TurnFailed or TurnUnknown if the turn ends that way, and NotSaved if it could not begin.
        """
        text.encode()
        if not self._busy.acquire(blocking=False):
            raise RuntimeError("the agent is busy with another message")
        try:
            if self._core is None:
                raise Error("the agent is closed; a new one can go on with the same log")
            self._go("message", text=text)
            problem = self._problem or self._ending()
            if problem:
                raise problem from self._cause
            return self._text
        finally:
            self._busy.release()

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
            while self._requests or self._calls:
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
                case "read" | "save" | "fetch" | "send" | "needs_instructions":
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
                case kind:
                    raise Error(f"the library said {kind}: {output.get('why', '')}")

    def _do(self, request: dict):
        if request["kind"] == "needs_instructions":
            self._take(self._core.step("start", instructions=self._instructions, functions=self._declared))
            return
        id = request["id"]
        if request["kind"] == "send":
            self._send(id, request)
            return
        try:
            match request["kind"]:
                case "read":
                    first = request["from"] - 1
                    answer = {"kind": "lines", "lines": [self.log[i] for i in range(first, min(first + PAGE, len(self.log)))]}
                case "fetch":
                    answer = {"kind": "lines", "lines": [self.log[entry - 1] for entry in request["entries"]]}
                case "save":
                    self.log.append(request["line"])
                    answer = {"kind": "saved"}
                case "run":
                    answer = {"kind": "result", "output": _functions.run(self._functions[request["name"]], request["arguments"])}
        except Exception as error:
            if request["kind"] == "run":
                answer = {"kind": "failed", "why": f"{type(error).__name__}: {_why(error)}"}
                self._on_function_error(request["name"], error)
            else:
                self._cause = error
                answer = {"kind": "failed", "why": _why(error)}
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
        self._take(self._core.step("failed", id=id, why=_why(error)))
