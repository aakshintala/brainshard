"""Throwaway: the live core in a Python program. Standard library only.

One Core is one conversation. `step` takes one input and returns what the core asks for.
ctypes lets go of the interpreter lock during every call.
"""
import ctypes
import json
import threading

OPEN, SAVED, SAVE_FAILED, CONNECTED, DROPPED, MESSAGE, PLAYED, SOUND_STOPPED, RESULT, SAY, STOP_NOW, CLOSE, STATE = range(13)
OPENAI, GEMINI, GAME_FLOW, GAME_CALLS = range(4)
IDLE, INTERRUPT, SILENT = range(3)
_WHY = {-1: "not a live handle", -2: "in use by another call", -3: "not an input", -4: "the last answer was not taken"}


class CoreError(Exception):
    def __init__(self, code, text):
        super().__init__(text)
        self.code = code


class Trapped(CoreError):
    """The core stopped on a fault of its own. Carry on from the log with a new Core."""


def load(path, loader=ctypes.CDLL):
    lib = loader(path)
    u32, u64, i64, size, text = ctypes.c_uint32, ctypes.c_uint64, ctypes.c_int64, ctypes.c_size_t, ctypes.c_char_p
    lib.bs_create.argtypes, lib.bs_create.restype = [u32, text, size, text, size], u64
    lib.bs_step.argtypes, lib.bs_step.restype = [u64, u32, u64, u64, text, size, text, size], i64
    lib.bs_take.argtypes, lib.bs_take.restype = [u64, text, size], i64
    lib.bs_free.argtypes, lib.bs_free.restype = [u64], u32
    lib.blood_last_trap_code.restype = ctypes.c_int32
    lib.blood_last_trap_msg.restype = ctypes.c_char_p
    return lib


_room = threading.local()  # One answer buffer for each thread: a second thread must not write over the first one's.


def _buffer(size=65536):
    if getattr(_room, "size", 0) < size:
        _room.buf, _room.size = ctypes.create_string_buffer(size), size
    return _room.buf


class Core:
    def __init__(self, lib, mode, tools=(), log=b""):
        t = json.dumps([{"name": n, "safe": s} for n, s in tools]).encode()
        self.lib, self.handle, self.dead = lib, 0, None
        self.handle = lib.bs_create(mode, t, len(t), log, len(log))
        if not self.handle:
            self._trap()
            raise CoreError(0, "the tools or the log could not be read")

    def _trap(self):
        code = self.lib.blood_last_trap_code()
        if code:
            # The library never lets go of this handle again. It would only say "in use".
            self.dead = code, (self.lib.blood_last_trap_msg() or b"?").decode(errors="replace")
            raise Trapped(*self.dead)

    def step(self, kind, a=0, b=0, text=b""):
        if isinstance(text, str):
            text = text.encode()
        if self.dead:
            raise Trapped(*self.dead)
        buf = _buffer()
        n = self.lib.bs_step(self.handle, kind, a, b, text, len(text), buf, _room.size)
        if n > _room.size:
            buf = _buffer(n)
            n = self.lib.bs_take(self.handle, buf, _room.size)
        if n <= 0:
            if n == 0:
                self._trap()
            raise CoreError(n, _WHY.get(n, "no answer"))
        return json.loads(ctypes.string_at(buf, n))

    def free(self):
        h, self.handle = self.handle, 0
        if self.dead:
            return  # Its memory is lost: there is no way to free it.
        if h and not self.lib.bs_free(h):
            self.handle = h
            raise CoreError(-2, "in use, or already gone")

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.free()
