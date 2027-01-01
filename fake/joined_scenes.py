"""Throwaway: what happens when, in made-up time. joined_scenes.py LIB LIBFAKE arrivals|cancels|policies"""
import random
import sys

from joined import *

lib, fake = bs.load(sys.argv[1]), load_fake(sys.argv[2])
LONG = "once there was a lamp that nobody lit and so the ships went by in the dark"


def since(s, n):
    """What the log says from entry n + 1 on, in short."""
    out = []
    for i, of, k, name, v in parse(s.store.disk):
        if i > n and name in ("News", "Returned", "Handed", "ReplyBegan", "ReplyHeard", "PersonBegan", "Opened", "Dropped", "Restarted", "Closed", "Told", "Ended", "CancelAsked", "CancelSaid", "Allowed"):
            out.append(f"{name}{':' + str(v.get('how') or v.get('why')) if v.get('how') or v.get('why') else ''}{f'@{of}' if of else ''}")
    return out


def got_at(s, of):
    return next((t for t, x in s.out.live.got if f'{{"work":{of},' in x.replace("\\", "") and s.mark <= t), None)


def start_both(s):
    """A clip and a task, both ready but for the last answer, which is held back."""
    c = s.clock
    c.run(c.now + 800)
    s.net.hold = []
    s.person("a clip and a letter please", 800, [("on it", 600)], [("make_clip", '{"text":"a lighthouse"}'), ("hand_over", '{"text":"t"}')])
    c.run(c.now + 15000)
    while len(s.net.hold) < 1 or not any(x for x in s.net.hold):
        c.run(c.now + 500)
    # Let all but the last step of each through.
    works = {v["name"]: v["call"] for v in records(s.store.disk, "live", "Called")}
    return works


def arrivals():
    for kind in ("openai", "gemini"):
        for what in ("make_clip", "hand_over"):
            for when in ("quiet", "talking", "reply", "interrupted", "down", "restart"):
                s = Sim(lib, fake, kind, 1, "kling", shop={"think_ms": 1000, "queue_ms": 0}, rounds=0, ms=(500, 500))
                s.begin()
                c = s.clock
                c.run(c.now + 800)
                s.net.hold = []
                s.person("please", 800, [("on it", 600)], [(what, '{"text":"a lighthouse"}')])
                c.run(c.now + 3000)
                # A job is held at the reply to its start; let it through to where only its content is missing.
                while what == "make_clip" and not records(s.store.disk, "one", "Made"):
                    h, s.net.hold = s.net.hold, []
                    [f() for f in h]
                    c.run(c.now + 1000)
                of = records(s.store.disk, "live", "Called")[0]["call"]
                c.run(c.now + 3000)
                assert s.net.hold, "nothing is held"
                # Now the scene.
                spoke = None
                if when == "talking":
                    s.person("and another thing that takes long to say", 4000, [(LONG[:30], 1500)])
                    c.run(c.now + 1000)
                elif when in ("reply", "interrupted"):
                    s.person("tell me a story", 500, [(LONG, 9000)])
                    c.run(c.now + 2500)
                    if when == "interrupted":
                        s.person("no wait", 1500, [("yes", 800)])
                        c.run(c.now + 300)
                elif when == "down":
                    s.net.down = True
                    s.net.lose()
                    c.run(c.now + 500)
                elif when == "restart":
                    # Its outcome is made while nobody runs.
                    s.net.hold = None
                    s.kill(random.Random(1))
                    c.run(c.now + 5000)
                s.mark = t0 = c.now
                n = len(s.store.disk)
                h, s.net.hold = s.net.hold or [], None
                if when == "restart":
                    s.begin()
                [f() for f in h]
                if when == "down":
                    c.run(c.now + 3000)
                    s.net.down = False
                spoken = {}
                end = c.now + 40_000
                while c.now < end:
                    c.run(c.now + 20)
                    for v in records(s.store.disk[n:], "live", "ReplyMade"):
                        if '"work":' in v["text"] and "t" not in spoken:
                            spoken["t"] = c.now
                        if f"lighthouse" in v["text"] and "t" not in spoken:
                            spoken["t"] = c.now
                    if spoken and got_at(s, of):
                        break
                done = next((i for i, o, k, name, v in parse(s.store.disk) if name == "Ended" and o == of), None)
                t = got_at(s, of)
                how = "news" if records(s.store.disk, "live", "News") else "function result"
                text = next((x for at, x in s.out.live.got if at == t and f'{{"work":{of},' in x.replace("\\", "")), "") if t else ""
                shape = "history" if "you called" in text else "a function's own result" if ("function_call_output" in text or "toolResponse" in text) else "text"
                print(f"{kind:6} {what:9} {when:11}: in the log as {how}; sent as {shape}, {t - t0 if t else '?'} ms after; spoken of {spoken.get('t', 0) - t0 if spoken else 'never'} ms after")
                print("      ", " ".join(since(s, n))[:420])
                c.run(c.now + 60_000)
                bad = s.net.wrong + s.host.wrong + faults(s.store.disk, s.out, s.heard)
                if bad:
                    print("       FAULTS", bad)
                s.free()
    # Is the conversation ever held up? The same talk, with and without work going on.
    for kind in ("openai", "gemini"):
        waits = {}
        for busy in (False, True):
            s = Sim(lib, fake, kind, 1, "kling", shop={"think_ms": 60_000}, rounds=40, ms=(100, 300))
            s.begin()
            c = s.clock
            c.run(c.now + 800)
            s.person("start", 400, [("ok", 300)], [("make_clip", '{"text":"a"}'), ("hand_over", '{"text":"b"}')] if busy else [])
            c.run(c.now + 4000)
            for i in range(8):
                plays = []
                s.host.hear = lambda o: plays.append(c.now) if o[0] == "play" else None
                end = c.now + 600
                s.person("and then", 600, [(LONG[:20], 900)])
                c.run(c.now + 3000)
                waits.setdefault(busy, []).append(plays[0] - end if plays else None)
            s.free()
        print(f"{kind}: from the person's last word to the first sound, ms: alone {waits[False]}, with a clip and an agent under way {waits[True]}")


