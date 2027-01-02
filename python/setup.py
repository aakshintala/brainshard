"""Puts the native library in the package; see "The Python package, as built" in docs/design.md."""
from pathlib import Path
import shutil
import subprocess
import sys

from setuptools import setup
from setuptools.command.bdist_wheel import bdist_wheel
from setuptools.command.build_py import build_py

ROOT = Path(__file__).resolve().parent.parent
LIBRARY = "libbrainshard.dylib" if sys.platform == "darwin" else "libbrainshard.so"


class Build(build_py):
    def run(self):
        super().run()
        package = Path(self.build_lib).resolve() / "brainshard"
        shutil.copy(ROOT / "LICENSE", package)
        subprocess.run(["blood", "build", "native", "--emit", "cdylib", "--release", "-o", package / LIBRARY], cwd=ROOT, check=True)


class Wheel(bdist_wheel):
    """One wheel for each platform. It fits every Python 3, because the library does not use Python's C interface."""

    def finalize_options(self):
        super().finalize_options()
        self.root_is_pure = False

    def get_tag(self):
        return "py3", "none", super().get_tag()[2]


setup(cmdclass={"build_py": Build, "bdist_wheel": Wheel})
