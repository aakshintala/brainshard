#!/usr/bin/env python3
"""Measure the core using a native synthetic host; see docs/design.md."""
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "web"))
from build import build as build_page_library  # noqa: E402

# The size of a WASM file, its size with Brotli, and the bytes of memory that an instance starts with.
PAGE_LIBRARY = """
const file = require("fs").readFileSync(process.argv[1]);
const { exports } = new WebAssembly.Instance(new WebAssembly.Module(file));
console.log(file.length, require("zlib").brotliCompressSync(file).length, exports.memory.buffer.byteLength);
"""


def run(*args, env=None):
    result = subprocess.run(args, cwd=ROOT, env=env, text=True, capture_output=True)
    if result.returncode:
        raise SystemExit(result.stdout + result.stderr)
    return result.stdout + result.stderr


def main():
    with tempfile.TemporaryDirectory(prefix="brainshard-measure-") as tmp:
        tmp = Path(tmp)
        binary = tmp / "host"
        library = tmp / "libbrainshard.so"
        run("blood", "build", "measure.main", "--release", "-o", str(binary))
        run("blood", "build", "native", "--emit", "cdylib", "--release", "-o", str(library))
        build_page_library(ROOT, tmp / "brainshard.wasm")
        plain, brotli, memory = map(int, run("node", "-e", PAGE_LIBRARY, str(tmp / "brainshard.wasm")).split())
        values = {}
        for line in run(str(binary)).splitlines():
            key, value = line.split()
            values[key] = int(value)
        assert set(values) == {"restore_ns", "request_ns", "longest_fetch_ns", "retained_bytes"}
        env = dict(os.environ, BLOOD_OBJ_CACHE="0", BLOOD_NO_VERDICT_CACHE="1")
        profile = run("blood", "--self-profile", "--db", str(tmp / "db"), "test", "core", env=env)
        wall = re.search(r"profile: wall\s+([\d.]+) ms", profile)
        test = re.search(r"^test_run\s+([\d.]+)\s", profile, re.MULTILINE)
        if not wall or not test:
            raise SystemExit("Blood did not report test compilation and execution phases:\n" + profile)
        compile_ms = float(wall.group(1)) - float(test.group(1))
        sources = sorted((ROOT / "core").glob("*.blood"))
        counts = {"test": 0, "product": 0}
        for source in sources:
            kind = "test" if source.name.endswith("_tests.blood") else "product"
            counts[kind] += len(source.read_bytes().splitlines())
        print("Measurement                              Result")
        print(f"Request total (host + core)              {values['request_ns'] / 1e6:.2f} ms")
        print(f"Request longest core step                {values['longest_fetch_ns'] / 1e6:.2f} ms")
        print(f"Restore 30,000 entries (host + core)     {values['restore_ns'] / 1e6:.2f} ms")
        print(f"Retained allocations beyond log          {values['retained_bytes'] / 1048576:.2f} MiB")
        print(f"Whole native library                     {library.stat().st_size / 1024:.1f} KiB")
        print(f"Page library                             {plain / 1024:.1f} KiB")
        print(f"Page library, with Brotli                {brotli / 1024:.1f} KiB")
        print(f"Memory a page instance starts with       {memory / 1024:.1f} KiB")
        print(f"Cold test build, excluding test run      {compile_ms:.1f} ms")
        print(f"Core test / product lines                {counts['test']} / {counts['product']}")


if __name__ == "__main__":
    main()
