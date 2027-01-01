"""Throwaway: holds our log against the recording of what really went over the wire. The two are written by different code.

A life that was killed may have recorded a little that its log never got to. Nothing else may differ."""
import json
import os

import money
from record import ID_TEXT
from wire import LOOKS_LIKE_KEY


def lines(path):
    if not os.path.exists(path):
        return []
    return [json.loads(x) for x in open(path, encoding="utf-8", errors="replace").read().split("\n")[:-1] if x]


def recording(folder):
    return lines(os.path.join(folder, "recording.jsonl"))


def sent(folder, kind, text=""):
    return sum(x.get("dir") == "out" and isinstance(x["msg"], dict) and x["msg"].get("type") == kind and text in json.dumps(x["msg"]) for x in recording(folder))


def prefix(folder):
    first = next(iter(lines(os.path.join(folder, "log.jsonl"))), {})
    name = first.get("log", {}).get("name", "")
    return int(name[1:]) if name[:1] == "h" and name[1:].isdigit() else 0


def log_lives(folder, made_up):
    """For each life of the program, its entries: (number, whose, kind, name, fields)."""
    lives = [[]]
    for i, e in enumerate(lines(os.path.join(folder, "log.jsonl"))):
        if e["n"] != i + 1:
            raise ValueError(f"entry {i + 1} has the number {e['n']}")
        if i < made_up:
            continue
        for kind in ("live", "one", "turns"):
            if kind in e:
                r = e[kind]
                name, v = (r, {}) if isinstance(r, str) else next(iter(r.items()))
                if (kind, name) == ("live", "Restarted") and not (made_up and len(lives) == 1 and not lives[0]):
                    lives.append([])
                lives[-1].append((e["n"], e.get("of", 0), kind, name, v))
    return lives


def wire_lives(rec):
    """The same for the recording: replies, calls, words and requests, in the order they came."""
    out = {}
    for x in rec:
        if "conn" not in x or not x["conn"]:
            continue
        pid, _, conn = x["conn"].partition("-")
        w = out.setdefault(pid, {"replies": [], "by": {}, "calls": [], "words": [], "http": {}, "cuts": [], "cut_ok": 0, "results": [], "bad_cuts": 0, "texts": [], "waiting": []})
        m = x["msg"]
        if "http" in conn:
            h = w["http"].setdefault(conn, {"path": "", "status": None, "msg": None})
            if x["dir"] == "out":
                h["path"] = x["http"].split(" ")[1]
            else:
                h["status"], h["msg"] = x["status"], m
            continue
        if not isinstance(m, dict):
            continue
        t, r = m.get("type"), None
        if t == "response.created":
            r = {"parts": {}, "done": None, "conn": conn, "t": x["t"]}
            w["replies"].append(r)
            w["by"][conn, m["response"]["id"]] = r
        elif t == "response.done":
            w["by"][conn, m["response"]["id"]]["done"] = m["response"]
        elif t in ("response.output_audio.delta", "response.output_audio_transcript.delta"):
            p = w["by"][conn, m["response_id"]]["parts"].setdefault(m["item_id"], {"bytes": 0, "text": "", "cut": None})
            if t.endswith("audio.delta"):
                p["bytes"] += m["delta"]["audio_bytes"]
            else:
                p["text"] += m["delta"]
        elif t == "response.function_call_arguments.done":
            w["calls"].append((conn, m["call_id"], m["name"], m["arguments"]))
        elif t == "conversation.item.input_audio_transcription.completed":
            w["words"].append((m["transcript"], m.get("usage")))
        elif t == "conversation.item.truncate":
            w["cuts"].append((conn, m["item_id"]))
            for r in w["replies"]:
                if r["conn"] == conn and m["item_id"] in r["parts"]:
                    r["parts"][m["item_id"]]["cut"] = m["audio_end_ms"]
        elif t == "conversation.item.truncated":
            w["cut_ok"] += 1
        elif t == "error" and (m.get("error") or {}).get("code") == "invalid_value":
            w["bad_cuts"] += 1
        elif t == "conversation.item.create":
            if m["item"]["type"] == "function_call_output":
                w["results"].append((conn, m["item"]["call_id"]))
            else:
                w["texts"].append(json.dumps(m["item"]))
    return list(out.values())


def near(n):
    return f"{n[0]}" if n else ""


