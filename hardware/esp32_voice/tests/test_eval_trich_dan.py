import json
import tempfile
import unicodedata
import unittest
from pathlib import Path

from eval_trich_dan import Documents, Knowledge, extract, iter_turns

BHXH = 'Luật-41-2024-QH15.docx'
BHYT = 'Văn-bản-hợp-nhất-40-VBHN-VPQH.docx'
ND = 'Nghị-định-135-2020-NĐ-CP.docx'
TT = 'Thông-tư-12-2025-TT-BNV.docx'
BLLD = 'Bộ-luật-45-2019-QH14.docx'
VL = 'Luật-74-2025-QH15.docx'
AT = 'Luật-84-2015-QH13.doc'
DS = 'Luật-113-2025-QH15.docx'
QD = 'Quyết-định-366-QĐ-BHXH.docx'
DOCS = Documents([BHXH, BHYT, ND, TT, BLLD, VL, AT, DS, QD])


def addresses(text):
    return [(c['file'], c['article'], c['clause'], c['point']) for c in extract(text, DOCS)]


class Parsing(unittest.TestCase):
    def test_notations(self):
        cases = [
            ('khoản 1 Điều 64 Luật BHXH 2024', BHXH, '64', '1', ''),
            ('Điều 64 Luật số 41/2024/QH15', BHXH, '64', '', ''),
            ('điểm a khoản 1 Điều 64 Luật Bảo hiểm xã hội số 41/2024/QH15', BHXH, '64', '1', 'a'),
            ('ĐIỂM Đ, KHOẢN 2, ĐIỀU 6 CỦA LUẬT BHXH', BHXH, '6', '2', 'đ'),
            ('Luật BHXH năm 2024, Điều 64', BHXH, '64', '', ''),
            ('Bộ luật Lao động số 45/2019/QH14, Điều 169', BLLD, '169', '', ''),
            ('theo Điều 169 của BLLĐ 2019', BLLD, '169', '', ''),
            ('theo Điều 7 Luật Việc làm 2025', VL, '7', '', ''),
            ('Điều 2 Luật Dân số số 113/2025/QH15', DS, '2', '', ''),
            ('Điều 3 Luật An toàn, vệ sinh lao động', AT, '3', '', ''),
            ('Điều 3 Luật ATVSLĐ', AT, '3', '', ''),
            ('Điều 22 Luật BHYT', BHYT, '22', '', ''),
            ('Điều 22 Luật Bảo hiểm y tế, Văn bản hợp nhất số 40/VBHN-VPQH', BHYT, '22', '', ''),
            ('Điều 4 Nghị định 135/2020/NĐ-CP', ND, '4', '', ''),
            ('Điều 4 NĐ 135/2020', ND, '4', '', ''),
            ('Điều 4 nghị định số 135', ND, '4', '', ''),
            ('Điều 9 Thông tư 12/2025/TT-BNV', TT, '9', '', ''),
            ('tại Điều 9 TT số 12/2025/TT-BNV', TT, '9', '', ''),
            ('khoản 2.2 Điều 1 Quyết định số 366/QĐ-BHXH', QD, '1', '2.2', ''),
            ('theo Điều 4a (135/2020/NĐ-CP)', ND, '4a', '', ''),
            ('Luật 41/2024/QH15: Điều 5, khoản 3, điểm d', BHXH, '5', '3', 'd'),
            ('Điều 5 khoản 3 Luật BHXH', BHXH, '5', '3', ''),
            ('điểm b Điều 6 Thông tư số 12/2025/TT-BNV', TT, '6', '', 'b'),
            ('**khoản 1 Điều 64** Luật BHXH', BHXH, '64', '1', ''),
            (unicodedata.normalize('NFD', 'Điều 12 Luật BHXH'), BHXH, '12', '', ''),
            ('khoản 1\nĐiều 5 Luật BHXH', BHXH, '5', '1', ''),
            ('Điều 05 Luật BHXH', BHXH, '5', '', ''),
            ('dieu 7 Luat Bao hiem xa hoi 2024', BHXH, '7', '', ''),
            ('Điều 1 Nghị định 135/2020/NĐ–CP', ND, '1', '', ''),
            ('theo Luật số 41/2024/QH15', BHXH, '', '', ''),
            ('Điều 64 Luật BHXH 2014', None, '64', '', ''),
            ('Điều 64 Luật BHXH năm 2014 số 41/2024/QH15', None, '64', '', ''),
            ('Điều 4 Nghị định năm 2021 số 135/2020/NĐ-CP', None, '4', '', ''),
            ('Điều 64 Luật số 99/2099/QH99', None, '64', '', ''),
            ('khoản 3 Điều 45', None, '45', '3', ''),
        ]
        for text, doc, art, clause, point in cases:
            with self.subTest(text=text):
                self.assertEqual(addresses(text), [(doc, art, clause, point)])

    def test_lists_and_document_scope(self):
        self.assertEqual(addresses('điểm a, b khoản 1 Điều 6 Luật BHXH'),
                         [(BHXH, '6', '1', 'a'), (BHXH, '6', '1', 'b')])
        self.assertEqual(addresses('khoản 1 và khoản 2 Điều 6 Luật BHXH'),
                         [(BHXH, '6', '1', ''), (BHXH, '6', '2', '')])
        self.assertEqual(addresses('Điều 66 và Điều 99 Luật BHXH'),
                         [(BHXH, '66', '', ''), (BHXH, '99', '', '')])
        self.assertEqual(addresses('Điều 6, 7 và 8 Luật BHXH'), [(BHXH, n, '', '') for n in ('6','7','8')])
        self.assertEqual(addresses('khoản 1 Điều 6 Luật BHXH và khoản 2 Điều 7 NĐ 135/2020'),
                         [(BHXH, '6', '1', ''), (ND, '7', '2', '')])
        self.assertEqual(addresses('Theo Điều 6 Luật BHXH, có quy định. Theo Điều 7 của Luật này, xét tiếp.'),
                         [(BHXH, '6', '', ''), (BHXH, '7', '', '')])
        self.assertEqual(addresses('Điều kiện để hưởng sau 15 năm là gì?'), [])

    def test_local_numbers(self):
        citations = extract('Theo Điều 6 Luật BHXH, tỷ lệ 45%. Mức 1.800.000 đồng (Điều 7 NĐ 135/2020).', DOCS)
        self.assertEqual([c['numbers'] for c in citations], [['45'], ['1800000']])
        self.assertEqual(extract('Theo khoản 2 Điều 6 Luật BHXH 2024, đủ điều kiện.', DOCS)[0]['numbers'], [])

    def test_repeated_article_and_merged_law(self):
        text = 'Điều 22 Luật BHYT quy định. Theo khoản 5 Điều 22 Luật này, có quyền. Tại Điều 22, cũng vậy.'
        self.assertEqual(addresses(text), [(BHYT,'22','',''), (BHYT,'22','5',''), (BHYT,'22','','')])
        text = 'Điều 6 Luật BHXH quy định. Điều 6 Luật BHXH 2014 có quy định khác.'
        self.assertIsNone(addresses(text)[1][0])

    def test_internal_cross_reference_in_same_sentence(self):
        text = 'Theo khoản 2 Điều 8 Luật BHXH, trường hợp thuộc khoản 1 Điều 7 thì tối đa 04 người.'
        refs = extract(text, DOCS)
        self.assertEqual([(c['file'], c['numbers']) for c in refs], [(BHXH, ['4']), (BHXH, [])])
        self.assertEqual(addresses('Theo Điều 22 Luật BHYT, hưởng theo khoản 1 Điều này.'),
                         [(BHYT, '22', '', ''), (BHYT, '22', '1', '')])
        independent = extract('Theo Điều 8 Luật BHXH, tối đa 04 người, còn theo Điều 7 thì tối đa 12 người.', DOCS)
        self.assertEqual([(c['file'], c['numbers']) for c in independent], [(BHXH, ['4']), (BHXH, ['12'])])

    def test_incomplete_point_cannot_match_arbitrary_article(self):
        ref = extract('Theo điểm b mục trong Thông tư 12/2025/TT-BNV, tỷ lệ 50%.', DOCS)[0]
        kb = Knowledge(DOCS)
        result = kb.check(ref, [{'van_ban': TT, 'dieu': 'Điều 3', 'khoan': 'khoản 1'}], [])
        self.assertEqual((result['exists'],result['relevant'],result['number_match']), (False,False,False))

    def test_bare_demonstrative_needs_legal_context(self):
        text = 'Theo Điều 8 Luật BHXH, có quy định. Như vậy có thể áp dụng. Điều này có nghĩa là đủ điều kiện.'
        self.assertEqual(addresses(text), [(BHXH, '8', '', '')])
        self.assertEqual(addresses('Theo Điều 8 Luật BHXH, mức hưởng được quy định tại điều này.'),
                         [(BHXH, '8', '', ''), (BHXH, '8', '', '')])


