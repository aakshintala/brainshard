from collections import deque
from dataclasses import dataclass
from decimal import Decimal
import secrets
import threading
import time

from . import _media
from ._errors import CallCancelled, CallError, CallFailed, CallLost, CallUnknown, Error, NotSaved, OpenFailed
from ._host import UNSUPPORTED, use_log, why
from ._media import Media
from ._native import Conversation
from ._openai import OpenAI

ENDINGS = {"failed": CallFailed, "cancelled": CallCancelled, "lost": CallLost, "unknown": CallUnknown}
#: What the core refuses because of how the call was written, or what it was given.
MISTAKES = {
    "no_name": "the call needs a name",
    "no_voice": "speech needs a voice",
    "no_sound": "a transcript needs a sound of a known kind",
    "no_instructions": "the service takes no instructions for this",
    "bad_name": "with job rules, a name can have only letters, digits, _ and -, and 200 of them",
    "no_job": "the call is no job that was sent",
    "other_job": "the message is about another job",
    "bad_notice": "the message does not say that a job is over",
    "not_sent": "nothing was sent, so there is no cost",
    "no_figures": "there is no figure in it",
}


@dataclass(frozen=True)
class JobRules:
    """What a service promises about its jobs. OpenAI promises none of it. A promise that it does not keep can pay for
    a job twice.

    finds: a job can be looked up by the name of its call.
    refuses_used_names: it refuses to start a job whose name was used before.
    same_key_seconds: for so long, another start with the same name is the same job, and is paid for once.
    cancels: it can be asked to cancel a job, and that never deletes a result.
    """
    finds: bool = False
    refuses_used_names: bool = False
    same_key_seconds: int | None = None
    cancels: bool = False


@dataclass(frozen=True)
class Figures:
    """What a call used or costs: `tokens` as (input, output), and `price` in `currency`, to nine decimal places."""
    tokens: tuple[int, int] | None = None
    price: Decimal | None = None
    currency: str = "USD"

    def _wire(self) -> dict:
        wire = {}
        if self.tokens is not None:
            wire["tokens"] = {"input": self.tokens[0], "output": self.tokens[1]}
        if self.price is not None:
            billionths = Decimal(self.price) * 10**9
            if billionths < 0 or billionths != int(billionths):
                raise ValueError("a price can't be negative or have more than nine decimal places")
            wire["price"] = {"billionths": int(billionths), "currency": self.currency}
        return wire


@dataclass(frozen=True)
class Cost:
    """What is known of the cost. basis: "nothing", "given", "estimated" or "unknown". saved: whether the log has it."""
    basis: str
    figures: Figures | None
    saved: bool


@dataclass(frozen=True)
class Result:
    """What a call made. If it is not `saved`, the log lacks it, and opening the log again can tell another ending."""
    text: str
    media: tuple[Media, ...]
    saved: bool


