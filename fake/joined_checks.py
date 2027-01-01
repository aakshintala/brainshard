"""Throwaway: checks of the joined log in made-up time. joined_checks.py LIB LIBFAKE WHAT [FROM COUNT]"""
import collections
import copy
import json
import random
import sys
import time

from joined import *

lib, fake = bs.load(sys.argv[1]), load_fake(sys.argv[2])
WORDS = "once there was a lamp that nobody lit and so the ships went by in the dark".split()


def something(s, d, tally):
    """One thing that a person, the app or the network does."""
    x = d.randrange(100)
    s.count = getattr(s, "count", 0) + 1
    n = f"{s.cfg['name']}-{s.count}"
    if x < 70:
        talks = [(" ".join(WORDS[:d.randint(2, 16)]), d.randint(300, 6000)) for _ in range(d.randrange(3))]
        asks = []
        for _ in range(d.choice((0, 1, 1, 2))):
            tool = d.choice(("weather", "look", "make_clip", "make_clip", "make_picture", "hand_over", "hand_over", "hand_over", "stop_work", "nonsense"))
            args = {"n": f"{n}/{len(asks)}"} if tool in ("weather", "look", "nonsense") else {} if tool == "stop_work" else {"text": f"{n}/{len(asks)}"}
            asks.append((tool, json.dumps(args)))
        if not talks and not asks:
            talks = [("yes", 300)]
        if s.person("go on then", d.randint(100, 1000), talks, asks):
            tally["spoke"] += 1
    elif x < 76:
        s.host.feed(bs.STOP_NOW)
    elif x < 84:
        s.host.feed(bs.SAY, 0, d.randrange(2), 0, "it is raining")
    elif x < 94:
        s.net.lose()
        tally["drops"] += 1
    else:
        s.host.feed(bs.CANCEL, d.choice([of for _, of, *_ in parse(s.store.disk)] or [0]))


def settle(s, limit=900_000):
    """Until nothing is left to happen, by itself."""
    end = s.clock.now + limit
    s.clock.run(end)
    if s.clock.heap:
        s.wrong.append("never settled")


def one_life(seed, tally, closing=True):
    d = random.Random(seed)
    save = d.choice((0, 2, 20, 80))
    shop = {"think_ms": d.randint(500, 30000), "queue_ms": d.randint(0, 2000), "lose": int(d.randrange(4) == 0), "busy": d.randrange(3),
            "fail": "RESOURCE_EXHAUSTED" if d.randrange(6) == 0 else "", "cancel": d.choice(("", "", "refuse", "anyway")), "bill_ms": d.choice((0, 0, 9000))}

    def policy(host, of, q, what, args):
        # Decided by what is asked, so a question asked again after a restart gets the same answer.
        if random.Random(f"{seed}/{of}/{q}/{what}").randrange(12) == 0 and what not in ("live session", "model"):
            return False, 0, "a rule against it"
        return True, 0, "fine"
    s = Sim(lib, fake, d.choice(("openai", "gemini")), seed, SERVICES[seed % 4], lambda: d.randint(0, save), policy, shop)
    s.out.model.trouble = 8
    s.net.ms = d.choice((5, 40, 150))
    lives = d.randint(1, 4)
    for life in range(lives + 1):
        last = life == lives
        again = life > 0
        # Often soon after the start, which is where a restart is.
        fuse = None if last else d.randrange(60) if again and d.randrange(2) else d.randrange(900)
        try:
            s.begin(fuse)
            for _ in range(d.randint(4, 14)):
                s.clock.run(s.clock.now + d.randrange(3000))
                something(s, d, tally)
            if not last:
                s.fuse = d.randrange(20)
                s.clock.run(s.clock.now + 60_000)
                # Nothing was going on, so it dies idle.
                raise Killed
        except Killed:
            tally["kills"] += 1
            tally["kills in a restart"] += again and not s.host.ready
            s.kill(d)
            tally["half lines"] += bool(s.store.half)
            s.clock.run(s.clock.now + d.choice((0, 0, 1000, 40_000)))
        else:
            settle(s)
    s.wrong += s.net.wrong + s.host.wrong
    s.wrong += [f"the live service: {e}" for e in s.out.live.errors if e not in ("conversation_already_has_active_response", "response_cancel_not_active")]
    bad = s.wrong + faults(s.store.disk, s.out, s.heard)
    if closing:
        s.host.feed(bs.CLOSE)
        settle(s)
        bad += [f"after the close: {b}" for b in faults(s.store.disk, s.out, s.heard)]
        if not s.host.over:
            bad.append("never over")
    for _, _, k, name, v in parse(s.store.disk):
        if name in ("ReplyBegan", "Called", "Asking", "Again", "News", "Told", "Ignored"):
            tally[name] += 1
        if name in ("Returned", "NoReply") or (name == "Ended" and k != "live"):
            tally[f"{k} {name} {v['how']}"] += 1
    tally["entries"] += len(s.store.disk)
    tally["jobs"] += sum(x["made"] for x in s.out.starts)
    tally["model calls"] += len(s.out.model.paid)
    tally["unsafe runs"] += sum(r["name"] in UNSAFE for r in s.out.ran)
    tally["safe runs again"] += len([r for r in s.out.ran if r["name"] not in UNSAFE]) - len({(r["name"], r["args"]) for r in s.out.ran if r["name"] not in UNSAFE})
    return s, bad


