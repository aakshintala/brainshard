"""Public measurement command: refuse a missing or misleading result."""
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class MeasurementCommand(unittest.TestCase):
    def test_real_workload_reports_every_figure(self):
        result = subprocess.run(
            [sys.executable, "measure/measure.py"], cwd=ROOT,
            text=True, capture_output=True, check=True,
        )
        rows = result.stdout.splitlines()
        self.assertEqual(rows[0], "Measurement                              Result")
        self.assertEqual(len(rows), 11)
        for row, name, unit in zip(rows[1:10], [
            "Request total (host + core)", "Request longest core step",
            "Restore 30,000 entries (host + core)", "Retained allocations beyond log",
            "Whole native library", "Page library", "Page library, with Brotli",
            "Memory a page instance starts with", "Cold test build, excluding test run",
        ], ["ms", "ms", "ms", "MiB", "KiB", "KiB", "KiB", "KiB", "ms"]):
            found = re.fullmatch(re.escape(name) + r"\s+([\d.]+) " + unit, row)
            self.assertIsNotNone(found, row)
            self.assertGreater(float(found.group(1)), 0)
        self.assertRegex(rows[10], r"^Core test / product lines\s+[1-9]\d* / [1-9]\d*$")


if __name__ == "__main__":
    unittest.main()
