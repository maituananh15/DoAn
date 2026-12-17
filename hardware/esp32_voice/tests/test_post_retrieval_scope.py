import os
import runpy
import sys
import unicodedata
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.rag_env import skip_without_rag_venv

skip_without_rag_venv()

RAG_SYSTEM = Path(__file__).resolve().parents[3] / "rag_system"
sys.path.insert(0, str(RAG_SYSTEM))

# Retrieval initializes BM25 on import; these tests must not load any model.
with patch.dict(os.environ, {"GEMINI_API_KEY": "test-only"}), \
        patch("dotenv.load_dotenv", return_value=False), \
        patch("fastembed.SparseTextEmbedding", return_value=None):
    import post_retrieval as post
    from retrieval import RetrievedChunk


RETIREMENT_QUERY = "Tuổi nghỉ hưu của lao động nam năm 2026 là bao nhiêu?"
MILITARY_QUERY = "Quân nhân nghỉ hưu ở tuổi bao nhiêu?"


def make_chunk(chunk_id="chunk", *, source_file="Luat-BHXH.docx", chuong="",
               dieu="Điều 1. Quy định chung", khoan="", raw_text="Quy định chung.",
               chunk_type="legal", rerank_score=0.95):
    return RetrievedChunk(
        chunk_id=chunk_id, text=raw_text, raw_text=raw_text,
        source_file=source_file, chuong=chuong, dieu=dieu, khoan=khoan,
        chunk_type=chunk_type, vector_score=0.8, rerank_score=rerank_score,
    )


def military_table():
    return make_chunk(
        "military", source_file="08_ND-157-2025_luc-luong-vu-trang.doc",
        dieu="Điều 12. Đối tượng và điều kiện hưởng lương hưu",
        raw_text="[BẢNG]\nLao động nam: 2026 | 56 tuổi 6 tháng",
        chunk_type="table", rerank_score=0.99,
    )


def generic_chunks(count=3):
    return [make_chunk(f"generic-{index}", rerank_score=0.90 + index * 0.01)
            for index in range(count)]