def compare(folder, ledger, made_up=0):
    rec = recording(folder)
    try:
        log = log_lives(folder, made_up)
    except ValueError as e:
        return [("the log is whole", False, str(e))]
    wires = wire_lives(rec)
    wrong = {k: [] for k in ("replies", "usage", "text", "words", "heard", "cuts", "calls", "twice", "money", "hidden")}
    if len(wires) != len(log):
        wrong["replies"].append(f"{len(log)} lives in the log and {len(wires)} in the recording")
    heard = {}
    path = os.path.join(folder, "heard")
    for x in open(path) if os.path.exists(path) else ():
        if x.endswith("\n"):
            n, ms = map(int, x.split())
            heard[n] = ms
    everything = [x for life in log for x in life]
    ends = {}
    for n, of, kind, name, v in everything:
        if kind == "live" and name in ("Used", "ReplyMade", "ReplyHeard") and v["reply"]:
            ends.setdefault(v["reply"], {}).setdefault(name, []).append(v)
    for i, (life, w) in enumerate(zip(log, wires)):
        killed = i + 1 < len(log)
        began = [v["reply"] for _, _, k, x, v in life if (k, x) == ("live", "ReplyBegan")]
        if not (len(began) == len(w["replies"]) or killed and len(began) + 1 == len(w["replies"])):
            wrong["replies"].append(f"{len(began)} replies in the log and {len(w['replies'])} in the recording")
        for n, r in zip(began, w["replies"]):
            e = ends.get(n, {})
            if {k: len(x) for k, x in e.items()} != {"Used": 1, "ReplyMade": 1, "ReplyHeard": 1}:
                wrong["replies"].append(f"reply {n} has the endings { {k: len(x) for k, x in e.items()} }")
                continue
            used, made, ear = e["Used"][0], e["ReplyMade"][0], e["ReplyHeard"][0]
            u = (r["done"] or {}).get("usage")
            want = (u["input_tokens"], u["output_tokens"], True) if u else (0, 0, False)
            crashed = made["how"] == "lost" and killed
            if (used["input"], used["output"], used["known"]) != want and not (crashed and not used["known"]):
                wrong["usage"].append(f"reply {n}: {used} and {want}")
            parts = list(r["parts"].values())
            text, ms = "".join(p["text"] for p in parts), sum(p["bytes"] // 48 for p in parts)
            if made["text"] != text and not (crashed and text.startswith(made["text"])):
                wrong["text"].append(f"reply {n}: {made['text'][:60]!r} and {text[:60]!r}")
            if r["done"] and "".join(c.get("transcript") or "" for o in r["done"]["output"] for c in o.get("content", ())) != text:
                wrong["text"].append(f"reply {n}: the service's own last word is another")
            if made["ms"] > ms or made["ms"] != ms and ear["why"] == "all":
                wrong["heard"].append(f"reply {n}: {made['ms']} ms made in the log, {ms} came")
            if ear["ms"] > made["ms"] and not crashed or ear["ms"] > heard.get(n, 0) or ear["exact"] and ear["ms"] != heard.get(n, 0) or ear["why"] == "all" and ear["ms"] != ms:
                wrong["heard"].append(f"reply {n}: {ear['ms']} ms heard ({ear['why']}), {made['ms']} made, {heard.get(n, 0)} played")
            told = [p for p in parts if p["cut"] is not None]
            if told and sum(p["bytes"] // 48 if p["cut"] is None else p["cut"] for p in parts) != ear["ms"]:
                wrong["cuts"].append(f"reply {n}: the service was told of another position than {ear['ms']} ms")
            if not told and ear["why"] in ("person", "app", "news", "result") and ear["ms"] < ms:
                wrong["cuts"].append(f"reply {n} was cut at {ear['ms']} ms and the service was not told")
        said = [v["text"] for _, _, k, x, v in life if (k, x) == ("live", "PersonSaid")]
        came = [x for x, _ in w["words"]]
        if said != came and not (killed and came[:len(said)] == said):
            wrong["words"].append(f"{said} and {came}")
        if w["cut_ok"] + w["bad_cuts"] > len(w["cuts"]) or w["bad_cuts"]:
            wrong["cuts"].append(f"{len(w['cuts'])} positions sent, {w['cut_ok']} confirmed, {w['bad_cuts']} refused")
        called = [(v["name"], v["args"]) for _, _, k, x, v in life if (k, x) == ("live", "Called")]
        asked = [(a, b) for _, _, a, b in w["calls"]]
        if called != asked and not (killed and asked[:len(called)] == called):
            wrong["calls"].append(f"{called} in the log and {asked} in the recording")
        if len(set(w["results"])) != len(w["results"]):
            wrong["calls"].append("a result was given twice under one id")
        # The second agent and the picture, in the order they were sent.
        for path, kind, start in (("/responses", "turns", "Asking"), ("/images/generations", "one", "Starting")):
            posts = [h for h in w["http"].values() if h["path"] == path]
            if path == "/responses":
                # One scene also sends a faulty request of its own. It is not the core's.
                posts = [h for h in posts if h["status"] != 400]
            began = [(of, v.get("ask")) for _, of, k, x, v in life if (k, x) == (kind, start)]
            unsent = sum(v.get("how") == "not sent" for _, _, k, x, v in life if (k, x) == ("turns", "NoReply")) if kind == "turns" else sum("never sent" in v["why"] for _, _, k, x, v in life if (k, x) == ("one", "Ended"))
            if len(posts) > len(began) - unsent or len(posts) < len(began) - unsent and not killed:
                wrong["twice"].append(f"{len(posts)} requests to {path} and {len(began) - unsent} in the log")
            a = sorted((h["msg"]["usage"]["input_tokens"], h["msg"]["usage"]["output_tokens"]) for h in posts if isinstance(h["msg"], dict) and h["msg"].get("usage"))
            b = sorted([(v["input"], v["output"]) for _, _, k, x, v in life if (k, x) == ("turns", "Replied") and v["known"]] + [tuple(v["used"]) for _, _, k, x, v in life if (k, x) == ("turns", "NoReply") and v.get("used")]
                       if kind == "turns" else [(v["input"], v["output"]) for _, _, k, x, v in life if (k, x) == ("one", "Used")])
            if a != b and not (killed and all(x in a for x in b)):
                wrong["usage"].append(f"{path}: {b} in the log and {a} in the recording")
    # Over all lives: one result for each call, and nothing run twice.
    for who, called, back in (("live", "Called", "Returned"), ("turns", "Replied", "Returned")):
        calls, results = [], []
        for _, of, k, x, v in everything:
            if k == who and x == called:
                calls += [(of, c["call"]) for c in v["calls"]] if who == "turns" else [(of, v["call"])]
            if k == who and x == back:
                results.append((of, v["call"]))
        if sorted(calls) != sorted(results):
            wrong["calls"].append(f"{who}: calls {calls}, results {results}")
    given = {c for w in wires for _, c in w["results"]}
    later = " ".join(t for w in wires for t in w["texts"])
    for w in wires:
        for _, c, name, _ in w["calls"]:
            if c not in given and f"you called {name}" not in later and not (w is not wires[-1]):
                wrong["calls"].append(f"the service was never given the result of {name}")
    once = set()
    for x in lines(os.path.join(folder, "ran.jsonl")):
        key = (x["who"], x["name"])
        if key in once and x["name"] != "look_up":
            wrong["twice"].append(f"{key} ran twice")
        once.add(key)
    notes = sum(x["name"] == "write_note" for x in lines(os.path.join(folder, "ran.jsonl")))
    wanted = sum(o.get("name") == "write_note" for w in wires for h in w["http"].values() if isinstance(h["msg"], dict) for o in h["msg"].get("output") or () if isinstance(o, dict))
    if notes > wanted:
        wrong["twice"].append(f"write_note ran {notes} times and was asked for {wanted} times")
    names = [("replies", "each reply of the service is in the log once, with its three endings"), ("usage", "usage is what the service reported"), ("text", "the text of each reply is what was sent"),
             ("words", "the person's words are what was transcribed"), ("heard", "what was heard is what was played"), ("cuts", "the service was told the same position"),
             ("calls", "each function call has one result"), ("twice", "nothing was run or sent twice"), ("hidden", "no id, limit or key is in the recording")]
    if ledger:
        names.insert(8, ("money", "the ledger holds what the usage reports come to"))
        cost = 0
        for w in wires:
            cost += sum(money.reply_cost(r["done"]["usage"]) for r in w["replies"] if r["done"] and r["done"].get("usage"))
            cost += sum(int(u["seconds"] * money.HEAR_SECOND + 1) for _, u in w["words"] if u and u.get("type") == "duration")
            for h in w["http"].values():
                u = h["msg"].get("usage") if isinstance(h["msg"], dict) else None
                cost += (money.image_cost(u) if "images" in h["path"] else money.text_cost(u)) if u else 0
        a, b = rec[0]["start"], rec[0]["start"] + max(x.get("t", 0) for x in rec) + 1500
        kept = told = 0
        mine = set()
        for v in lines(ledger.path):
            if "id" in v and a <= v["at"] <= b and (v["id"] in mine or v.get("tag") == ledger.tag):
                if v["do"] == "reserve":
                    mine.add(v["id"])
                kept += v["nano"] if v["do"] == "settle" and v["id"] in mine else 0
                told += v["do"] == "settle" and bool(v.get("over"))
        # A turn whose words came in several reports is settled when the last has come. Money still set aside makes the sum smaller, never larger.
        if kept != cost:
            missing = cost - kept
            if missing < 0 or not any(x in ledger.open for x in mine):
                wrong["money"].append(f"{money.dollars(kept)} settled, {money.dollars(cost)} reported")
        if told:
            wrong["money"].append("a cost was higher than what had been set aside")
    for x in rec:
        t = json.dumps(x, ensure_ascii=False)
        raw = [m[0] for m in ID_TEXT.finditer(t)]
        if raw or LOOKS_LIKE_KEY.search(t) or "headers" in x and any(v != "<removed>" for k, v in x["headers"].items() if k not in ("content-type", "content-length", "transfer-encoding")):
            wrong["hidden"].append((raw or ["something like a key, or a header"])[0][:12])
    return [(name, not wrong[k], near(wrong[k])) for k, name in names]