def cancels():
    def scene(name, act, kind="openai", ends=False, after=40_000):
        s = Sim(lib, fake, kind, 1, "gemini", shop={"think_ms": 8000, "queue_ms": 0}, rounds=12, ms=(300, 600))
        for t in s.cfg["tools"]:
            t["ends"] = ends
        s.begin()
        c = s.clock
        c.run(c.now + 800)
        s.person("a clip and a letter please", 800, [("on it", 600)], [("make_clip", '{"text":"a lighthouse"}'), ("hand_over", '{"text":"t"}')])
        c.run(c.now + 2500)
        s.person("a story", 300, [(LONG, 9000)])
        c.run(c.now + 1500)
        n = len(s.store.disk)
        act(s)
        c.run(c.now + after)
        print(f"{name}:\n   ", " ".join(since(s, n))[:900])
        print("    the shop:", [(x["id"], "cancelled" if x["cancelled"] else "made", x["charge"]) for x in s.out.sold()], "| model calls:", len(s.out.model.paid), "| letters:", sum(r["name"] == "post_letter" for r in s.out.ran), "| over:", s.host.over)
        return s

    scene("the app stops the sound (StopNow)", lambda s: s.host.feed(bs.STOP_NOW))
    scene("the person says stop, and the model calls stop_work", lambda s: s.person("stop all of it", 500, [], [("stop_work", "{}")]))
    works = lambda s: [v["call"] for v in records(s.store.disk, "live", "Called")]
    scene("the app cancels the second agent only", lambda s: s.host.feed(bs.CANCEL, works(s)[1]))
    scene("the live session closes, work with ends=True", lambda s: s.host.feed(bs.CLOSE), ends=True)
    s = scene("the live session closes, and the work goes on", lambda s: s.host.feed(bs.CLOSE))
    n = len(s.store.disk)
    s.kill(random.Random(1))
    s.begin()
    s.clock.run(s.clock.now + 20_000)
    print("  and the next session on the same log:\n   ", " ".join(since(s, n))[:700])
    print("    faults:", faults(s.store.disk, s.out, s.heard, told=False), "heard of both:", [f'{{"work":{w},' in "".join(t for _, t in s.out.live.got).replace("\\", "") for w in works(s)])


def policies():
    # One rule for all three ways: at most two paid things besides the conversation, and so many tokens in all.
    asked = []

    def rule(host, of, q, what, args):
        asked.append((what, "conversation" if not of else f"work {of}"))
        if what == "live session":
            return True, 1400, "1400 tokens for the conversation"
        if what in ("make_clip", "make_picture"):
            host.clips = getattr(host, "clips", 0) + 1
            return (False, 0, "one clip is enough") if host.clips > 1 else (True, 0, "the first clip")
        if what == "model":
            host.turns = getattr(host, "turns", 0) + 1
            return (False, 0, "the second agent has used its share") if host.turns > 3 else (True, 50, "within its share")
        if what == "post_letter" and not getattr(host, "asked_person", False):
            host.asked_person = True
            host.later(6000, host.answer, of, q, True, 0, "the person said yes, six seconds later")
            return None
        return True, 0, "fine"
    for kind in ("openai", "gemini"):
        asked.clear()
        s = Sim(lib, fake, kind, 4, "kling", policy=rule, shop={"think_ms": 3000}, rounds=6)
        s.begin()
        c = s.clock
        c.run(c.now + 800)
        for text, asks in [("a clip", [("make_clip", '{"text":"one"}')]), ("another clip", [("make_clip", '{"text":"two"}')]), ("a letter", [("hand_over", '{"text":"t4"}')]), *[("go on", [])] * 8]:
            print(f"  {c.now - 1_000_000:6} ms, person: {text}: {'heard' if s.person(text, 500, [(LONG[:24], 1200)], asks) else 'nobody listens'}")
            c.run(c.now + 4500)
        c.run(c.now + 60_000)
        print(kind, "asked:", asked[:30])
        for i, of, k, name, v in parse(s.store.disk):
            if name in ("Allowed", "Asking", "Approved", "Closed", "Ended", "NoReply") or v.get("how") in ("refused", "cancelled"):
                print("   ", i, k, of or "", name, {a: str(b)[:110] for a, b in v.items() if a != "text" or b})
        print("  limits that reached the model:", [p["max"] for p in s.out.model.paid], "| tokens used:", sum(v["input"] + v["output"] for v in records(s.store.disk, "live", "Used")), "| over:", s.host.over, "| faults:", faults(s.store.disk, s.out, s.heard, told=False))
        s.free()


globals()[sys.argv[3]]()
