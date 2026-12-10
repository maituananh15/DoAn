import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path

from eval_truy_hoi import gold_sources, first_hit, metrics


class RetrievalScores(unittest.TestCase):
    def test_document_and_article_must_both_match(self):
        gold = gold_sources({'source': 'Luật-A.doc | Điều 6',
                             'nguon_tuong_duong': ['Nghị-định-B.docx | Điều 12a']})
        rows = [{'file': 'Luật-B.doc', 'dieu': 'Điều 6. Ví dụ'},
                {'file': 'Luật-A.doc', 'dieu': 'Điều 60'},
                {'file': 'Nghị-định-B.docx', 'dieu': 'ĐIỀU 12a. Ví dụ'}]
        self.assertEqual(first_hit(rows, gold), 3)
        self.assertIsNone(first_hit(rows[:2], gold))

    def test_unlabelled_and_alternative_only(self):
        self.assertFalse(gold_sources({'source': 'Rà soát nội bộ'}))
        self.assertFalse(gold_sources({'source': 'A.doc | Mẫu số 2'}))
        self.assertEqual(gold_sources({'source': '', 'nguon_tuong_duong': ['A.doc | Điều 4']}), {('a.doc', '4')})

    def test_mrr_cutoff_misses_and_empty_denominator(self):
        scores = metrics([1, 2, None, 11], [1, 3, 5, 10])
        self.assertEqual(scores['recall@1'], 0.25)
        self.assertEqual(scores['recall@3'], 0.5)
        self.assertEqual(scores['mrr@10'], 0.375)
        self.assertIsNone(metrics([], [10])['recall@10'])


@unittest.skipUnless(find_spec('torch') and find_spec('transformers'), 'cần môi trường RAG')
class StreamingParity(unittest.TestCase):
    def test_same_outputs_as_full_tiny_transformers(self):
        import torch
        from transformers import XLMRobertaConfig, XLMRobertaModel, XLMRobertaForSequenceClassification
        from eval_rag_layers import LocalXLMR

        torch.manual_seed(8)
        cfg = XLMRobertaConfig(vocab_size=32, hidden_size=12, num_attention_heads=3,
                               intermediate_size=16, num_hidden_layers=2, num_labels=1)
        batches = []
        for ids in ([[0, 4, 2, 1], [0, 3, 5, 2]], [[0, 9, 2]]):
            tokens = torch.tensor(ids)
            batches.append({'input_ids': tokens, 'attention_mask': tokens.ne(1).long()})
        with tempfile.TemporaryDirectory() as tmp, torch.inference_mode():
            for cls, classifier in [(XLMRobertaModel, False), (XLMRobertaForSequenceClassification, True)]:
                model = cls(cfg).eval()
                model.save_pretrained(tmp)
                expected = []
                for batch in batches:
                    out = model(**batch)
                    if classifier:
                        expected.extend(out.logits[:, 0].sigmoid())
                    else:
                        mask = batch['attention_mask'].unsqueeze(-1)
                        mean = (out.last_hidden_state * mask).sum(1) / mask.sum(1)
                        expected.extend(torch.nn.functional.normalize(mean))
                got = LocalXLMR(Path(tmp), 'cpu', classifier).forward(batches)
                torch.testing.assert_close(got, torch.stack(expected), atol=1e-6, rtol=1e-5)
