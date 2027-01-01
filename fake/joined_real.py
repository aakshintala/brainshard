"""Throwaway: joined_real.py LIB LIBFAKE KIND SERVICE kill|measure|task COUNT SEED
kill: starts the real program, kills it (SIGKILL) at a random moment, starts it again on the same file, COUNT times, and then lets it finish.
Afterwards the log is held against the services' own records."""
import json
import os
import random
import signal
import socket
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace as Bag

from joined import *

lib, fake, kind, service, way, count, seed = sys.argv[1:8]
here = os.path.dirname(os.path.abspath(__file__))
d, count = random.Random(f"{kind}{seed}"), int(count)
shop = {"service": service, "think_ms": 1500, "queue_ms": 200, "price": 50}
cfg = {"shop": shop, "model": {"rounds": 400, "ms": [0, 0]}, "fn_ms": 0} if way == "task" else {"shop": shop, "model": {"ms": [50, 400]}}
server = subprocess.Popen([sys.executable, f"{here}/joined_server.py", fake, kind, json.dumps(cfg)], stdout=subprocess.PIPE, text=True)
try:
    port = server.stdout.readline().strip()
    with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as folder:
        log, heard = f"{folder}/log.jsonl", f"{folder}/heard"

        def start(*a):
            return subprocess.Popen([sys.executable, f"{here}/assistant.py", lib, port, folder, kind, service, *map(str, a)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

        def whole():
            lines = open(log, "rb").read().split(b"\n") if os.path.exists(log) else [b""]
            return lines[:-1], lines[-1]
        old = os.environ.get("LONG")
        if old:
            # Start from a long log, whose sounds nobody heard here.
            with open(log, "wb") as f:
                f.write(open(old, "rb").read())
            with open(heard, "w") as f:
                f.writelines(f"{v['reply']} {v['ms']}\n" for v in records(open(log, "rb"), "live", "ReplyHeard"))
        kills = halves = own = 0
        for i in range(count if way == "kill" else 0):
            p = start("talk", 999, f"{seed}-{i}")
            # Some of them while it is still starting.
            time.sleep(d.choice((d.uniform(0.05, 0.35), d.uniform(0.5, 4), d.uniform(0.5, 4))))
            if p.poll() is not None:
                print("it ended by itself:", p.communicate()[1][-600:])
                break
            n = len(whole()[0])
            p.send_signal(signal.SIGKILL)
            p.wait()
            p.stdout.close(), p.stderr.close()
            kills += 1
            lines, rest = whole()
            own += bool(rest)
            if lines and not rest and d.randrange(2):
                # The next entry, of which only the first part was written.
                half = lines[-1].replace(b'"n":%d,' % len(lines), b'"n":%d,' % (len(lines) + 1))[:d.randint(1, len(lines[-1]) - 1)]
                with open(log, "ab") as f:
                    f.write(half)
                halves += 1
            known = {v["reply"] for v in records(lines, "live", "ReplyBegan")}
            if os.path.exists(heard):
                keep = [x for x in open(heard) if x.endswith("\n") and int(x.split()[0]) in known]
                open(heard, "w").writelines(keep)
        p = start(*(("task",) if way == "task" else ("talk", 1 if way == "kill" else count, f"{seed}-last")))
        out, err = p.communicate(timeout=100)
        print(out.strip() or err[-1500:])
        s = socket.create_connection(("127.0.0.1", int(port)))
        s.sendall(b'["records"]\n')
        r = json.loads(s.makefile().readline())
        s.close()
        lines = whole()[0]
        truth = {}
        for x in open(heard) if os.path.exists(heard) else ():
            n, ms = map(int, x.split())
            truth[n] = ms
        outside = Bag(starts=r["starts"], ran=r["ran"], model=Bag(paid=r["paid"]), live=Bag(got=r["got"]))
        if old:
            errors = [x for x in r["errors"] if x != "conversation_already_has_active_response"]
            print(f"{kind} {service}, from a log of {sum(1 for _ in open(old))} entries: {len(lines)} now, {len(r['got'])} messages to the live service; errors {errors}")
            sys.exit()
        bad = faults(lines, outside, truth, told=way != "task")
        bad += [f"the live service: {e}" for e in r["errors"] if e not in ("conversation_already_has_active_response", "response_cancel_not_active")]
        names = [x for _, _, _, x, _ in parse(lines)]
        print(f"{kind} {service}: {kills} kills, {halves} half lines put there and {own} left by the kill itself, {names.count('Restarted')} 'Restarted' entries; {len(lines)} entries, {len(r['sold'])} jobs, {len(r['paid'])} model calls, {sum(x['name'] in UNSAFE for x in r['ran'])} unsafe runs,",
              f"{sum(v['how'] == 'unknown' for v in records(lines, 'turns', 'NoReply'))} model calls unknown, {sum(v['how'] == 'unknown' for v in records(lines, 'turns', 'Returned') + records(lines, 'live', 'Returned'))} calls unknown; faults: {bad}")
finally:
    server.terminate()
    server.wait()
