import unittest

from clean_kb import plan


def pts(source, keys, start=0):
    return [(f'{source}-{start + i:04d}', source, key) for i, key in enumerate(keys)]


class CleanKbTest(unittest.TestCase):
    def test_within_file_duplicates_keep_one(self):
        points = pts('A.doc', ['x', 'x', 'x', 'y'] + [f'a{i}' for i in range(20)])
        remove, report = plan(points)
        self.assertEqual(report['within_file'], 2)
        self.assertEqual(remove, ['A.doc-0001', 'A.doc-0002'])

    def test_near_duplicate_file_dropped_whole(self):
        shared = [f's{i}' for i in range(30)]
        points = pts('Big.doc', shared + ['b1', 'b2']) + pts('Copy.doc', shared + shared[:3] + ['only', 'only'])
        remove, report = plan(points)
        self.assertEqual(report['duplicate_files'], [('Copy.doc', 'Big.doc')])
        self.assertTrue(all(i.startswith('Copy.doc') for i in remove))
        # 33 overlapping chunks go; the copy's own chunk stays once.
        self.assertEqual(len(remove), 34)
        self.assertNotIn('Copy.doc-0033', remove)

    def test_partial_overlap_not_a_duplicate_file(self):
        points = pts('A.doc', [f's{i}' for i in range(30)]) + pts('B.doc', [f's{i}' for i in range(20)] + [f'b{i}' for i in range(20)])
        remove, report = plan(points)
        self.assertEqual(report['duplicate_files'], [])
        # 20 đoạn chung chỉ giữ một bản, ở B (nhiều đoạn hơn); 10 đoạn riêng của A vẫn còn.
        self.assertEqual(remove, [f'A.doc-{i:04d}' for i in range(20)])

    def test_same_text_in_different_files_kept_once(self):
        points = pts('Law1.doc', ['common'] + [f'a{i}' for i in range(5)]) + pts('Law2.doc', ['common'] + [f'b{i}' for i in range(4)])
        remove, report = plan(points)
        self.assertEqual(remove, ['Law2.doc-0000'])  # Law1 có nhiều đoạn hơn nên giữ bản của Law1
        self.assertEqual(report['cross_file'], 1)

    def test_in_force_copy_wins(self):
        points = pts('Old.doc', ['common'] + [f'a{i}' for i in range(9)]) + pts('New.doc', ['common', 'b0'])
        remove, _ = plan(points, valid_until={'Old.doc': 20210101, 'New.doc': 99991231})
        self.assertEqual(remove, ['Old.doc-0000'])

    def test_near_duplicate_keeps_in_force_file(self):
        shared = [f's{i}' for i in range(30)]
        points = pts('Old.doc', shared + ['o1', 'o2']) + pts('New.doc', shared)
        remove, report = plan(points, valid_until={'Old.doc': 20210101, 'New.doc': 99991231})
        self.assertEqual(report['duplicate_files'], [('Old.doc', 'New.doc')])
        self.assertTrue(all(i.startswith('Old.doc') for i in remove))
        self.assertEqual(len(remove), 30)

    def test_drafts_removed(self):
        points = pts('Du thao.doc', ['x', 'y']) + pts('Law.doc', ['x', 'z'])
        remove, report = plan(points, drafts={'Du thao.doc'})
        self.assertEqual(report['drafts'], {'Du thao.doc': 2})
        self.assertEqual(remove, ['Du thao.doc-0000', 'Du thao.doc-0001'])

    def test_off_topic_removed(self):
        points = pts('LUAT HON NHÂN.docx', ['h1', 'h1', 'h2']) + pts('A.doc', ['a'])
        remove, report = plan(points)
        self.assertEqual(report['off_topic'], {'LUAT HON NHÂN.docx': 3})
        self.assertEqual(len(remove), 3)


if __name__ == '__main__':
    unittest.main()
