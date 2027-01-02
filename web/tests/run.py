#!/usr/bin/env python3
"""Build the page library and run its cases in headless Chrome; see "Tests" in docs/design.md."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path[:0] = [str(ROOT / "web"), str(ROOT / "native" / "boundary"), str(ROOT / "python" / "tests")]
from build import build  # noqa: E402
from run import faulty_source  # noqa: E402
import rows  # noqa: E402

TWO = "two conversations side by side, and one's trouble is not the other's"
# To run a case of another harness through the page's Agent too, add its name here.
ROWS = [
    rows.saved("one plain turn, saved by hand"),
    rows.saved("a $amount, and a failure after the reply"),
    rows.conversation("a turn with a function call, and a reply cut inside a character", "a"),
    rows.conversation(TWO, "a"),
    rows.conversation(TWO, "b"),
]


class Site(SimpleHTTPRequestHandler):
    """Serves the files to this machine alone, and takes the page's report."""
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, ".js": "text/javascript"}

    def __init__(self, reports, *args, **options):
        self.reports = reports
        super().__init__(*args, **options)

    def do_POST(self):
        self.reports.put(self.rfile.read(int(self.headers["Content-Length"])).decode())
        self.send_response(204)
        self.end_headers()

    def log_message(self, *_):
        pass


def chrome():
    names = [os.environ.get("CHROME"), "google-chrome", "google-chrome-stable", "chromium", "chromium-browser"]
    found = next(filter(None, (shutil.which(name) for name in names if name)), None)
    return found or sys.exit("Chrome was not found: set CHROME to its path")


def lay_out(site, tmp):
    """What the browser gets: the library and the sample as they are, and the library again with a fault in it."""
    shutil.copytree(ROOT / "samples", site / "samples")
    shutil.copytree(HERE, site / "tests", ignore=shutil.ignore_patterns("*.py", "__pycache__"))
    for name in "cases.txt", "faults.txt":
        shutil.copy(ROOT / "native" / "boundary" / name, site / "tests")
    given = [asdict(row) | {"replies": [[status, [list(piece) for piece in pieces], lost] for status, pieces, lost in row.replies]}
             for row in ROWS]
    (site / "tests" / "rows.json").write_text(json.dumps(given))
    sources = {"web": ROOT, "faulty": faulty_source(tmp / "source")}
    for name in sources:
        (site / name).mkdir()
        shutil.copy(ROOT / "web" / "brainshard.js", site / name)
    with ThreadPoolExecutor() as pool:
        list(pool.map(lambda name: build(sources[name], site / name / "brainshard.wasm"), sources))


def wait(process, reports, log):
    """The page's report, or Chrome's own messages if it ends or takes a minute."""
    end = time.monotonic() + 60
    while time.monotonic() < end and process.poll() is None:
        try:
            return json.loads(reports.get(timeout=0.2))
        except queue.Empty:
            pass
    log.seek(0)
    sys.exit("Chrome ended, or the page did not report within 60 s. Chrome said:\n" + log.read()[:2000])


def main():
    browser = chrome()
    with tempfile.TemporaryDirectory(prefix="brainshard-page-", ignore_cleanup_errors=True) as tmp:
        tmp = Path(tmp)
        lay_out(tmp / "site", tmp)
        reports = queue.Queue()
        server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Site, reports, directory=tmp / "site"))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        with open(tmp / "chrome.log", "w+") as log:
            process = subprocess.Popen(
                [browser, "--headless", "--disable-gpu", "--no-first-run", "--disable-background-networking", "--js-flags=--expose-gc",
                 "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1", f"--user-data-dir={tmp / 'profile'}",
                 *os.environ.get("CHROME_FLAGS", "").split(), f"http://127.0.0.1:{server.server_port}/tests/page.html"],
                stdout=log, stderr=log)
            try:
                report = wait(process, reports, log)
            finally:
                process.terminate()
                process.wait(10)
                server.shutdown()
    for line in report["lines"]:
        print(line)
    sys.exit(not report["passed"])


if __name__ == "__main__":
    main()