class ScopeConsistencyTests(unittest.TestCase):
    def test_general_pension_article_keeps_score_despite_special_cases_in_body(self):
        chunk = make_chunk(
            source_file="01_VBHN-19-2026_Luat-BHXH-hop-nhat.docx",
            dieu="Điều 64. Đối tượng và điều kiện hưởng lương hưu",
            khoan="2. Người làm nghề nặng nhọc, độc hại.",
            raw_text="Người lao động đóng BHXH từ đủ 15 năm; người làm nghề "
                     "nặng nhọc, độc hại; lực lượng vũ trang; "
                     "phụ cấp khu vực hệ số 0,7.",
            rerank_score=0.971,
        )
        query = "Cần đóng bảo hiểm xã hội tối thiểu bao nhiêu năm để được hưởng lương hưu?"

        kept = post.scope_consistency_check(query, [chunk, *generic_chunks()])

        self.assertIn(chunk, kept)
        self.assertEqual(chunk.rerank_score, 0.971)
        self.assertEqual(len(kept), 4)

    def test_general_sickness_articles_keep_score_despite_hazardous_work_in_body(self):
        query = "Người lao động bị ốm được nghỉ tối đa bao nhiêu ngày một năm?"
        for source, heading in (
            ("01_VBHN-19-2026_Luat-BHXH-hop-nhat.docx",
             "Điều 43. Thời gian hưởng chế độ ốm đau"),
            ("Thong-tu-12.docx", "Điều 4. Thời gian hưởng chế độ ốm đau"),
        ):
            with self.subTest(source=source):
                chunk = make_chunk(source_file=source, dieu=heading,
                                   raw_text="Làm nghề nặng nhọc, độc hại: 40 ngày.",
                                   rerank_score=0.997)

                kept = post.scope_consistency_check(query, [chunk, *generic_chunks()])

                self.assertIn(chunk, kept)
                self.assertEqual(chunk.rerank_score, 0.997)

    def test_unasked_military_table_is_penalized_and_dropped_with_three_generic_chunks(self):
        special = military_table()
        normal = make_chunk(
            "normal", source_file="ND 135-20 Tuổi nghỉ hưu.docx",
            dieu="Điều 4. Tuổi nghỉ hưu trong điều kiện lao động bình thường",
            raw_text="Năm 2026, lao động nam nghỉ hưu ở tuổi 61 tuổi 6 tháng.",
        )

        kept = post.scope_consistency_check(
            RETIREMENT_QUERY, [special, normal, *generic_chunks(2)],
        )

        self.assertAlmostEqual(special.rerank_score, post.penalize_score(0.99, post.SCOPE_PENALTY))
        self.assertNotIn(special, kept)
        self.assertIn(normal, kept)
        self.assertEqual(normal.rerank_score, 0.95)
        self.assertEqual(len(kept), 3)
        self.assertEqual([chunk.chunk_id for chunk in kept],
                         ["normal", "generic-1", "generic-0"])

    def test_military_question_keeps_military_table_without_penalty(self):
        special = military_table()

        kept = post.scope_consistency_check(MILITARY_QUERY, [special, *generic_chunks()])

        self.assertIn(special, kept)
        self.assertEqual(special.rerank_score, 0.99)

    def test_early_retirement_heading_is_penalized_for_normal_retirement_query(self):
        chunk = make_chunk(
            source_file="ND 135-20 Tuổi nghỉ hưu.docx",
            dieu="Điều 5. Nghỉ hưu ở tuổi thấp hơn tuổi nghỉ hưu "
                 "trong điều kiện lao động bình thường",
        )

        kept = post.scope_consistency_check(RETIREMENT_QUERY, [chunk, *generic_chunks()])

        self.assertAlmostEqual(chunk.rerank_score, post.penalize_score(0.95, post.SCOPE_PENALTY))
        self.assertNotIn(chunk, kept)

    def test_negative_scope_still_penalizes_body_exactly_once(self):
        chunk = make_chunk(dieu="Điều 43. Thời gian hưởng chế độ ốm đau",
                           raw_text="Làm nghề nặng nhọc, độc hại được nghỉ 40 ngày.")
        query = "Tôi không làm nghề nặng nhọc, độc hại thì ốm được nghỉ bao nhiêu ngày?"

        kept = post.scope_consistency_check(query, [chunk, *generic_chunks()])

        self.assertIn(chunk, kept)
        self.assertAlmostEqual(chunk.rerank_score, post.penalize_score(0.95, post.SCOPE_PENALTY))

    def test_multiple_unasked_scopes_apply_one_penalty(self):
        chunk = military_table()
        chunk.dieu = "Điều 5. Nghỉ hưu trước tuổi"

        post.scope_consistency_check(RETIREMENT_QUERY, [chunk])

        self.assertAlmostEqual(chunk.rerank_score, post.penalize_score(0.99, post.SCOPE_PENALTY))


