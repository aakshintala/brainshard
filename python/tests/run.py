#!/usr/bin/env python3
"""Build the Python package, install it in a temporary directory and test it there; see "Tests" in docs/design.md."""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT / "native" / "boundary"))
from run import faulty_source, run  # noqa: E402


def main():
    with tempfile.TemporaryDirectory(prefix="brainshard-python-") as tmp:
        tmp = Path(tmp)
        pip = [sys.executable, "-m", "pip", "--disable-pip-version-check"]
        run(*pip, "wheel", "--no-deps", *sys.argv[1:], "-w", tmp / "dist", ROOT / "python", cwd=tmp)
        wheel, = (tmp / "dist").glob("*.whl")
        run(*pip, "install", "--no-deps", "--no-index", "--target", tmp / "real", wheel, cwd=tmp)
        # The same package, with a library in which one message has a fault.
        shutil.copytree(tmp / "real", tmp / "faulty")
        library, = (tmp / "faulty" / "brainshard").glob("libbrainshard.*")
        run("blood", "build", "native", "--emit", "cdylib", "--release", "-o", library, cwd=faulty_source(tmp / "source"))
        failed = False
        for package, tests in ("real", "test_package.py"), ("real", "test_core.py"), ("faulty", "test_fault.py"):
            env = {**os.environ, "PYTHONPATH": str(tmp / package), "PYTHONDONTWRITEBYTECODE": "1"}
            env.pop("OPENAI_API_KEY", None)
            failed |= subprocess.run([sys.executable, HERE / tests], cwd=tmp, env=env, timeout=120).returncode != 0
    sys.exit(failed)


if __name__ == "__main__":
    main()
