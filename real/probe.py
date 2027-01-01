"""Throwaway: how is a fresh session best told an old conversation? Two real histories, three forms, five times each."""
import asyncio, json, os, sys, time
import wire
from money import Ledger, reply_cost, reply_worst, dollars, LIVE_MODEL

key_file, ledger, old, out = sys.argv[1:5]
key, led = wire.Key.read(key_file), Ledger(ledger, tag="probe-history")

def outs(scene):
    v = [json.loads(l) for l in open(f"{old}/{scene}/recording.jsonl")]
    return [(d["conn"], d["msg"]) for d in v if d.get("dir") == "out" and isinstance(d.get("msg"), dict)]

def last_told(scene):
    o = outs(scene); conn = o[-1][0]
    setup = next(m for c, m in o if c == conn and m["type"] == "session.update")
    return setup, [m["item"]["content"][0]["text"] for c, m in o if c == conn and m["type"] == "conversation.item.create" and m["item"].get("role") == "system"]

def msg(role, text):
    return {"type": "message", "role": role, "content": [{"type": "output_text" if role == "assistant" else "input_text", "text": text}]}

def real(text):
    items, n = [], 0
    for l in text.split("\n"):
        if l.startswith(("person: ", "app: ")): items.append(msg("user", l.split(": ", 1)[1]))
        elif l.startswith("you: "): items.append(msg("assistant", l[5:]))
        elif l.startswith("you called "):
            n += 1; name, args = l[11:].split(" ", 1)
            items.append({"type": "function_call", "call_id": f"call_old{n}", "name": name, "arguments": args})
        elif l.startswith("result (done): "): items.append({"type": "function_call_output", "call_id": f"call_old{n}", "output": l[15:]})
        else: raise SystemExit("unknown line: " + l)
    return items

LEAD = "This conversation was cut off and goes on now. What was said so far follows; 'you' is you. If the last result has not been told to the person, tell it now.\n"
drop_setup, drop = last_told("drop-1"); kill_setup, kill = last_told("kill-1")
talk = [t for t in kill if not t.startswith("news: ")]; news = [msg("system", t) for t in kill if t.startswith("news: ")]
ask = [msg("user", "What was the very first thing I asked you about?")]
CASES = {
    "drop": (drop_setup, {"one system text": [msg("system", t) for t in drop], "system text with a lead-in": [msg("system", LEAD + "\n".join(drop))], "real items": real("\n".join(drop))}, ("11", "eleven", "rain")),
    "kill": (kill_setup, {"one system text": [msg("system", t) for t in talk] + news + ask, "system text with a lead-in": [msg("system", LEAD + "\n".join(talk))] + news + ask, "real items": real("\n".join(talk)) + news + ask}, ("note", "lighthouse", "story", "whale")),
}

async def once(setup, items):
    x = led.reserve("live reply", reply_worst(0, len(json.dumps(items)), len(json.dumps(setup)), 800, 6000))
    ws = await wire.WebSocket.open(wire.Address(), key, f"/realtime?model={LIVE_MODEL}")
    try:
        ws.send(json.dumps(setup))
        async for text in ws.messages():
            m = json.loads(text)
            if m["type"] == "session.updated":
                for i in items: ws.send(json.dumps({"type": "conversation.item.create", "item": i}))
                ws.send(json.dumps({"type": "response.create"}))
            elif m["type"] == "error": return "ERROR " + str(m["error"].get("message")), 0
            elif m["type"] == "response.done":
                u = m["response"]["usage"]; led.settle(x, reply_cost(u), what="live reply")
                return " | ".join(c.get("transcript") or c.get("text") or "" for o in m["response"]["output"] for c in o.get("content", [])) or "(calls: " + ",".join(o.get("name", "") for o in m["response"]["output"]) + ")", u["input_tokens"]
        return "ERROR closed", 0
    finally:
        await ws.close()

async def main():
    score, f = {}, open(out, "w")
    for turn in range(5):
        for case, (setup, forms, want) in CASES.items():
            for form, items in forms.items():
                said, tokens = await asyncio.wait_for(once(setup, items), 40)
                good = any(w in said.lower() for w in want) and not said.startswith("ERROR")
                score.setdefault((case, form), []).append(good)
                f.write(key.scrub(json.dumps({"case": case, "form": form, "good": good, "tokens": tokens, "said": said}, ensure_ascii=False)) + "\n"); f.flush()
                print(case, "|", form, "|", "ok" if good else "NO", "|", key.scrub(said)[:170])
                if said.startswith("ERROR") and turn == 0 and form != "real items": raise SystemExit("stopped")
    for k, v in score.items(): print(k, sum(v), "of", len(v))
    print("spent", dollars(led.spent), "set aside", dollars(led.held))
asyncio.run(main())
