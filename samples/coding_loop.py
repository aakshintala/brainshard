"""A tiny coding agent, with a scripted model and a disposable project."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

import brainshard

BROKEN = 'def add(a, b):\n    return a - b\n'
FIXED = 'def add(a, b):\n    return a + b\n'


def completed(*items):
    message = {"type": "response.completed", "response": {"output": items}}
    return 200, [b"data: " + json.dumps(message).encode() + b"\n\n"]


class CodingService:
    """A made-up model that inspects, tests, edits and tests again."""
    def __init__(self):
        self.step = 0
        self.results = []

    def __call__(self, path, body):
        if path != "/v1/responses":
            raise ValueError(path)
        request = json.loads(body)
        outputs = [item["output"] for item in request["input"] if item.get("type") == "function_call_output"]
        self.results = outputs
        steps = [
            ("read_code", {}),
            ("run_test", {}),
            ("write_code", {"source": FIXED}),
            ("run_test", {}),
        ]
        if self.step < len(steps):
            name, arguments = steps[self.step]
            self.step += 1
            return completed({"type": "function_call", "call_id": f"call-{self.step}",
                              "name": name, "arguments": json.dumps(arguments)})
        status, pieces = completed({"type": "message", "content": [{"type": "output_text", "text": "The test passes."}]})
        delta = {"type": "response.output_text.delta", "delta": "The test passes."}
        return status, [b"data: " + json.dumps(delta).encode() + b"\n\n", *pieces]


def run():
    """Return the observed test results and the resulting code; never edit the caller's files."""
    with tempfile.TemporaryDirectory(prefix="brainshard-coding-") as directory:
        root = Path(directory)
        (root / "calculator.py").write_text(BROKEN)
        # unittest needs no third-party test runner.
        (root / "test_calculator.py").write_text(
            'import unittest\nfrom calculator import add\n\n'
            'class TestAdd(unittest.TestCase):\n'
            '    def test_add(self):\n        self.assertEqual(add(2, 3), 5)\n')
        outcomes = []

        def read_code():
            """Read the calculator source."""
            return (root / "calculator.py").read_text()

        def write_code(source: str):
            """Replace the calculator source."""
            (root / "calculator.py").write_text(source)
            return "Saved calculator.py"

        def run_test():
            """Run the calculator test and report its outcome."""
            result = subprocess.run([sys.executable, "-B", "-m", "unittest", "test_calculator"],
                                    cwd=root, capture_output=True, text=True, timeout=10)
            outcome = "passed" if result.returncode == 0 else "failed"
            outcomes.append(outcome)
            return outcome + "\n" + result.stderr

        service = CodingService()
        with brainshard.Agent(model="made-up", instructions="Fix the failing test.",
                              functions=[read_code, run_test, write_code], service=service) as agent:
            answer = agent.ask("Fix calculator.py and run its test.")
        return outcomes, read_code(), answer


if __name__ == "__main__":
    results, code, answer = run()
    print("Tests:", " -> ".join(results))
    print("Code:", code.strip())
    print("Agent:", answer)