def kills(first=0, count=600):
    t, tally, failed = time.time(), collections.Counter(), 0
    for seed in range(first, first + count):
        try:
            s, bad = one_life(seed, tally)
        except bs.CoreError as e:
            s, bad = None, [f"{type(e).__name__}: {e}"]
        if bad:
            failed += 1
            if failed <= 5:
                print(f"seed {seed}:", "; ".join(bad[:4]))
        if s:
            s.free()
    print(f"{count} seeded runs, {failed} failed, {time.time() - t:.0f} s")
    print(dict(sorted(tally.items())))
    return failed



# Malformed messages.
BAD = [None, -1, 2**64 - 1, 2**64, 2**63, 1.5, 1e300, "", "x" * 3000, [], {}, True, False, [[]], [None], {"a": None}, "\ud800", "é" * 150, [2**64 - 1] * 3, "0", 0]


def paths(v, at=()):
    yield at
    for k, x in v.items() if isinstance(v, dict) else enumerate(v) if isinstance(v, list) else ():
        yield from paths(x, (*at, k))


def mutate(d, text, others):
    """One or more texts in its place."""
    x = d.randrange(20)
    if x == 0:
        return [text[:d.randrange(len(text))]]
    if x == 1:
        i = d.randrange(len(text))
        return [text[:i] + d.choice('{}[]",:\\0\x00\x7fé') + text[i + 1:]]
    if x == 2:
        return [d.choice(("", "null", "3", "[]", "{}", '"hello"', "[" * 50_000, '{"a":' * 50_000, "nan", "\x00", text + text, "[" + text + "]"))]
    if x == 3:
        return [text, text]
    if x == 4:
        return [d.choice(others)]
    v = json.loads(text)
    for _ in range(d.choice((1, 1, 1, 2, 4))):
        *at, last = d.choice([p for p in paths(v) if p] or [(None,)])
        if last is None:
            break
        o = v
        for k in at:
            o = o[k]
        if x < 9:
            del o[last]
        elif x < 11 and isinstance(o[last], str):
            o[last] = d.choice((o[last] + "x", o[last].upper(), o[last][::-1], "error", "response.done", "response.created", "completed", "failed", "cancelled"))
        else:
            o[last] = copy.deepcopy(d.choice(BAD))
    return [json.dumps(v)]


def word(x): return isinstance(x, str) and x != ""
def count(x): return isinstance(x, int) and not isinstance(x, bool) and 0 <= x <= 2**40
def sound(x): return count(x) and x <= 2**26