class ScopeHeadingTests(unittest.TestCase):
    def test_heading_excludes_clause_and_body_when_article_is_present(self):
        chunk = make_chunk(source_file="Luat.docx", chuong="Chương I. Quy định chung",
                           dieu="Điều 2. Đối tượng áp dụng", khoan="Quân nhân",
                           raw_text="Nghỉ hưu trước tuổi; phụ cấp khu vực.")

        self.assertEqual(post._chunk_scope_heading(chunk),
                         "Luat.docx Chương I. Quy định chung Điều 2. Đối tượng áp dụng")
        self.assertEqual(post._chunk_special_scopes(chunk), [])

    def test_missing_article_uses_first_nonempty_line(self):
        chunk = make_chunk(dieu="", raw_text="\n \nChương II. CHẾ ĐỘ HƯU TRÍ "
                           "ĐỐI VỚI QUÂN NHÂN\nNghỉ hưu trước tuổi.")

        self.assertEqual(post._chunk_special_scopes(chunk), ["armed_forces"])

    def test_missing_article_skips_table_marker_and_blank_lines(self):
        for marker in ("[BẢNG]", "[BẢNG] 1"):
            with self.subTest(marker=marker):
                chunk = make_chunk(dieu="", raw_text=f"\n  {marker}\n\nĐiều 3. Quân nhân ...\n")

                self.assertEqual(post._chunk_scope_heading(chunk),
                                 "Luat-BHXH.docx  Điều 3. Quân nhân ...")
                self.assertEqual(post._chunk_special_scopes(chunk), ["armed_forces"])

    def test_fallback_heading_is_limited_to_200_characters(self):
        first_line = "a" * 200 + " quân nhân"
        chunk = make_chunk(dieu="", raw_text=f"{first_line}\nNghỉ hưu trước tuổi")

        self.assertEqual(post._chunk_scope_heading(chunk), "Luat-BHXH.docx  " + "a" * 200)
        self.assertEqual(post._chunk_special_scopes(chunk), [])

    def test_fallback_does_not_scan_body_after_first_heading(self):
        chunk = make_chunk(dieu="", raw_text="Điều 43. Thời gian hưởng chế độ ốm đau\n"
                           "Nặng nhọc, độc hại; quân nhân; phụ cấp khu vực.")

        self.assertEqual(post._chunk_special_scopes(chunk), [])

    def test_empty_or_table_marker_only_body_has_no_special_scope(self):
        for raw_text in ("", "\n \n", "[BẢNG]\n"):
            with self.subTest(raw_text=raw_text):
                self.assertEqual(post._chunk_special_scopes(make_chunk(dieu="", raw_text=raw_text)), [])

    def test_filename_scope_matching_handles_accents_case_and_separators(self):
        for source_file in (
            "08_ND-157-2025_luc-luong-vu-trang.doc",
            "Thong-tu-cong-an-2020.doc",
            "THONG_TU_CONG_AN_2020.DOC",
            "Thong.tu.cong.an.2020.doc",
            "Quân-đội.docx",
            "QUÂN-ĐỘI.docx",
            "Quan-doi.docx",
            unicodedata.normalize("NFD", "Quân-đội.docx"),
        ):
            with self.subTest(source_file=source_file):
                self.assertEqual(post._chunk_special_scopes(make_chunk(source_file=source_file)),
                                 ["armed_forces"])

    def test_article_and_chapter_keep_accents_to_avoid_cong_an_false_positive(self):
        for field in ("dieu", "chuong"):
            with self.subTest(field=field):
                chunk = make_chunk(**{field: "Điều 2. Công ăn việc làm"})

                self.assertEqual(post._chunk_special_scopes(chunk), [])

    def test_special_scope_in_chapter_is_recognized(self):
        chunk = make_chunk(chuong="Chương II. Chế độ đối với quân nhân")

        self.assertEqual(post._chunk_special_scopes(chunk), ["armed_forces"])

    def test_unasked_scopes_reports_only_scopes_absent_from_query(self):
        chunk = military_table()
        chunk.dieu = "Điều 5. Nghỉ hưu trước tuổi"

        self.assertEqual(post._unasked_scopes(RETIREMENT_QUERY, chunk),
                         ["armed_forces", "early_retirement"])
        self.assertEqual(post._unasked_scopes(MILITARY_QUERY, chunk), ["early_retirement"])
        self.assertEqual(post._unasked_scopes("Quân nhân nghỉ hưu trước tuổi?", chunk), [])


class CoverageScopeTests(unittest.TestCase):
    def test_fallback_military_table_remains_for_mmr_but_is_not_pinned(self):
        special = military_table()
        general = make_chunk("general", dieu="Điều 4. Mức lương hưu")
        other = make_chunk("other")
        kept = post.scope_consistency_check(RETIREMENT_QUERY, [special, general, other])
        self.assertIn(special, kept)
        self.assertAlmostEqual(special.rerank_score, post.penalize_score(0.99, post.SCOPE_PENALTY))

        pinned, remaining = post.select_query_critical_chunks(RETIREMENT_QUERY, kept)

        self.assertEqual(pinned, [general])
        self.assertIn(special, remaining)
        self.assertEqual(len(pinned) + len(remaining), len(kept))

    def test_unasked_military_table_alone_is_not_pinned(self):
        special = military_table()

        pinned, remaining = post.select_query_critical_chunks(RETIREMENT_QUERY, [special])

        self.assertEqual(pinned, [])
        self.assertEqual(remaining, [special])

    def test_military_question_can_pin_military_table(self):
        special = military_table()

        pinned, remaining = post.select_query_critical_chunks(MILITARY_QUERY, [special])

        self.assertEqual(pinned, [special])
        self.assertEqual(remaining, [])

    def test_asked_scope_does_not_override_another_unasked_scope_for_pinning(self):
        special = military_table()
        special.dieu = "Điều 5. Nghỉ hưu trước tuổi"

        pinned, remaining = post.select_query_critical_chunks(MILITARY_QUERY, [special])

        self.assertEqual(pinned, [])
        self.assertEqual(remaining, [special])


