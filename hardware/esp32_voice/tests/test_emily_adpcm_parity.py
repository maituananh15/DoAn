import math
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from audio_codec import encode


def pcm_blocks():
    sine = [int(8000 * math.sin(2 * math.pi * 440 * i / 16000))
            for i in range(512)]
    extremes = [0, 32767, -32768, 1000, -1000, 5, -5]
    noise = []
    x = 1
    for _ in range(2048):
        x = (1103515245 * x + 12345) % (1 << 31)
        noise.append((x >> 15) - 32768)
    return sine, extremes, noise


class EmilyADPCMParityTests(unittest.TestCase):
    def test_cpp_encoding_matches_python(self):
        compiler = shutil.which("g++")
        if compiler is None:
            self.skipTest("g++ is not available")

        source = Path(__file__).with_name("emily_adpcm_check.cpp")
        with tempfile.TemporaryDirectory(prefix="emily-adpcm-") as directory:
            executable = Path(directory) / "emily_adpcm_check"
            build = subprocess.run(
                [compiler, "-std=c++17", "-O1", "-Wall", "-Wextra", "-Werror",
                 "-fno-exceptions", "-o", str(executable), str(source)],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(build.returncode, 0, build.stdout + build.stderr)
            dump = subprocess.run(
                [str(executable), "--dump"],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(dump.returncode, 0, dump.stdout + dump.stderr)

        lines = dump.stdout.splitlines()
        blocks = pcm_blocks()
        self.assertEqual(len(lines), len(blocks))
        for name, values, line in zip(("sine", "extremes", "noise"), blocks, lines):
            with self.subTest(block=name, count=len(values)):
                pcm = struct.pack("<" + "h" * len(values), *values)
                self.assertEqual(bytes.fromhex(line), encode(pcm))


if __name__ == "__main__":
    unittest.main()