def must_log(where, text):
    """By a reading of its own: does this hold something the core needs and cannot use? It says what."""
    try:
        v = json.loads(text, parse_constant=lambda _: 1 / 0)
    except (ValueError, ZeroDivisionError, RecursionError):
        return "not JSON"
    if not isinstance(v, dict):
        return "not an object"

    def at(path, o=v):
        for k in path.split("."):
            o = o.get(k) if isinstance(o, dict) else None
        return o
    if where == "openai":
        need = {"input_audio_buffer.speech_started": [("item_id", word)], "response.output_audio.delta": [("item_id", word), ("delta.audio_bytes", sound)],
                "conversation.item.input_audio_transcription.completed": [("item_id", word)], "response.output_audio_transcript.delta": [("item_id", word), ("delta", lambda x: isinstance(x, str))],
                "response.function_call_arguments.done": [("call_id", word), ("name", word), ("arguments", lambda x: isinstance(x, str))], "response.done": [("response.status", word)]}
        t = v.get("type")
        if not word(t) or "." not in t and t != "error":
            return "no type"
        return next((f"{t}: {p}" for p, ok in need.get(t, ()) if not ok(at(p))), "")
    if where == "gemini":
        for p in at("serverContent.modelTurn.parts") or () if isinstance(at("serverContent.modelTurn.parts"), list) else ():
            if not sound(at("inlineData.data.audio_bytes", p)) and not (isinstance(p, dict) and "text" in p):
                return "a part with no sound"
        for f in at("toolCall.functionCalls") or () if isinstance(at("toolCall.functionCalls"), list) else ():
            if not word(at("id", f)) or not word(at("name", f)):
                return "a call with no id or name"
        return "nothing known" if v and not set(v) & {"setupComplete", "sessionResumptionUpdate", "voiceActivity", "serverContent", "toolCall", "toolCallCancellation", "usageMetadata", "goAway"} else ""
    if where == "model":
        ok = isinstance(v.get("text"), str) and isinstance(v.get("calls"), list) and all(isinstance(c, dict) and word(c.get("id")) and word(c.get("name")) and isinstance(c.get("args"), str) for c in v["calls"])
        return "" if ok else "no text or calls"
    return ""


def malformed(first=0, count=500):
    """Every service message of these runs may be changed on its way. Nothing may trap, and nothing may vanish unseen."""
    t, tally, seen, failed = time.time(), collections.Counter(), collections.Counter(), 0
    for seed in range(first, first + count):
        d, e, bad, changed = random.Random(seed), random.Random(f"m{seed}"), [], {}
        kind = ("openai", "gemini")[seed % 2]
        s = Sim(lib, fake, kind, seed, SERVICES[seed // 2 % 4], shop={"think_ms": 4000})
        others, often = collections.deque(['{"type":"response.created"}'], 60), d.choice((3, 8, 25))

        def change(where, text, status):
            others.append(text)
            if e.randrange(often if where == "live" else 2):
                return [text]
            out = mutate(e, text, list(others))
            for x in out:
                if x != text:
                    tally[f"{kind if where == 'live' else where} changed"] += 1
                    changed[where, x] = (kind if where == "live" else where, must_log(kind if where == "live" else where, x) if status < 300 else "")
            return out
        s.net.change = change
        s.begin()
        step = s.host.step

        def watch(k, of, a, b, text):
            outs = step(k, of, a, b, text)
            way = {bs.MESSAGE: "live", bs.JOB_REPLY: "job", bs.MODEL_REPLY: "model"}.get(k)
            if (way, text) in changed:
                where, why = changed[way, text]
                saved = [o for o in outs if o[0] == "save"]
                tally[f"{where} {'logged' if saved else 'silent'}"] += 1
                for o in saved:
                    for _, _, k2, name, v in parse([o[2]]):
                        if name in ("Ignored", "NoReply"):
                            seen[f"{where}: {v['why'].split(':')[0]}"[:60]] += 1
                # After the end nothing is written. Before that, something must be.
                if why and not saved and not s.host.ended:
                    bad.append(f"{where}, {why}, and the log does not say so: {text[:120]}")
            return outs
        s.host.step = watch
        try:
            for _ in range(16):
                s.clock.run(s.clock.now + d.randrange(2500))
                something(s, d, tally)
            s.clock.run(s.clock.now + 400_000)
            s.host.feed(bs.CLOSE)
            settle(s)
            bad += s.net.wrong + s.host.wrong + [f for f in faults(s.store.disk, s.out, s.heard, told=False, swapped=True)]
            if not s.host.over:
                bad.append("never over")
            h = bs.Hub(lib, s.cfg, s.store.pieces())
            h.free()
        except bs.CoreError as x:
            bad.append(f"{type(x).__name__}: {x}")
        if bad:
            failed += 1
            if failed <= 6:
                print(f"seed {seed} {kind}:", "; ".join(bad[:3]))
        if not any("Trapped" in b for b in bad):
            s.free()
    print(f"{count} runs, {sum(n for k, n in tally.items() if k.endswith('changed'))} changed messages, {failed} runs failed, {time.time() - t:.0f} s")
    print({k: n for k, n in sorted(tally.items()) if k.split()[-1] in ("changed", "logged", "silent")})
    print(dict(seen.most_common(40)))
    return failed


if __name__ == "__main__":
    sys.exit(bool(globals()[sys.argv[3]](*map(int, sys.argv[4:]))))
