#!/usr/bin/env python3
"""Build web/brainshard.wasm, which brainshard.js loads; see "The page library, as built" in docs/design.md."""
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parent.parent


def build(source, out):
    """Build the library from the workspace at `source`. Each conversation has an instance, so its stack is small."""
    result = subprocess.run(
        ["blood", "build", "native", "--target", "wasm32-unknown-unknown", "--emit", "cdylib", "--release", "--opt", "z",
         "--wasm-stack-size", "131072", "-o", str(out)], cwd=source, text=True, capture_output=True)
    if result.returncode:
        raise SystemExit(result.stdout + result.stderr)


if __name__ == "__main__":
    build(ROOT, ROOT / "web" / "brainshard.wasm")