class FinalTopKTests(unittest.TestCase):
    def test_default_is_five_without_environment_override(self):
        with patch.dict(os.environ, {"GEMINI_API_KEY": "test-only"}), \
                patch("dotenv.load_dotenv", return_value=False):
            os.environ.pop("FINAL_TOP_K", None)
            config = runpy.run_path(str(RAG_SYSTEM / "config.py"))

        self.assertEqual(config["FINAL_TOP_K"], 5)

    def test_environment_override_is_respected(self):
        with patch.dict(os.environ, {"GEMINI_API_KEY": "test-only", "FINAL_TOP_K": "7"}), \
                patch("dotenv.load_dotenv", return_value=False):
            config = runpy.run_path(str(RAG_SYSTEM / "config.py"))

        self.assertEqual(config["FINAL_TOP_K"], 7)


class MmrRelevanceTests(unittest.TestCase):
    def test_probability_kept_and_vector_fallback(self):
        for score, expected in (
            (0.98, 0.98),
            (0.21, 0.21),
            (1.0, 1.0),
            (0.0, 0.4),
        ):
            with self.subTest(score=score):
                chunk = make_chunk(rerank_score=score)
                chunk.vector_score = 0.4

                self.assertAlmostEqual(post._mmr_relevance(chunk), expected)
                self.assertEqual(chunk.rerank_score, score)
                self.assertEqual(chunk.vector_score, 0.4)


class MmrRedundancyTextTests(unittest.TestCase):
    def test_article_and_introductory_clause_are_removed(self):
        article = "Điều 2. Đối tượng tham gia bảo hiểm xã hội bắt buộc"
        body = "i) Người quản lý doanh nghiệp có hưởng tiền lương;"
        raw_text = (f"{article}\n1. Người lao động là công dân Việt Nam thuộc đối tượng "
                    f"tham gia bảo hiểm xã hội bắt buộc bao gồm:\n{body}")
        chunk = make_chunk(dieu=article, raw_text=raw_text)

        self.assertEqual(post._redundancy_text(chunk), body)
        self.assertEqual(chunk.raw_text, raw_text)

    def test_table_markers_are_removed_without_losing_rows(self):
        for marker in ("[BẢNG]", "[BẢNG] 1"):
            with self.subTest(marker=marker):
                chunk = make_chunk(raw_text=f"{marker}\nLao động nam: 2026 | 61 tuổi 6 tháng")

                self.assertEqual(post._redundancy_text(chunk),
                                 "Lao động nam: 2026 | 61 tuổi 6 tháng")

    def test_article_prefix_is_removed_without_matching_metadata(self):
        chunk = make_chunk(dieu="", raw_text="Điều 2. Đối tượng tham gia\ni) Có hưởng lương;")

        self.assertEqual(post._redundancy_text(chunk), "i) Có hưởng lương;")

    def test_stripped_metadata_heading_and_blank_lines_are_removed(self):
        chunk = make_chunk(dieu="  Đối tượng tham gia  ",
                           raw_text="\n  Đối tượng tham gia \n\ni) Có hưởng lương;")

        self.assertEqual(post._redundancy_text(chunk), "i) Có hưởng lương;")

    def test_heading_only_or_empty_text_falls_back_to_raw_text(self):
        for raw_text in ("Điều 2. Đối tượng tham gia", "[BẢNG]\n", "", "\n \n",
                         "Điều 2. Đối tượng tham gia\n1. Người lao động bao gồm:"):
            with self.subTest(raw_text=raw_text):
                self.assertEqual(post._redundancy_text(make_chunk(raw_text=raw_text)), raw_text)

    def test_removal_stops_at_first_content_line(self):
        body = "i) Có hưởng lương;\nĐiều 3. Giải thích\n1. Bao gồm:\n[BẢNG]\n2026 | 61 tuổi"
        chunk = make_chunk(raw_text=f"Điều 2. Đối tượng tham gia\n{body}")

        self.assertEqual(post._redundancy_text(chunk), body)

    def test_introductory_clause_requires_a_preceding_article(self):
        body = "1. Người lao động bao gồm:\ni) Có hưởng lương;"
        for prefix in ("", "[BẢNG]\n"):
            with self.subTest(prefix=prefix):
                self.assertEqual(post._redundancy_text(make_chunk(raw_text=prefix + body)), body)

    def test_substantive_clause_and_non_clause_colon_line_are_kept(self):
        for body in ("1. Người quản lý doanh nghiệp phải tham gia bảo hiểm xã hội.",
                     "i) Người quản lý doanh nghiệp:",
                     "Lao động nam: 2026 | 61 tuổi 6 tháng"):
            with self.subTest(body=body):
                chunk = make_chunk(raw_text=f"Điều 2. Đối tượng tham gia\n{body}")

                self.assertEqual(post._redundancy_text(chunk), body)


