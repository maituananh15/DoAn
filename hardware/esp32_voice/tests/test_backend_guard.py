import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class DatabaseGuardTests(unittest.TestCase):
    def guarded(self, returned, alive):
        from backend_guard import guard_retrieve
        pings = []
        def ping():
            pings.append(1)
            return alive
        return guard_retrieve(lambda **kw: NS(n_returned=returned), ping), pings

    def test_empty_result_while_qdrant_down_is_reported_as_database_error(self):
        from backend_guard import DatabaseUnavailable, DATABASE_DOWN_MESSAGE
        retrieve, _ = self.guarded(0, alive=False)
        with self.assertRaises(DatabaseUnavailable) as caught:
            retrieve(pr_result=None, top_k=8)
        self.assertEqual(str(caught.exception), DATABASE_DOWN_MESSAGE)
        self.assertIn('cơ sở dữ liệu', DATABASE_DOWN_MESSAGE)

    def test_empty_result_with_qdrant_up_is_a_real_no_match(self):
        retrieve, _ = self.guarded(0, alive=True)
        self.assertEqual(retrieve(pr_result=None, top_k=8).n_returned, 0)

    def test_found_chunks_skip_the_health_check(self):
        retrieve, pings = self.guarded(3, alive=False)
        self.assertEqual(retrieve(pr_result=None, top_k=8).n_returned, 3)
        self.assertEqual(pings, [])

    def test_qdrant_ping_treats_client_errors_as_down(self):
        from backend_guard import qdrant_ping
        def refused(): raise ConnectionRefusedError()
        self.assertFalse(qdrant_ping(NS(get_collections=refused)))
        self.assertTrue(qdrant_ping(NS(get_collections=lambda: [])))


GPU_CANDIDATE_MULT = 4
GPU_RERANK_BATCH = 8


class RuntimeProfileTests(unittest.TestCase):
    def test_cpu_only_machine_uses_light_laptop_profile(self):
        from backend_guard import choose_profile
        profile = choose_profile(cuda_available=False, override='')
        self.assertEqual(profile, {'name': 'laptop', 'retrieve_top_k': 16, 'candidate_mult': 2,
                                   'article_expansion': False, 'rerank_max_length': 512, 'rerank_batch': 8})

    def test_gpu_machine_keeps_full_retrieval(self):
        from backend_guard import choose_profile
        profile = choose_profile(cuda_available=True, override='')
        self.assertEqual(profile, {'name': 'gpu', 'retrieve_top_k': 16, 'candidate_mult': GPU_CANDIDATE_MULT,
                                   'article_expansion': True, 'rerank_max_length': 1024,
                                   'rerank_batch': GPU_RERANK_BATCH})

    def test_explicit_override_wins_over_detection(self):
        from backend_guard import choose_profile
        self.assertEqual(choose_profile(cuda_available=False, override='gpu')['name'], 'gpu')
        self.assertEqual(choose_profile(cuda_available=True, override='laptop')['name'], 'laptop')

    def test_unknown_override_is_rejected(self):
        from backend_guard import choose_profile
        with self.assertRaises(ValueError):
            choose_profile(cuda_available=True, override='fast')


if __name__ == '__main__':
    unittest.main()
