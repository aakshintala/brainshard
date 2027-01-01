"""Throwaway: what things cost, and the guard that keeps every run together under one limit.

The ledger is a file of JSON lines that every run and every restart shares. A line is written and made safe before the
money it speaks of can be spent. Whoever adds to it holds a lock, so two programs cannot both take the last cent.
All amounts are whole nano-dollars."""
import fcntl
import json
import os
import time

NANO = 10**9
CAP = 4 * NANO

# Dollars for a million tokens are 1000 nano-dollars a token. Read on 2027-01-01 at developers.openai.com/api/docs/pricing
LIVE_MODEL, IMAGE_MODEL, TEXT_MODEL, HEAR_MODEL = "gpt-realtime-2.1", "gpt-image-2.6-flare", "gpt-6-luna", "gpt-realtime-whisper"
LIVE = {"text": 4000, "audio": 32000, "image": 5000, "cached_text": 400, "cached_audio": 400, "cached_image": 500, "out_text": 24000, "out_audio": 64000}
TEXT = {"in": 100, "cached": 10, "written": 125, "out": 500}
IMAGE = {"text": 5000, "image": 8000, "out": 30000}
HEAR_SECOND = 283_334  # $0.017 a minute, rounded up
IMAGE_MOST = 2000  # Output tokens set aside for one picture. The published figure for ours is 664.
SPARE = 1500  # Tokens the service adds by itself: 343 were seen with one function and a short instruction.


def dollars(n):
    return f"${n / NANO:.4f}"


def n_of(v, *path):
    for k in path:
        v = v.get(k) if isinstance(v, dict) else None
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else 0


def reply_cost(u):
    """A live reply, from its usage report. Tokens the report does not explain count as the dearest kind."""
    i, o, cost = "input_token_details", "output_token_details", 0
    told = 0
    for kind in ("text", "audio", "image"):
        all_, old = n_of(u, i, f"{kind}_tokens"), n_of(u, i, "cached_tokens_details", f"{kind}_tokens")
        old = min(old, all_)
        told += all_
        cost += (all_ - old) * LIVE[kind] + old * LIVE[f"cached_{kind}"]
    cost += max(0, n_of(u, "input_tokens") - told) * LIVE["audio"]
    words, sound = n_of(u, o, "text_tokens"), n_of(u, o, "audio_tokens")
    return cost + words * LIVE["out_text"] + sound * LIVE["out_audio"] + max(0, n_of(u, "output_tokens") - words - sound) * LIVE["out_audio"]


def text_cost(u):
    old, new = n_of(u, "input_tokens_details", "cached_tokens"), n_of(u, "input_tokens_details", "cache_write_tokens")
    rest = max(0, n_of(u, "input_tokens") - old - new)
    return rest * TEXT["in"] + old * TEXT["cached"] + new * TEXT["written"] + n_of(u, "output_tokens") * TEXT["out"]


def image_cost(u):
    seen = n_of(u, "input_tokens_details", "image_tokens")
    return max(0, n_of(u, "input_tokens") - seen) * IMAGE["text"] + seen * IMAGE["image"] + n_of(u, "output_tokens") * IMAGE["out"]


# The most a request can cost. A token is at least one byte, so the bytes of a request are never fewer than its tokens.
def text_worst(body_bytes, most):
    return (body_bytes + SPARE) * TEXT["written"] + most * TEXT["out"]


def image_worst(body_bytes):
    return (body_bytes + SPARE) * IMAGE["text"] + IMAGE_MOST * IMAGE["out"]


def reply_worst(sound_tokens, text_bytes, setup_bytes, most, keep):
    """`keep` is how many tokens of conversation the service was told to reread at most, beside what it was set up with."""
    total = sound_tokens + text_bytes + setup_bytes + SPARE
    if keep:
        total = min(total, keep + setup_bytes + SPARE)
    sound = min(sound_tokens, total)
    return sound * LIVE["audio"] + (total - sound) * LIVE["text"] + most * LIVE["out_audio"]


