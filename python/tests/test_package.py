"""The installed package, without a key and with no network but this computer's own. To run a case of another harness
here too, add its name to ROWS."""
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import threading
from typing import Literal
import unittest

import brainshard
import rows

TWO = "two conversations side by side, and one's trouble is not the other's"
ROWS = [
    rows.saved("one plain turn, saved by hand"),
    rows.saved("a $amount, and a failure after the reply"),
    rows.conversation("a turn with a function call, and a reply cut inside a character", "a"),
    rows.conversation(TWO, "a"),
    rows.conversation(TWO, "b"),
]


def reply(*items) -> bytes:
    return b"data: " + json.dumps({"type": "response.completed", "response": {"output": items}}).encode() + b"\n\n"


def says(text) -> bytes:
    delta = json.dumps({"type": "response.output_text.delta", "delta": text}).encode()
    return b"data: " + delta + b"\n\n" + reply({"type": "message", "content": [{"type": "output_text", "text": text}]})


def calls(name, arguments) -> dict:
    return {"type": "function_call", "call_id": name, "name": name, "arguments": arguments}


class World:
    """A list as the log, and a service that plays back replies. One request to either can fail."""

    def __init__(self, replies, log=()):
        self.lines, self.replies, self.sent, self.fail_after = list(log), list(replies), [], None

    def _request(self):
        if self.fail_after is not None:
            self.fail_after -= 1
            if self.fail_after < 0:
                self.fail_after = None
                raise OSError("disk full")

    def append(self, line):
        self._request()
        self.lines.append(line)

    def __len__(self):
        return len(self.lines)

    def __getitem__(self, i):
        # The entries of one request come one by one. In each row, the first is the instructions.
        if i == 1:
            self._request()
        return self.lines[i]

    def service(self, path, body):
        self._request()
        assert path == "/v1/responses"
        self.sent.append(body)
        status, pieces, lost = self.replies.pop(0)
        return status, self._pieces(pieces, lost)

    def _pieces(self, pieces, lost):
        yield from pieces
        if lost:
            raise ConnectionError(lost)


def play(row):
    """What a row led to in Python, in the row's own terms."""
    world, events, results = World(row.replies), [], list(row.results)

    def look(**arguments):
        """Looks."""
        return results.pop(0)

    with brainshard.Agent(model="m", instructions=row.instructions, functions=[look] if row.functions else [], log=world,
                          service=world.service, on_text=events.append) as agent:
        for step in row.steps:
            if isinstance(step, int):
                world.fail_after = step
                continue
            try:
                agent.ask(step)
                events.append(("done", ""))
            except brainshard.TurnFailed as error:
                events.append(("failed", str(error)))
            except brainshard.TurnUnknown as error:
                events.append(("unknown", str(error)))
    return events, world.lines, world.sent if row.sent is not None else None, world.replies, results


class Package(unittest.TestCase):
    maxDiff = None

    def test_rows(self):
        """Each on a thread of its own, at the same time."""
        with ThreadPoolExecutor(len(ROWS)) as pool:
            for row, played in zip(ROWS, pool.map(play, ROWS)):
                with self.subTest(row.name):
                    self.assertEqual(played, (row.events, row.log, row.sent, [], []))

    def test_functions(self):
        """What the model is told of a plain and a marked function, and who hears of an error in one."""

        def find(number: int, by: Literal["id", "age"] = "id", tags: list[str] | None = None):
            """Finds an order."""
            return {"order": number, "is_int": type(number) is int}

        @brainshard.function(safe_to_repeat=True)
        def refund(note: str):
            raise LookupError("no such order")

        world = World([(200, [reply(calls("find", '{"number":7.0}'), calls("refund", '{"note":"x"}'))], None), (200, [says("Sorry")], None)])
        agent = brainshard.Agent(model="m", instructions="", functions=[find, refund], log=world, service=world.service)
        with self.assertLogs("brainshard", "ERROR") as shown:
            self.assertEqual(agent.ask("Refund 7"), "Sorry")
        self.assertIs(shown.records[0].exc_info[0], LookupError)
        self.assertEqual(json.loads(world.lines[1])["functions"], [
            {"name": "find", "description": "Finds an order.", "safe_to_repeat": False, "schema": {
                "type": "object", "required": ["number"], "additionalProperties": False, "properties": {
                    "number": {"type": "integer"}, "by": {"enum": ["id", "age"]},
                    "tags": {"type": ["array", "null"], "items": {"type": "string"}}}}},
            {"name": "refund", "description": "", "safe_to_repeat": True, "schema": {
                "type": "object", "required": ["note"], "additionalProperties": False, "properties": {"note": {"type": "string"}}}},
        ])
        self.assertEqual([item["output"] for item in json.loads(world.sent[1])["input"] if item.get("type") == "function_call_output"],
                         ['{"order": 7, "is_int": true}', "The function failed: LookupError: no such order"])

    def test_interrupt(self):
        """An interrupt closes the agent, and a new one finishes the turn that the log holds."""

        def wait():
            raise KeyboardInterrupt

        world = World([(200, [reply(calls("wait", "{}"))], None), (200, [says("Back")], None), (200, [says("Hi")], None)])
        given = dict(model="m", instructions="", functions=[wait], log=world, service=world.service)
        agent = brainshard.Agent(**given)
        with self.assertRaises(KeyboardInterrupt):
            agent.ask("Wait")
        with self.assertRaisesRegex(brainshard.Error, "closed"):
            agent.ask("Hello")
        agent = brainshard.Agent(**given)
        self.assertEqual((agent.resumed, agent.ask("Hello")), ("Back", "Hi"))

    def test_openai(self):
        """The sender that is there by default, against a service on this computer."""
        seen = []

        class Service(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                seen.append((self.path, self.headers["Authorization"], body["input"][-1]["content"]))
                good = len(seen) == 1
                self.send_response(200 if good else 401)
                self.end_headers()
                self.wfile.write(says("Hi") if good else b'{"error":{"message":"Wrong key"}}')

            def log_message(self, *_):
                pass

        with HTTPServer(("127.0.0.1", 0), Service) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            service = brainshard.OpenAI(api_key="made-up\n", url=f"http://127.0.0.1:{server.server_port}/proxy")
            agent = brainshard.Agent(model="m", instructions="", service=service)
            self.assertEqual(agent.ask("Hello"), "Hi")
            with self.assertRaisesRegex(brainshard.TurnFailed, "Wrong key"):
                agent.ask("Again")
            server.shutdown()
        self.assertEqual(seen, [("/proxy/v1/responses", "Bearer made-up", "Hello"), ("/proxy/v1/responses", "Bearer made-up", "Again")])


if __name__ == "__main__":
    unittest.main()
