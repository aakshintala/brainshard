"""Throwaway: what went over the wire, both ways, as JSON lines that can be shown to others.

Sound becomes its byte count, ids are numbered anew, and values of headers and limits of the account are left out."""
import json
import os
import re
import time

ID_KEY = re.compile(r"^(id|.*_id|.*_key|.*identifier)$")
ID_TEXT = re.compile(r"\b(resp|item|event|call|sess|conv|msg|fc|rs|ig|req|org|proj|user|file|asst|run)([_-])(?=[A-Za-z0-9]*\d)[A-Za-z0-9]{8,}\b")
DARK = {"encrypted_content", "encrypted_edit_state", "expires_at", "created_at", "completed_at", "created"}


class Recorder:
    """It carries on a recording of an earlier life, whose ids it does not know and does not need."""

    def __init__(self, path, scrub):
        self.names, self.scrub = {}, scrub
        first = None
        if os.path.exists(path):
            with open(path) as f:
                n = f.readline()
            first = json.loads(n)["start"] if n.endswith("\n") else None
        self.fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        self.start = first or int(time.time() * 1000)
        self.life = f"{os.getpid()}"
        if first is None:
            self.put({"start": self.start, "about": "t is in ms from the start. Sound is a byte count. Ids are numbered anew in each life of the program."})
        else:
            self.note("the program was started again")

    def put(self, v):
        os.write(self.fd, self.scrub(json.dumps(v, ensure_ascii=False)).encode(errors="replace") + b"\n")

    def name(self, text):
        if text not in self.names:
            kind = re.match(r"[A-Za-z]+", text)
            kind = kind[0] if kind and ("_" in text or "-" in text) else "id"
            self.names[text] = f"{kind}_{sum(x.startswith(kind + '_') for x in self.names.values()) + 1}"
        return self.names[text]

    def mask(self, v, key=""):
        if isinstance(v, dict):
            if key == "rate_limits":
                return "<removed>"
            return {k: self.mask(x, k) for k, x in v.items()}
        if key == "rate_limits":
            return "<removed>"
        if isinstance(v, list):
            return [self.mask(x, key) for x in v]
        if v is None:
            return v
        if key in DARK:
            return "<removed>"
        if isinstance(v, str):
            if key == "b64_json":
                return {"base64_bytes": len(v)}
            # Our own names for requests mean something, and nothing about the account.
            if ID_KEY.match(key) and v and not v.startswith("ask_"):
                return self.name(v)
            return ID_TEXT.sub(lambda m: self.name(m[0]), v)
        return v

    def add(self, where, way, msg, **more):
        self.put({"t": int(time.time() * 1000) - self.start, "conn": where, "dir": way, "msg": self.mask(msg), **more})

    def note(self, text):
        self.put({"t": int(time.time() * 1000) - self.start, "conn": "", "dir": "note", "msg": text})

    def headers(self, h):
        keep = {"content-type", "content-length", "transfer-encoding"}
        return {k: v if k in keep else "<removed>" for k, v in h.items()}
