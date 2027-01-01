"""Throwaway: tones.py FOLDER makes stand-ins for the speech files: a tone of its own for each, which `standin.py` knows."""
import array
import math
import os
import sys

TONES = {"hello": (300, 1.6), "story": (400, 1.8), "stop": (500, 1.2), "weather": (600, 1.4), "first": (700, 1.5)}


def make(folder):
    os.makedirs(folder, exist_ok=True)
    for name, (hz, s) in TONES.items():
        with open(os.path.join(folder, name + ".pcm"), "wb") as f:
            array.array("h", (int(9000 * math.sin(2 * math.pi * hz * i / 24000)) for i in range(int(24000 * s)))).tofile(f)


if __name__ == "__main__":
    make(sys.argv[1])
