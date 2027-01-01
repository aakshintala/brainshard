"""Throwaway: what `sim.World` does around a core, for Python, without waiting for anything.

It opens no socket and reads no clock. Whoever runs it does what `net` says, tells it what the
network did, and calls `tick` every 20 ms of its own time once `ready` says it may.

The world's time is counted in ticks, so the log does not depend on how fast the machine is:
a message sent at tick t arrives at t + 40, and a tick waits for what is due by then.
"""
import json
import time

import brainshard as bs

TICK, SAVE, STOP, NET, WORK, CONNECT = 20, 40, 20, 40, 3000, 100
TOOLS = [("weather", False), ("look", True)]


class Host:
    def __init__(self, lib, kind, script, name, tell=None):
        self.lib, self.kind, self.name, self.tell = lib, kind, name, tell
        self.events = [e for e in script["events"] if e["do"] in ("say", "stop", "kill", "close")]
        self.end = script["end"]
        self.core = bs.Core(lib, kind, TOOLS)
        self.now = 0
        self.disk, self.heard, self.last = [], {}, 0
        self.wrong, self.ended, self.done = [], "", False
        self.calls, self.longest, self.spent = 0, 0, 0
        self.net = []  # ("open", token) ("write", token, bytes) ("close", token)
        self.token = 0
        self.forget()
        self.feed(bs.OPEN)

    def forget(self):
        self.saving, self.queue, self.due, self.jobs = [], [], [], []
        self.unsaid, self.conn = False, 0
        self.hang_up()

    def hang_up(self):
        if getattr(self, "linked", None) is not None:
            self.net.append(("close", self.token))
        self.linked = None  # None, "dialling", "open" or "lost"
        self.hello, self.up, self.sends, self.asked, self.replies, self.part = True, False, [], [], {}, b""

    def feed(self, kind, a=0, b=0, text=b""):
        t = time.perf_counter_ns()
        outs = self.core.step(kind, a, b, text)
        took = time.perf_counter_ns() - t
        self.calls += 1
        self.spent += took
        self.longest = max(self.longest, took)
        if self.tell and outs:
            self.tell(outs)
        for o in outs:
            self.act(o)

    def act(self, o):
        match o:
            case ["save", n, text]:
                if n != len(self.disk) + len(self.saving) + 1:
                    self.wrong.append(f"save {n} out of order")
                self.saving.append((self.now + SAVE, n, text))
            case ["connect", n]:
                self.conn, self.token, self.linked = n, self.token + 1, "dialling"
                self.net.append(("open", self.token))
                self.due.append((self.now + CONNECT, bs.CONNECTED, n, 0))
            case ["hangup", n]:
                if n == self.conn:
                    self.conn = 0
                    self.hang_up()
            case ["send", n, text]:
                if n != self.conn:
                    self.wrong.append("sent on a dead connection")
                self.sends.append(text)
            case ["play", reply, ms]:
                self.queue.append([reply, ms])
            case ["stop_sound"]:
                self.queue = []
                self.due.append((self.now + STOP, bs.SOUND_STOPPED, self.last, self.heard.get(self.last, 0)))
            case ["run", call, _name, _args]:
                self.jobs.append((self.now + WORK, call))
            case ["cancel_run", call]:
                self.jobs = [j for j in self.jobs if j[1] != call]
            case ["ended", why]:
                self.ended = why
            case _:
                self.wrong.append(f"unknown request {o}")

    # What the network did.
    def opened(self, token):
        if token == self.token and self.linked == "dialling":
            self.linked = "open"

    def received(self, token, data):
        if token != self.token or self.linked != "open":
            return
        *lines, self.part = (self.part + data).split(b"\n")
        for line in lines:
            m = json.loads(line)
            self.replies[m["t"]] = m["msgs"]

    def closed(self, token):
        if token == self.token and self.linked:
            self.linked = "lost"

    # Time.
    def ready(self):
        """Is everything here that must be known before the next tick?"""
        if self.linked == "dialling":
            return all(at > self.now + TICK for at, kind, *_ in self.due if kind == bs.CONNECTED)
        return self.linked != "open" or all(t in self.replies or t > self.now for t in self.asked)

    def say_played(self):
        self.unsaid = False
        self.feed(bs.PLAYED, self.last, self.heard.get(self.last, 0))

    def play(self):
        left = TICK
        while left > 0 and self.queue:
            reply, ms = self.queue[0][0], min(left, self.queue[0][1])
            if reply != self.last and self.unsaid:
                self.say_played()
            self.heard[reply] = self.heard.get(reply, 0) + ms
            self.last, self.unsaid = reply, True
            left -= ms
            if ms == self.queue[0][1]:
                self.queue.pop(0)
            else:
                self.queue[0][1] -= ms
        if self.unsaid and (not self.queue or self.now % 200 == 0):
            self.say_played()

    def tick(self):
        self.now += TICK
        now = self.now
        self.play()
        while self.saving and self.saving[0][0] <= now:
            _, n, text = self.saving.pop(0)
            self.disk.append(text)
            self.feed(bs.SAVED, n)
        due, self.due = self.due, []
        for d in due:
            if d[0] > now:
                self.due.append(d)
            elif d[1] == bs.CONNECTED:
                if d[2] == self.conn:
                    self.up = True
                    self.feed(d[1], d[2])
            else:
                self.feed(*d[1:])
        jobs, self.jobs = self.jobs, []
        for j in jobs:
            if j[0] > now:
                self.jobs.append(j)
            else:
                self.feed(bs.RESULT, j[1], bs.IDLE, '{"temp_c":11}')
        for text in self.replies.pop(now - NET, []):
            self.feed(bs.MESSAGE, self.conn, 0, text)
        self.asked = [t for t in self.asked if t > now - NET]
        kill = None
        while self.events and self.events[0]["at"] <= now:
            e = self.events.pop(0)
            match e["do"]:
                case "say":
                    self.feed(bs.SAY, e["n"], 0, e["text"])
                case "stop":
                    self.feed(bs.STOP_NOW)
                case "close":
                    self.feed(bs.CLOSE)
                case "kill":
                    kill = e["n"]
        if self.up and self.linked == "open":
            self.send_frame()
        elif self.up and self.linked == "lost":
            # The world loses a connection between two ticks.
            n, self.conn = self.conn, 0
            self.hang_up()
            self.feed(bs.DROPPED, n)
        if kill is not None:
            self.restart(kill)
        if now >= self.end:
            self.done = True
            self.hang_up()
            self.core.free()

    def send_frame(self):
        frame = {"t": self.now, "send": self.sends}
        if self.hello:
            frame |= {"id": self.name, "gemini": self.kind == bs.GEMINI}
        self.hello, self.sends = False, []
        self.asked.append(self.now)
        self.net.append(("write", self.token, json.dumps(frame).encode() + b"\n"))

    def restart(self, landed):
        """The program dies. Only what is on disk is left."""
        self.disk += [text for _, _, text in self.saving[:landed]]
        self.forget()
        known = {r["ReplyBegan"]["reply"] for r in map(json.loads, self.disk) if "ReplyBegan" in r}
        self.heard = {n: ms for n, ms in self.heard.items() if n in known}
        self.last, self.ended = 0, ""
        self.core.free()
        self.core = bs.Core(self.lib, self.kind, TOOLS, "\n".join(self.disk).encode())
        self.feed(bs.OPEN)

    def take_net(self):
        net, self.net = self.net, []
        return net
