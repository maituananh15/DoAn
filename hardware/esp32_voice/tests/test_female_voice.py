import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

class FemaleVoiceTests(unittest.TestCase):
    def test_missing_new_voice_never_uses_old_male_asset(self):
        from voice_assets import select_assets
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for name in ("config.json","model.pth","vocab_xtts.json","vi_man_latents.pth"):
                (root/name).touch()
            with self.assertRaises(FileNotFoundError): select_assets(root)

    def test_new_voice_and_matching_vocab_are_required(self):
        from voice_assets import select_assets
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for name in ("config.json","model.pth","vocab_xtts.json","voice_main.pth"):
                (root/name).touch()
            self.assertEqual(select_assets(root), (root/"vocab_xtts.json",root/"voice_main.pth"))
            (root/"vocab_xtts.json").unlink()
            (root/"vocab.json").touch()
            with self.assertRaises(FileNotFoundError): select_assets(root)

    def test_female_uses_natural_speed_and_reference_sampling(self):
        import numpy as np
        from clear_tts import configure_inference
        calls=[]
        def inference(**kwargs):
            calls.append(kwargs)
            return {"wav":np.full(24000,.1,dtype=np.float32)}
        configure_inference(inference)(text="Xin chào, mình là Bảo.")
        self.assertEqual((calls[0]["speed"],calls[0]["top_k"],calls[0]["top_p"]),(1.,10,.5))
