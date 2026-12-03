import io
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class PrepareVoiceInputTests(unittest.TestCase):
    def run_main(self, *args):
        from prepare_voice import main
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(list(args))
        return code, out.getvalue()

    def test_missing_recording_explains_what_to_do(self):
        code, out = self.run_main('khong_co_file_nay.wav', '--check')
        self.assertEqual(code, 1)
        self.assertIn('Không tìm thấy file', out)
        self.assertIn('khong_co_file_nay.wav', out)

    def test_unreadable_format_suggests_converting_to_wav(self):
        with tempfile.TemporaryDirectory() as folder:
            fake = Path(folder) / 'ghi_am.m4a'
            fake.write_bytes(b'not audio')
            code, out = self.run_main(str(fake), '--check')
        self.assertEqual(code, 1)
        self.assertIn('ffmpeg', out)


if __name__ == '__main__':
    unittest.main()
