"""Chạy bằng .runtime/rag-venv (post_retrieval cần dotenv), như tests.test_post_retrieval_scope."""
import importlib
import logging
import sys
import unittest
from pathlib import Path

VOICE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(VOICE))
sys.path.insert(0, str(VOICE.parents[1] / 'rag_system'))

from tests.rag_env import skip_without_rag_venv  # noqa: E402

skip_without_rag_venv()

import post_retrieval  # noqa: E402
from retrieval import RetrievedChunk  # noqa: E402
import scope_fix  # noqa: E402


def setUpModule():
    logging.disable(logging.CRITICAL)


def tearDownModule():
    logging.disable(logging.NOTSET)


# Trích nguyên văn raw_text trong Qdrant (Luật 41/2024/QH15).
DIEU_64 = ('Điều 64. Đối tượng và điều kiện hưởng lương hưu\n1. Đối tượng quy định tại các điểm a, b, c, g, h, '
           'i, k, l, m và n khoản 1 và khoản 2 Điều 2 của Luật này khi nghỉ việc có thời gian đóng bảo hiểm xã '
           'hội bắt buộc từ đủ 15 năm trở lên thì được hưởng lương hưu nếu thuộc một trong các trường hợp sau đây: '
           '… làm việc ở vùng có điều kiện kinh tế - xã hội đặc biệt khó khăn bao gồm cả thời gian làm việc ở nơi '
           'có phụ cấp khu vực hệ số 0,7 trở lên trước ngày 01 tháng 01 năm 2021;')
DIEU_50_K4 = ('Điều 50. Đối tượng và điều kiện hưởng chế độ thai sản\n4. Đối tượng đủ điều kiện quy định tại khoản 2 '
              'hoặc khoản 3 hoặc khoản 5 Điều này mà chấm dứt hợp đồng lao động, hợp đồng làm việc hoặc thôi việc '
              'trước thời điểm sinh con hoặc nhận con khi nhờ mang thai hộ hoặc nhận nuôi con nuôi dưới 06 tháng '
              'tuổi thì vẫn được hưởng chế độ thai sản')
DIEU_70 = ('Điều 70. Hưởng bảo hiểm xã hội một lần\n1. Đối tượng quy định tại khoản 1 Điều 2 của Luật này đã chấm '
           'dứt tham gia bảo hiểm xã hội mà có đề nghị thì được hưởng bảo hiểm xã hội một lần nếu thuộc một trong '
           'các trường hợp sau đây:\na) Đủ tuổi hưởng lương hưu mà chưa đủ 15 năm đóng bảo hiểm xã hội.')
DIEU_141 = ('Điều 141. Quy định chuyển tiếp\n6. Người đang hưởng trợ cấp mất sức lao động … khi chết thì thân nhân '
            'được giải quyết chế độ tử tuất theo quy định của Chính phủ.')


def chunk(dieu, raw_text):
    return RetrievedChunk(chunk_id=dieu, text=raw_text, raw_text=raw_text, source_file='Luật-41-2024-QH15.docx',
                          chuong='', dieu=dieu, khoan='', chunk_type='legal', vector_score=0.5, rerank_score=0.9)


class ScopeFixTests(unittest.TestCase):
    def setUp(self):
        importlib.reload(post_retrieval)
        scope_fix.apply(post_retrieval)

    def tearDown(self):
        importlib.reload(post_retrieval)

    def hist(self, query, c):
        post_retrieval.historical_scope_check(query=query, chunks=[c])
        return c.rerank_score

    def test_article_64_not_historical(self):
        c = chunk('Điều 64. Đối tượng và điều kiện hưởng lương hưu', DIEU_64)
        self.assertEqual(self.hist('Cần đóng bảo hiểm xã hội tối thiểu bao nhiêu năm để được hưởng lương hưu?', c), 0.9)

    def test_article_50_k4_not_historical(self):
        c = chunk('Điều 50. Đối tượng và điều kiện hưởng chế độ thai sản', DIEU_50_K4)
        self.assertEqual(self.hist('Tôi đã thôi việc trước lúc sinh con, có mất quyền hưởng thai sản không?', c), 0.9)

    def test_transitional_article_still_historical(self):
        c = chunk('Điều 141. Quy định chuyển tiếp', DIEU_141)
        self.assertLess(self.hist('Thân nhân người hưởng trợ cấp mất sức lao động được hưởng gì?', c), 0.9)

    def test_topic_uses_article_title(self):
        c = chunk('Điều 70. Hưởng bảo hiểm xã hội một lần', DIEU_70)
        post_retrieval.topic_consistency_check(query='Nghỉ việc bao lâu thì được rút bảo hiểm xã hội một lần?',
                                               chunks=[c])
        self.assertEqual(c.rerank_score, 0.9)

    def test_topic_still_penalizes_other_topic(self):
        c = chunk('Điều 64. Đối tượng và điều kiện hưởng lương hưu', DIEU_64)
        post_retrieval.topic_consistency_check(query='Lao động nữ sinh con được nghỉ thai sản bao lâu?', chunks=[c])
        self.assertLess(c.rerank_score, 0.9)
        self.assertGreater(c.rerank_score, 0.0)

    def test_original_module_penalizes_article_64(self):
        importlib.reload(post_retrieval)
        c = chunk('Điều 64. Đối tượng và điều kiện hưởng lương hưu', DIEU_64)
        self.assertLess(self.hist('Cần đóng bảo hiểm xã hội tối thiểu bao nhiêu năm để được hưởng lương hưu?', c), 0.9)


if __name__ == '__main__':
    unittest.main()