class Call:
    """One call to one model, with no loop. It has a log of its own, and begins with the first `result` or `check`.

    name: your own name for it, which no other call of the account has.
    makes: "text", "image", "speech" (needs `voice`), "transcript" (needs `sound`, as bytes) or "video", which the
        service runs as a job.
    jobs: a JobRules, for a service that promises more than OpenAI.
    estimate: a Figures, which stands as the cost until somebody gives a figure.
    log: as for an Agent. With a log that is not empty, the call goes on where it stopped: what was sent is not sent
        again, unless the job rules make that safe.
    media: a dict, or anything that takes `media[id] = data` and gives `media[id]`. Setting returns once the data is
        safe. By default a new dict, which is gone when the program ends.
    service: as for an Agent. For a call that makes something, `body` can also be None, to get `path`, or a Form.
    on_text: called with each piece of text as the model says it.

    Any thread can use it. One of them at a time does the work, and the others wait for it, but `cancel` does not.
    """

    def __init__(self, *, name: str, model: str, text: str = "", instructions: str = "", makes: str = "text",
                 voice: str = "", sound: bytes | None = None, jobs: JobRules | None = None, estimate: Figures | None = None,
                 log=None, media=None, service=None, on_text=None):
        if makes not in ("text", "image", "speech", "transcript", "video"):
            raise ValueError(f"makes can't be {makes!r}")
        if (sound is not None) != (makes == "transcript") or bool(voice) != (makes == "speech"):
            raise ValueError("a transcript needs a sound, speech needs a voice, and nothing else takes one")
        self.name = name
        self.log = [] if log is None else log
        self.media = {} if media is None else media
        #: The service's id for the job, once it has said that it runs the call as one.
        self.job: str | None = None
        #: The service's own figure, in percent.
        self.progress: int | None = None
        #: What went wrong when the job was last looked at, or "". The next look tries again.
        self.problem = ""
        self.cost: Cost | None = None
        #: What came of asking the service to cancel: "accepted", "refused", "too_late" or "unsupported".
        self.cancel_answer: str | None = None
        self._call = {"name": name, "model": model, "instructions": instructions, "text": text}
        if jobs:
            self._call["jobs"] = {key: value for key, value in vars(jobs).items() if value is not None}
        if estimate:
            self._call["estimate"] = estimate._wire()
        self._makes, self._voice, self._sound = makes, voice, sound
        self._service = OpenAI() if service is None else service
        self._on_text = on_text
        self._working, self._worker = threading.Lock(), None
        #: Inputs from the app, for whichever thread does the work.
        self._inbox, self._requests = deque(), deque()
        self._opened = self._made = self._reopened = self._cancelled = False
        self._ended: dict | None = None
        self._over = threading.Event()
        self._error: Exception | None = None
        self._cause: Exception | None = None
        self._core: Conversation | None = Conversation(secrets.randbits(63), "", False)

    def result(self, timeout: float | None = None, every: float = 10) -> Result:
        """Makes the call and returns what came of it. It looks at a job every `every` seconds.

        Raises CallFailed, CallCancelled, CallLost or CallUnknown if it ended that way, NotSaved if nothing was sent
        because the log did not take the call, and TimeoutError if a job is not over after `timeout` seconds. The job
        then goes on, and `result` can be called again.
        """
        until = None if timeout is None else time.monotonic() + timeout
        begun = self._made
        over = self.check()
        # What a log holds of a job can be old, so the first look comes at once.
        pause = 0 if self._reopened and not begun else every
        while not over:
            if until is not None:
                left = until - time.monotonic()
                if left <= 0:
                    raise TimeoutError(f"the job of {self.name} is not over")
                pause = min(pause, left)
            self._over.wait(pause)
            pause = every
            over = self.check()
        if self._ended["how"] == "done":
            return Result(self._ended["text"], self._media(), self._ended["saved"])
        raise ENDINGS[self._ended["how"]](self._ended["why"], self._media(), self._ended["saved"]) from self._cause

    def check(self) -> bool:
        """Begins the call, or looks at its job once. Returns whether the call is over."""
        with self._work():
            if self._ended is None:
                self._begin() or self._go({"kind": "check"})
            return self._ended is not None

    def told(self, message: str) -> bool:
        """The same, because the service's webhook sent `message`. Check its signature first.

        Raises ValueError if the message is about another job, or does not say that a job is over.
        """
        with self._work():
            self._begin()
            if self._ended is None:
                self._go({"kind": "told", "message": message})
            return self._ended is not None

    def cancel(self):
        """Gives the call up. `result` then says how it ended: a call that is over, or a job that goes on, can still be
        done and cost money.

        If another thread does the work, this returns at once, and that thread gives the call up when the next piece
        of the reply comes. Raises NotSaved if the log did not take it, so that nothing was asked of the service.
        """
        if not self._made:
            raise RuntimeError("the call has not begun")
        self._inbox.append({"kind": "cancel"})
        self._serve()

    def add_cost(self, figures: Figures):
        """Says what the call cost, as your bill or the service does. It can come at any time after it was sent."""
        given = {"kind": "cost_known", "figures": figures._wire()}
        with self._work():
            self._begin()
            self._go(given)

    def close(self):
        """Frees the call. The log stays."""
        with self._work(closed=True):
            self._drop()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def _media(self):
        return tuple(Media(**media) for media in self._ended["media"])

    def _work(self, closed=False):
        return _Work(self, closed)

    def _serve(self):
        """Gives the core what is in the inbox, unless another thread does the work and will."""
        while self._inbox and self._working.acquire(blocking=False):
            self._worker = threading.get_ident()
            try:
                if self._core is None:
                    self._inbox.clear()
                    return
                self._go()
            finally:
                self._worker = None
                self._working.release()

    def _drop(self):
        if self._core:
            self._core.free()
            self._core = None
        self._over.set()

    def _begin(self) -> bool:
        """Opens the log and makes the call, as far as that is still to be done. Returns whether anything was."""
        if self._made:
            return False
        if not self._opened:
            self._go({"kind": "open"})
        if not self._made:
            call = dict(self._call)
            match self._makes:
                case "text":
                    pass
                case "speech":
                    call["makes"] = {"kind": "speech", "voice": self._voice}
                case "transcript":
                    call["makes"] = {"kind": "transcript", "sound": _media.store(self.media, self._sound)}
                case kind:
                    call["makes"] = {"kind": kind}
            self._go({"kind": "make", "call": call})
        return True

    def _go(self, first: dict | None = None):
        """Gives the core an input and does all that it asks for, until the call is over or its job waits."""
        self._error = None
        try:
            if first:
                self._give(first)
            while self._inbox or self._requests:
                self._hear_app()
                if self._requests:
                    self._do(self._requests.popleft())
        except BaseException:
            self._drop()
            raise
        if self._error:
            raise self._error from self._cause

    def _hear_app(self):
        while self._inbox:
            given = self._inbox.popleft()
            self._cancelled |= given["kind"] == "cancel"
            self._give(given)

    def _give(self, given: dict):
        self._take(self._core.step(**given))

    def _take(self, outputs: list):
        for output in outputs:
            match output["kind"]:
                case "needs_call":
                    self._opened = True
                case "made":
                    self._made = True
                case "opened":
                    if output["name"] != self.name:
                        raise ValueError(f"the log holds another call: {output['name']}")
                    self._opened = self._made = self._reopened = True
                case "make_failed":
                    self._error = NotSaved(output["why"])
                case "started":
                    self.job = output["job"]
                case "waiting":
                    self.progress, self.problem = output["progress"], output["why"]
                case "ready":
                    self.problem = ""
                case "given_up":
                    if not output["saved"]:
                        self._error = NotSaved(output["why"])
                case "cancel_answered":
                    self.cancel_answer = output["how"]
                case "text":
                    if self._on_text:
                        self._on_text(output["text"])
                case "ended":
                    self._ended = output
                    self._over.set()
                case "cost":
                    self.cost = _cost(output)
                case "open_failed":
                    self._error = OpenFailed(output["why"])
                case "log_refused":
                    self._error = OpenFailed(f"entry {output['entry']}: {output['why']}")
                case "refused":
                    # The others come from a cancel or a look that is no longer needed.
                    if output["why"] in MISTAKES:
                        self._error = ValueError(MISTAKES[output["why"]])
                case _:
                    self._requests.append(output)

    def _do(self, request: dict):
        id = request["id"]
        kind = request["kind"]
        if kind in UNSUPPORTED:
            self._give({"kind": "failed", "id": id, "why": UNSUPPORTED[kind]})
        elif kind == "clock":
            self._give({"kind": "time_is", "id": id, "seconds": int(time.time())})
        elif kind in ("send", "send_media", "get"):
            self._send(id, request)
        else:
            try:
                answer = use_log(self.log, request)
            except Exception as error:
                self._lose(id, error)
            else:
                self._give({"id": id, **answer})

    def _send(self, id: dict, request: dict):
        keep = request.get("keep", {"kind": "nothing"})
        pieces = None
        try:
            try:
                status, pieces = self._service(request["path"], self._body(request))
                pieces = iter(pieces)
            except Exception as error:
                self._lose(id, error)
                return
            self._give({"kind": "status", "id": id, "status": status})
            whole = bytearray() if keep["kind"] != "nothing" and 200 <= status < 300 else None
            while True:
                self._hear_app()
                # A job goes on whatever becomes of this connection, and the reply says what it is called.
                if self._cancelled and self._makes != "video":
                    return
                # Only the service's own errors are a lost reply, and not those of `on_text`.
                try:
                    piece = next(pieces, None)
                except Exception as error:
                    self._lose(id, error)
                    return
                if piece is None:
                    break
                if whole is None:
                    self._take(self._core.bytes(id, piece))
                else:
                    whole += piece
            if whole is None or self._keep(id, keep, bytes(whole)):
                self._give({"kind": "end", "id": id})
        finally:
            if hasattr(pieces, "close"):
                pieces.close()

    def _body(self, request: dict):
        if request["kind"] == "get":
            return None
        body = request["body"]
        if isinstance(body, str):
            return body
        if body["kind"] == "json":
            return body["body"]
        sound = body["media"]
        return _media.Form([(field["name"], field["value"]) for field in body["fields"]], sound["media_type"], self.media[sound["id"]])

    def _keep(self, id: dict, keep: dict, body: bytes) -> bool:
        """Stores what the core must not see, and gives it the rest. Returns whether the reply still needs its end."""
        rest, found = b"", [body] if body else []
        if keep["kind"] == "base64":
            try:
                rest, found = _media.take_out(body, keep["field"])
            except ValueError:
                # It is no JSON, or there is no base64 in it. The core says what that means.
                rest, found = body, []
        for data in found:
            try:
                stored = _media.store(self.media, data)
            except Exception as error:
                self._cause = error
                self._give({"kind": "not_stored", "id": id, "why": why(error)})
                break
            self._give({"kind": "stored", "id": id, "media": stored})
        if rest:
            self._take(self._core.bytes(id, rest))
        return keep["kind"] == "base64" or not found

    def _lose(self, id: dict, error: Exception):
        self._cause = error
        self._give({"kind": "failed", "id": id, "why": why(error)})


class _Work:
    """The right to do the work, for one thread at a time."""

    def __init__(self, call: Call, closed: bool):
        self._call, self._closed = call, closed

    def __enter__(self):
        call = self._call
        if call._worker == threading.get_ident():
            raise RuntimeError("the call is busy; in on_text, only cancel can be used")
        call._working.acquire()
        if call._core is None and not self._closed and call._ended is None:
            call._working.release()
            raise Error("the call is closed; a new one can go on with the same log")
        call._worker = threading.get_ident()

    def __exit__(self, *_):
        self._call._worker = None
        self._call._working.release()
        # A cancel can have come just before the release.
        self._call._serve()


def _cost(output: dict) -> Cost:
    figures = output["cost"]["figures"]
    if figures:
        tokens, price = figures.get("tokens"), figures.get("price")
        figures = Figures(
            tokens and (tokens["input"], tokens["output"]),
            Decimal(price["billionths"]) / 10**9 if price else None,
            price["currency"] if price else "USD",
        )
    return Cost(output["cost"]["basis"], figures, output["saved"])