class MmrSelectionTests(unittest.TestCase):
    def test_q17_keeps_salaried_and_unsalaried_managers(self):
        article = "Điều 2. Đối tượng tham gia bảo hiểm xã hội bắt buộc và bảo hiểm xã hội tự nguyện"
        intro = ("1. Người lao động là công dân Việt Nam thuộc đối tượng tham gia bảo hiểm "
                 "xã hội bắt buộc bao gồm:")
        # Excerpts from 01_VBHN-19-2026_Luat-BHXH-hop-nhat.docx, Article 2.
        managers = (
            "Người quản lý doanh nghiệp, kiểm soát viên, người đại diện phần vốn nhà nước, "
            "người đại diện phần vốn của doanh nghiệp theo quy định của pháp luật; thành viên "
            "Hội đồng quản trị, Tổng giám đốc, Giám đốc, thành viên Ban kiểm soát hoặc kiểm soát "
            "viên và các chức danh quản lý khác được bầu của hợp tác xã, liên hiệp hợp tác xã "
            "theo quy định của Luật Hợp tác xã"
        )
        salaried = make_chunk(
            "point-i", dieu=article, khoan=intro, rerank_score=0.986,
            source_file="01_VBHN-19-2026_Luat-BHXH-hop-nhat.docx",
            raw_text=f"{article}\n{intro}\ni) {managers} có hưởng tiền lương;",
        )
        unsalaried = make_chunk(
            "points-l-m-n", dieu=article, khoan=intro, rerank_score=0.95,
            source_file=salaried.source_file,
            raw_text=(
                f"{article}\n{intro}\n"
                "l) Đối tượng quy định tại điểm a khoản này làm việc không trọn thời gian, có "
                "tiền lương trong tháng bằng hoặc cao hơn tiền lương làm căn cứ đóng bảo hiểm "
                "xã hội bắt buộc thấp nhất;\n"
                "m) Chủ hộ kinh doanh của hộ kinh doanh có đăng ký kinh doanh tham gia theo "
                "quy định của Chính phủ;\n"
                f"n) {managers} không hưởng tiền lương."
            ),
        )
        exceptions = make_chunk(
            "clause-7", dieu=article, rerank_score=0.90, source_file=salaried.source_file,
            raw_text=(
                f"{article}\n7. Trường hợp không thuộc đối tượng tham gia bảo hiểm xã hội "
                "bắt buộc bao gồm:\n"
                "a) Người đang hưởng lương hưu, trợ cấp bảo hiểm xã hội, trợ cấp hằng tháng.\n"
                "Chính phủ quy định đối tượng hưởng trợ cấp bảo hiểm xã hội, trợ cấp hằng tháng "
                "không thuộc đối tượng tham gia bảo hiểm xã hội bắt buộc;\n"
                "b) Lao động là người giúp việc gia đình;\n"
                "c) Đối tượng quy định tại điểm m và điểm n khoản 1 Điều này đã đủ tuổi nghỉ hưu "
                "theo quy định tại khoản 2 Điều 169 của Bộ luật Lao động, trừ trường hợp thời gian "
                "đóng bảo hiểm xã hội còn thiếu tối đa 06 tháng quy định tại khoản 7 Điều 33 của "
                "Luật này."
            ),
        )
        late_payment = make_chunk(
            "nd274", source_file="06_ND-274-2025_cham-dong-tron-dong.doc",
            dieu="Điều 3. Đôn đốc thực hiện trách nhiệm đóng bảo hiểm xã hội bắt buộc, bảo hiểm thất nghiệp",
            raw_text=(
                "Điều 3. Đôn đốc thực hiện trách nhiệm đóng bảo hiểm xã hội bắt buộc, bảo hiểm thất nghiệp\n"
                "Việc đôn đốc thực hiện trách nhiệm đóng bảo hiểm xã hội bắt buộc, bảo hiểm thất nghiệp "
                "theo quy định tại khoản 4 Điều 35 của Luật Bảo hiểm xã hội được quy định như sau:\n"
                "1. Chậm đóng theo khoản 1 Điều 38 Luật Bảo hiểm xã hội: Hằng tháng, Giám đốc cơ quan "
                "bảo hiểm xã hội quản lý trực tiếp đối tượng tham gia bảo hiểm xã hội bắt buộc, bảo hiểm "
                "thất nghiệp có trách nhiệm rà soát, xác định người sử dụng lao động chậm đóng theo "
                "khoản 1 Điều 38 Luật Bảo hiểm xã hội; trong thời hạn 10 ngày đầu tháng gửi văn bản yêu "
                "cầu người sử dụng lao động thực hiện trách nhiệm đóng bảo hiểm xã hội bắt buộc, bảo "
                "hiểm thất nghiệp theo hướng dẫn tại Phụ lục I ban hành kèm theo Nghị định này, trong "
                "đó có những nội dung chủ yếu:\n"
                "a) Căn cứ Điều 35, 38, 39, 40, 41 Luật Bảo hiểm xã hội và quy định của Nghị định quy "
                "định một số điều của Luật Bảo hiểm xã hội về chậm đóng, trốn đóng bảo hiểm xã hội "
                "bắt buộc, bảo hiểm thất nghiệp; khiếu nại, tố cáo về bảo hiểm xã hội."
            ),
            rerank_score=0.55,
        )
        unemployment = make_chunk(
            "employment-31", source_file="09_Luat-74-2025-QH15_Viec-lam-BHTN.doc",
            dieu="Điều 31. Đối tượng tham gia bảo hiểm thất nghiệp",
            raw_text=(
                "Điều 31. Đối tượng tham gia bảo hiểm thất nghiệp\n"
                "1. Người lao động thuộc đối tượng tham gia bảo hiểm thất nghiệp bao gồm:\n"
                "a) Người làm việc theo hợp đồng lao động không xác định thời hạn, hợp đồng lao động "
                "xác định thời hạn từ đủ 01 tháng trở lên, kể cả trường hợp người lao động và người "
                "sử dụng lao động thỏa thuận bằng tên gọi khác nhưng có nội dung thể hiện về việc làm "
                "có trả công, tiền lương và sự quản lý, điều hành, giám sát của một bên;\n"
                "b) Người lao động quy định tại điểm a khoản này làm việc không trọn thời gian, có "
                "tiền lương trong tháng bằng hoặc cao hơn tiền lương làm căn cứ đóng bảo hiểm xã hội "
                "bắt buộc thấp nhất theo quy định của Luật Bảo hiểm xã hội;\n"
                "c) Người làm việc theo hợp đồng làm việc;"
            ), rerank_score=0.50,
        )
        employers = make_chunk(
            "clause-3", dieu=article, rerank_score=0.60, source_file=salaried.source_file,
            raw_text=(
                f"{article}\n3. Người sử dụng lao động thuộc đối tượng tham gia bảo hiểm xã hội "
                "bắt buộc bao gồm cơ quan nhà nước, đơn vị sự nghiệp công lập; cơ quan, đơn vị, "
                "doanh nghiệp thuộc Quân đội nhân dân, Công an nhân dân và tổ chức cơ yếu; tổ chức "
                "chính trị, tổ chức chính trị - xã hội, tổ chức chính trị xã hội - nghề nghiệp, "
                "tổ chức xã hội - nghề nghiệp, tổ chức xã hội khác; cơ quan, tổ chức nước ngoài, "
                "tổ chức quốc tế hoạt động trên lãnh thổ Việt Nam; doanh nghiệp, tổ hợp tác, hợp tác "
                "xã, liên hiệp hợp tác xã, hộ kinh doanh, tổ chức khác và cá nhân có thuê mướn, "
                "sử dụng lao động theo hợp đồng lao động."
            ),
        )
        chunks = [salaried, unsalaried, exceptions, late_payment, unemployment, employers]

        selected = post.mmr_select(chunks, top_k=3, mmr_lambda=0.65)

        selected_ids = [item.original.chunk_id for item in selected]
        self.assertEqual(len(selected), 3)
        self.assertIn("point-i", selected_ids)
        self.assertIn("points-l-m-n", selected_ids)
        self.assertNotIn("nd274", selected_ids)
        for item in selected:
            self.assertIsInstance(item, post.ProcessedChunk)
            self.assertEqual(item.final_text, item.original.raw_text)
        self.assertEqual(chunks, [salaried, unsalaried, exceptions, late_payment, unemployment, employers])

    def test_penalized_chunk_does_not_displace_positive_candidate(self):
        penalized = make_chunk("penalized", raw_text="chậm đóng trốn đóng", rerank_score=-2.52)
        positive = make_chunk("positive", raw_text="lương hưu", rerank_score=0.98)
        related = make_chunk("related", raw_text="lương hưu", rerank_score=0.90)

        for top_k in (1, 2):
            with self.subTest(top_k=top_k):
                selected = post.mmr_select([penalized, positive, related], top_k=top_k, mmr_lambda=0.65)

                self.assertEqual([item.original.chunk_id for item in selected],
                                 ["positive", "related"][:top_k])

    def test_identical_bodies_remain_redundant_after_headings_are_removed(self):
        chunks = [
            make_chunk("first", raw_text="Điều 2. Đối tượng tham gia\nlương hưu", rerank_score=0.90),
            make_chunk("duplicate", raw_text="Điều 2. Đối tượng tham gia\nlương hưu", rerank_score=0.90),
            make_chunk("different", raw_text="Điều 3. Trách nhiệm\nchậm đóng", rerank_score=0.80),
        ]

        selected = post.mmr_select(chunks, top_k=2, mmr_lambda=0.65)

        self.assertEqual([item.original.chunk_id for item in selected], ["first", "different"])
        self.assertAlmostEqual(selected[0].mmr_score, 0.90)
        self.assertAlmostEqual(selected[1].mmr_score, 0.52)

    def test_no_truncation_preserves_input_order_and_zero_mmr_scores(self):
        chunks = [make_chunk("low", rerank_score=0.1), make_chunk("high", rerank_score=0.9)]
        for top_k in (2, 3):
            with self.subTest(top_k=top_k):
                selected = post.mmr_select(chunks, top_k=top_k, mmr_lambda=0.65)

                self.assertEqual([item.original for item in selected], chunks)
                self.assertEqual([item.final_text for item in selected], [chunk.raw_text for chunk in chunks])
                self.assertEqual([item.mmr_score for item in selected], [0.0, 0.0])

    def test_empty_candidates_return_empty_selection(self):
        self.assertEqual(post.mmr_select([], top_k=3, mmr_lambda=0.65), [])