class Grounding(unittest.TestCase):
    def test_point_includes_common_clause_intro_only(self):
        kb = Knowledge(DOCS)
        kb.add('test', {'source_file': BHXH, 'dieu': 'Điều 6', 'khoan': '1. Ví dụ',
                        'raw_text': 'Điều 6. Ví dụ\n1. Đủ 15 năm và thuộc các trường hợp sau:\na) Đủ tuổi;\nb) Đủ 30 năm.'})
        for number, expected in [(15, True), (30, False)]:
            c = extract(f'Theo điểm a khoản 1 Điều 6 Luật BHXH, đủ {number} năm.', DOCS)[0]
            self.assertEqual(kb.check(c, [], [])['number_match'], expected)

    def test_original_article_when_payload_has_no_article_name(self):
        kb = Knowledge(DOCS)
        kb.add_original(BHXH, ['Điều 7. Ví dụ', '1. Đủ 20 năm.', 'Điều 8. Ví dụ', '1. Đủ 12 năm.'])
        c = extract('Theo khoản 1 Điều 7 Luật BHXH, đủ 12 năm.', DOCS)[0]
        check = kb.check(c, [], [])
        self.assertEqual((check['exists'], check['number_match']), (True,False))
    def test_point_scope_and_reference_numbers(self):
        kb = Knowledge(DOCS)
        kb.add('doc-1', {'source_file': BHXH, 'dieu': 'Điều 6. Ví dụ', 'khoan': '1. Ví dụ',
                          'raw_text': 'Điều 6. Ví dụ\n1. Số giả để kiểm thử:\na) Tỷ lệ 05% theo Điều 17;\nb) Tỷ lệ 18%.'})
        sources = [{'van_ban': 'Luật BHXH 2024', 'dieu': 'Điều 6', 'khoan': 'khoản 2'}]
        def check(claim, gold=()):
            return kb.check(extract(claim, DOCS)[0], sources, gold)
        a = check('Theo điểm a khoản 1 Điều 6 Luật BHXH, tỷ lệ 5%.', [(BHXH.casefold(), '6')])
        self.assertEqual((a['exists'],a['relevant'],a['number_match']), (True,True,True))
        for number in ('17','18'):
            b = check('Theo điểm a khoản 1 Điều 6 Luật BHXH, tỷ lệ '+number+'%.')
            self.assertEqual((b['relevant'],b['number_match']), (False,False))
        self.assertFalse(check('Theo điểm c khoản 1 Điều 6 Luật BHXH, tỷ lệ 5%.')['exists'])
        self.assertIsNone(check('Theo Điều 6 Luật BHXH, đủ điều kiện.')['number_match'])

    def test_jsonl_and_nested_results_use_each_turn_once(self):
        turn = {'question': 'câu một', 'answer': 'có', 'sources': []}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'on.json'
            path.write_text(json.dumps([{'id': 'A', 'question': 'câu hai', 'answer': 'B',
                'turns': [turn, dict(turn, question='câu hai', answer='B')]}]))
            self.assertEqual([t['answer'] for t in iter_turns(path)], ['có','B'])
            path = Path(tmp) / 'turns-off.jsonl'
            path.write_text(json.dumps(turn))
            self.assertEqual([t['answer'] for t in iter_turns(path)], ['có'])
