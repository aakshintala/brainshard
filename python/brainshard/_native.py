"""The C interface of native/brainshard.h."""
import ctypes
from ctypes import c_bool, c_char_p, c_int32, c_size_t, c_uint32, c_uint64
import json
from pathlib import Path
import sys
import threading
import weakref

from ._errors import Error, Fault

FAULT, OK = 0, 1

_lib = ctypes.CDLL(str(Path(__file__).with_name("libbrainshard.dylib" if sys.platform == "darwin" else "libbrainshard.so")))
for _name, _result, *_takes in (
    ("brainshard_new", c_uint64, c_uint64, c_char_p, c_size_t, c_bool),
    ("brainshard_step", c_uint32, c_uint64, c_char_p, c_size_t),
    ("brainshard_bytes", c_uint32, c_uint64, c_uint64, c_uint64, c_char_p, c_size_t),
    ("brainshard_output", c_uint64, c_uint64, c_char_p, c_size_t),
    ("brainshard_free", c_uint32, c_uint64),
    ("blood_last_trap_msg", c_char_p),
    ("blood_thread_enter", c_int32),
    ("blood_thread_leave", None),
):
    getattr(_lib, _name).restype = _result
    getattr(_lib, _name).argtypes = _takes


class _Visit:
    """Gives back what the library keeps for a thread when that thread ends, as its thread-local values go then."""

    def __init__(self):
        _lib.blood_thread_enter()

    def __del__(self, leave=_lib.blood_thread_leave):
        leave()


_local = threading.local()


def _enter():
    if threading.current_thread() is not threading.main_thread() and not hasattr(_local, "visit"):
        _local.visit = _Visit()


def _free(handle):
    _enter()
    _lib.brainshard_free(handle)


class Conversation:
    """One conversation. Calls on it must not overlap."""

    def __init__(self, run: int, model: str, reasons: bool):
        _enter()
        name = model.encode()
        self._handle = _lib.brainshard_new(run, name, len(name), reasons)
        if not self._handle:
            raise Error("the library can't make a conversation")
        self.free = weakref.finalize(self, _free, self._handle)

    def step(self, kind: str, **fields) -> list:
        text = json.dumps({"kind": kind, **fields}, separators=(",", ":")).encode()
        _enter()
        return self._outputs(_lib.brainshard_step(self._handle, text, len(text)))

    def bytes(self, id: dict, chunk: bytes) -> list:
        _enter()
        return self._outputs(_lib.brainshard_bytes(self._handle, id["run"], id["n"], chunk, len(chunk)))

    def _outputs(self, status: int) -> list:
        if status == FAULT:
            raise Fault((_lib.blood_last_trap_msg() or b"no reason given").decode(errors="replace"))
        if status != OK:
            raise Error(f"the library refused an input (status {status})")
        out = ctypes.create_string_buffer(_lib.brainshard_output(self._handle, None, 0))
        _lib.brainshard_output(self._handle, out, len(out))
        return json.loads(out.raw)
