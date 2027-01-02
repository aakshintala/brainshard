"""Reads rows that other harnesses own, so that Python runs the same ones: cases of the core that `drive/` saved, and
conversations of the C library's cases."""
from dataclasses import dataclass, field
import json
from pathlib import Path
import re
from urllib.parse import unquote_to_bytes

ROOT = Path(__file__).resolve().parent.parent.parent
TEXT = r'"(?:[^"\\]|\\.)*"'


@dataclass
class Row:
    name: str
    instructions: str = ""
    functions: list = field(default_factory=list)
    #: A message, or how many requests go well before one fails.
    steps: list = field(default_factory=list)
    #: Status, pieces, and why the connection was lost if it was.
    replies: list = field(default_factory=list)
    results: list = field(default_factory=list)
    #: Texts, and how each turn ended and why.
    events: list = field(default_factory=list)
    log: list = field(default_factory=list)
    sent: list | None = None


def _text(literal: str) -> str:
    return json.loads(literal.replace("$$", "$"))


def saved(name: str) -> Row:
    """A case in core/saved_tests.blood, which has the one shape that `save` writes."""
    source = (ROOT / "core" / "saved_tests.blood").read_text()
    case, = (part for part in source.split("        Case {\n")[1:] if _text(re.search(rf"name: ({TEXT})", part)[1]) == name)
    parts = {key: body for key, body in re.findall(r"^            (\w+): \[\n(.*?)^            \],", case, re.M | re.S)}
    row = Row(name, log=[_text(line) for line in re.findall(TEXT, parts["log"])])
    for step in parts["steps"].splitlines():
        if found := re.search(rf"\.Start \{{ instructions: ({TEXT}), functions: \[\] \}}", step):
            row.instructions = _text(found[1])
        elif found := re.search(rf"\.Message \{{ text: ({TEXT}) \}}", step):
            row.steps.append(_text(found[1]))
        elif found := re.search(r"\.FailAfter \{ n: (\d+) \}", step):
            row.steps.append(int(found[1]))
        else:
            assert step.strip() == ".Give { input: .Open },", step
    for status, body, breaks in re.findall(rf"Reply \{{ status: (\d+), body: ({TEXT}), breaks: (\w+) \}}", parts["replies"]):
        row.replies.append((int(status), [_text(body).encode()], "connection lost" if breaks == "true" else None))
    for text, how, why in re.findall(rf"\.Text \{{ text: ({TEXT}) \}}|\.TurnEnded \{{ turn: \d+, how: \.(\w+), why: ({TEXT}) \}}", parts["events"]):
        row.events.append(_text(text) if text else (how.lower(), _text(why)))
    return row


def conversation(name: str, letter: str) -> Row:
    """One conversation of a case in native/boundary/cases.txt, up to the end of its last turn."""
    source = (ROOT / "native" / "boundary" / "cases.txt").read_text()
    case, = (part for part in source.split("\ncase ")[1:] if part.startswith(name + "\n"))
    calls = re.findall(rf"^(step|bytes) {letter} (.*)\n= ok (.*)$", case, re.M)
    while '"kind":"turn_ended"' not in calls[-1][2].replace("\\", ""):
        calls.pop()
    row, replies = Row(name, sent=[]), {}
    for verb, given, led_to in calls:
        if verb == "bytes":
            _, n, piece = given.split(" ", 2)
            replies[int(n)][1].append(unquote_to_bytes(piece))
        else:
            given = json.loads(given)
            match given["kind"]:
                case "start":
                    row.instructions, row.functions = given["instructions"], given.get("functions", [])
                case "message":
                    row.steps.append(given["text"])
                case "status":
                    replies[given["id"]["n"]][0] = given["status"]
                case "result":
                    row.results.append(given["output"])
                case "failed":
                    replies[given["id"]["n"]][2] = given["why"]
        for output in json.loads(led_to):
            match output["kind"]:
                case "save":
                    row.log.append(output["line"])
                case "send":
                    row.sent.append(output["body"])
                    replies[output["id"]["n"]] = [0, [], None]
                case "text":
                    row.events.append(output["text"])
                case "turn_ended":
                    row.events.append((output["how"], output["why"]))
    row.replies = [tuple(reply) for reply in replies.values()]
    return row