class ScoreScaleTests(unittest.TestCase):
    """bge-reranker-v2-m3 qua CrossEncoder trả xác suất (0, 1); ngưỡng và mức trừ điểm tính trên logit."""

    def test_penalty_is_applied_on_logit_and_stays_a_probability(self):
        import math
        value = post.penalize_score(0.9, 3.5)
        self.assertGreater(value, 0.0)
        self.assertLess(value, 0.9)
        self.assertAlmostEqual(math.log(value / (1 - value)), math.log(0.9 / 0.1) - 3.5, places=6)

    def test_relevance_filter_drops_probability_below_threshold(self):
        good = make_chunk("good", rerank_score=0.8)
        weak = make_chunk("weak", rerank_score=0.01)
        kept, rejected = post.relevance_filter([good, weak])
        self.assertEqual([c.chunk_id for c in kept], ["good"])
        self.assertEqual([c.chunk_id for c in rejected], ["weak"])

    def test_rrf_results_keep_order_before_reranking(self):
        from types import SimpleNamespace
        import retrieval
        points = [SimpleNamespace(id=str(i), score=s, payload={'text': str(i)})
                  for i, s in enumerate([0.10, 0.09, 0.08])]
        client = SimpleNamespace(query_points=lambda **kwargs: SimpleNamespace(points=points))
        with patch.object(retrieval, '_encode_sparse', return_value=None):
            chunks = retrieval._hybrid_search_single(client, [0.1], 'bảo hiểm', 3)
        kept, dropped = post.relevance_filter(chunks)
        self.assertEqual([c.chunk_id for c in kept], ['0', '1', '2'])
        self.assertEqual(dropped, [])

    def test_relative_gate_drops_chunk_far_below_top_after_penalty(self):
        top = make_chunk("top", rerank_score=0.99)
        hit = make_chunk("hit", rerank_score=post.penalize_score(0.9, post.SCOPE_PENALTY))
        near = make_chunk("near", rerank_score=0.8)
        kept = post.relative_relevance_filter([top, hit, near], max_score_gap=4.0)
        self.assertEqual([c.chunk_id for c in kept], ["top", "near"])

    def test_scope_penalty_keeps_score_positive(self):
        special = military_table()
        post.scope_consistency_check(RETIREMENT_QUERY, [special, *generic_chunks()])
        self.assertGreater(special.rerank_score, 0.0)
        self.assertLess(special.rerank_score, 0.99)


