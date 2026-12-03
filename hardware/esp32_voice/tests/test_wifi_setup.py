import sys,tempfile,unittest,stat
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from configure_wifi import prepare
class SetupTests(unittest.TestCase):
    def test_pairing_persists_without_collecting_wifi_credentials(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            target=prepare(root)
            token=(root/'.runtime/wifi-token').read_text().strip()
            self.assertRegex(token,r'^[0-9a-f]{64}$')
            self.assertIn(token,target.read_text())
            self.assertNotIn('WIFI_PASSWORD',target.read_text())
            prepare(root)
            self.assertEqual((root/'.runtime/wifi-token').read_text().strip(),token)
            self.assertEqual(stat.S_IMODE(target.stat().st_mode),0o600)
    def test_bad_existing_token_is_not_silently_replaced(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);(root/'.runtime').mkdir()
            (root/'.runtime/wifi-token').write_text('bad')
            with self.assertRaises(ValueError):prepare(root)