def hear_worst(ms):
    return (ms // 1000 + 3) * HEAR_SECOND


class Refused(Exception):
    """The guard said no. Nothing was sent."""


class BadLedger(Exception):
    pass


class Ledger:
    def __init__(self, path, cap=CAP, tag=""):
        if not 0 < cap <= CAP:
            raise BadLedger("the limit can be lowered and not raised")
        self.path, self.cap, self.at, self.open, self.spent = path, cap, 0, {}, 0
        self.run, self.count = f"{time.time_ns():x}-{os.getpid()}", 0
        # Each run of a scene has a tag, which a restart of it keeps. `tags` is whose each reservation is, and `by` what each tag spent.
        self.tag, self.tags, self.by = tag, {}, {}
        try:
            self.fd = os.open(path, os.O_RDWR | os.O_APPEND)
        except FileNotFoundError:
            raise BadLedger("there is no ledger at that path. Make one, once, with the `ledger` command") from None
        with self:
            pass

    @staticmethod
    def create(path):
        fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_APPEND, 0o600)
        os.write(fd, b'{"ledger":1,"unit":"nano-dollars"}\n')
        os.fsync(fd)
        os.close(fd)
        d = os.open(os.path.dirname(os.path.abspath(path)), os.O_RDONLY)
        os.fsync(d)
        os.close(d)

    # Inside `with`, no other program can write, and everything written is known.
    def __enter__(self):
        fcntl.flock(self.fd, fcntl.LOCK_EX)
        try:
            self.read()
        except BaseException:
            fcntl.flock(self.fd, fcntl.LOCK_UN)
            raise
        return self

    def __exit__(self, *_):
        fcntl.flock(self.fd, fcntl.LOCK_UN)

    def read(self):
        data = b""
        while p := os.pread(self.fd, 1 << 20, self.at + len(data)):
            data += p
        whole = data.rfind(b"\n") + 1
        if whole < len(data):
            # A program was killed while it wrote this. It had not been made safe, so nothing was spent on it.
            os.ftruncate(self.fd, self.at + whole)
            os.fsync(self.fd)
        for line in data[:whole].splitlines():
            try:
                v = json.loads(line)
                self.take(v)
            except (ValueError, KeyError, TypeError, AttributeError):
                raise BadLedger("a line of the ledger cannot be read, so what was spent is not known") from None
        self.at += whole
        if self.at == 0:
            raise BadLedger("the ledger is empty. It has lost its first line")

    def take(self, v):
        if "ledger" in v:
            return
        do, x, n = v["do"], v["id"], v.get("nano", 0)
        if not isinstance(n, int) or n < 0:
            raise ValueError
        if do == "reserve":
            self.open[x], self.tags[x] = n, v.get("tag", "")
        elif do == "raise":
            self.open[x] = max(n, self.open[x])
        elif do == "settle":
            self.open.pop(x)
            self.spent += n
            self.by[self.tags[x]] = self.by.get(self.tags[x], 0) + n
        elif do == "release":
            self.open.pop(x)
        else:
            raise ValueError

    def write(self, **v):
        line = json.dumps({"at": int(time.time() * 1000), **v}).encode() + b"\n"
        if os.write(self.fd, line) != len(line):
            raise BadLedger("the ledger could not be written")
        os.fsync(self.fd)
        self.at += len(line)
        self.take(v)

    @property
    def held(self):
        return sum(self.open.values())

    def room(self, nano):
        """Would this be allowed now? It sets nothing aside."""
        with self:
            return self.spent + self.held + nano <= self.cap

    def no(self, what, nano):
        return Refused(f"{what} could cost {dollars(nano)}; spent {dollars(self.spent)}, set aside {dollars(self.held)}, limit {dollars(self.cap)}")

    def reserve(self, what, nano, force=False):
        """`force` is only for what has begun already without our leave. It is written down whatever the limit says."""
        with self:
            if not force and self.spent + self.held + nano > self.cap:
                raise self.no(what, nano)
            self.count += 1
            x = f"{self.run}-{self.count}"
            self.write(do="reserve", id=x, nano=nano, what=what, tag=self.tag, **({"forced": True} if force else {}))
            return x

    def lift(self, x, nano, what="more input"):
        with self:
            more = nano - self.open[x]
            if more <= 0:
                return
            if self.spent + self.held + more > self.cap:
                raise self.no(what, more)
            self.write(do="raise", id=x, nano=nano)

    def settle(self, x, nano, **why):
        with self:
            over = nano > self.open[x]
            self.write(do="settle", id=x, nano=nano, **why, **({"over": True} if over else {}))

    def release(self, x, why):
        with self:
            self.write(do="release", id=x, why=why)

    def left(self):
        """What this scene set aside and never heard of again."""
        return sum(n for x, n in self.open.items() if self.tags[x] == self.tag)