if __name__ == "__main__":
    unittest.main()


class SparseQueryTests(unittest.TestCase):
    """Câu hỏi mã hóa bằng query_embed (trọng số 1 mỗi từ, IDF do Qdrant tính) và chuẩn NFC."""

    def test_query_uses_query_embed_on_nfc_text(self):
        import unicodedata
        import retrieval
        from types import SimpleNamespace
        calls = []

        class Model:
            def query_embed(self, text):
                calls.append(('query', text))
                yield SimpleNamespace(indices=SimpleNamespace(tolist=lambda: [1]),
                                      values=SimpleNamespace(tolist=lambda: [1.0]))

            def embed(self, texts):
                calls.append(('embed', texts))
                yield SimpleNamespace(indices=SimpleNamespace(tolist=lambda: [1]),
                                      values=SimpleNamespace(tolist=lambda: [2.0]))

        with patch.object(retrieval, '_sparse_model', Model(), create=True), \
                patch.object(retrieval, 'SPARSE_AVAILABLE', True):
            vector = retrieval._encode_sparse(unicodedata.normalize('NFD', 'tuổi nghỉ hưu'))
        self.assertEqual(calls, [('query', 'tuổi nghỉ hưu')])
        self.assertEqual(vector.values, [1.0])


class RerankScoreTests(unittest.TestCase):
    def test_zero_probability_is_kept_distinct_from_not_reranked(self):
        # rerank_score == 0.0 nghĩa là "chưa rerank"; xác suất tràn về 0 (fp16) phải còn dương.
        import retrieval
        reranker = object.__new__(retrieval.Reranker)
        reranker.model = type('M', (), {'predict': lambda self, pairs, **kw: [0.0, 0.7]})()
        chunks = [make_chunk('a', rerank_score=0.0), make_chunk('b', rerank_score=0.0)]
        ranked = reranker.rerank('câu hỏi', chunks)
        self.assertEqual([c.chunk_id for c in ranked], ['b', 'a'])
        self.assertGreater(ranked[1].rerank_score, 0.0)


class ArticleExpansionFilterTests(unittest.TestCase):
    def test_siblings_keep_the_caller_filter(self):
        import retrieval
        from qdrant_client.models import FieldCondition, Filter, MatchValue
        seen = []

        class Client:
            def scroll(self, **kwargs):
                seen.append(kwargs['scroll_filter'])
                return [], None

        base = Filter(must=[FieldCondition(key='loai_tl', match=MatchValue(value='van_ban'))],
                      must_not=[FieldCondition(key='loai_tl', match=MatchValue(value='du_thao'))])
        retrieval.expand_same_article(Client(), [make_chunk('a', dieu='Điều 64. Lương hưu')], base_filter=base)
        keys = [c.key for c in seen[0].must]
        self.assertIn('loai_tl', keys)
        self.assertIn('source_file', keys)
        self.assertIn('dieu', keys)
        self.assertEqual([c.key for c in seen[0].must_not], ['loai_tl'])
