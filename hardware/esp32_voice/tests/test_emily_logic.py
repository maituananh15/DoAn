"""Run the host-side C++ checks for Emily's pure logic headers."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


class EmilyLogicTest(unittest.TestCase):
    @unittest.skipIf(shutil.which('g++') is None, 'g++ not installed')
    def test_logic_headers(self):
        source = Path(__file__).with_name('emily_logic_check.cpp')
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / 'emily_logic_check'
            build = subprocess.run(['g++', '-std=c++17', '-Wall', '-Wextra', '-Werror',
                                    '-o', str(binary), str(source)],
                                   capture_output=True, text=True)
            self.assertEqual(build.returncode, 0, build.stderr)
            run = subprocess.run([str(binary)], capture_output=True, text=True, timeout=30)
            self.assertEqual(run.returncode, 0, run.stderr)


if __name__ == '__main__':
    unittest.main()
