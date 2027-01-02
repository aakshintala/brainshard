#!/usr/bin/env python3
"""Build the C library and run its boundary tests; see "Tests" in docs/design.md."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
STEP = "pub fn Core.step(mut c: Core, move input: Input) -> Vec<Output> {\n"
# No input is known that makes the core have a fault, so the tests of one run on a copy of the source that has this.
FAULT = '    if input is .Message { text } && text == "have a fault" { assert false }\n'


def run(*args, cwd):
    result = subprocess.run([str(a) for a in args], cwd=cwd, text=True, capture_output=True)
    if result.returncode:
        raise SystemExit(result.stdout + result.stderr)


def check(source, cases, out):
    """Build the library from `source`, and give what each run of `cases` printed and whether it passed."""
    out.mkdir()
    library = out / "libbrainshard.so"
    run("blood", "build", "native", "--emit", "cdylib", "--release", "--emit-header", out / "generated.h", "-o", library, cwd=source)
    run("cc", "-Wall", "-Wextra", "-Werror", "-I", HERE.parent, "-I", out, HERE / "host.c", library,
        "-Wl,-rpath," + str(out), "-pthread", "-o", out / "host", cwd=out)
    results = []
    for mode, how in ("one", ""), ("threads", ", each call on its own thread"), ("together", ", conversations at the same time"):
        ran = subprocess.run([out / "host", HERE / cases, mode], text=True, capture_output=True, timeout=60)
        label = cases + how
        results.append((f"{label}: {ran.stdout}{ran.stderr if ran.returncode else ''}".rstrip(), ran.returncode == 0))
    return results


def faulty_source(to):
    """A copy of the library's source in which the message "have a fault" has one."""
    for package in "core", "native":
        shutil.copytree(ROOT / package, to / package)
    (to / "workspace.blood").write_text('Workspace {\n    members: ["core", "native"]\n}\n')
    core = to / "core" / "lib.blood"
    text = core.read_text()
    assert text.count(STEP) == 1, "Core.step is not where the fault goes in"
    core.write_text(text.replace(STEP, STEP + FAULT))
    return to


def main():
    with tempfile.TemporaryDirectory(prefix="brainshard-boundary-") as tmp:
        tmp = Path(tmp)
        faulty = faulty_source(tmp / "source")
        with ThreadPoolExecutor() as pool:
            jobs = [pool.submit(check, ROOT, "cases.txt", tmp / "real"), pool.submit(check, faulty, "faults.txt", tmp / "faulty")]
            results = [result for job in jobs for result in job.result()]
    for text, _ in results:
        print(text)
    sys.exit(not all(passed for _, passed in results))


if __name__ == "__main__":
    main()
