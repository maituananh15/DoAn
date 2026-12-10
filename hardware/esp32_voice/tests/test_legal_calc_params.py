"""Đối chiếu bản ghi chính sách với chính văn qua bộ đọc của RAG."""
import os
import re
import subprocess
import sys
import unicodedata
import unittest
from dataclasses import replace
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from xml.etree import ElementTree
from zipfile import ZipFile

from tests.rag_env import skip_without_rag_venv

skip_without_rag_venv()

from legal_calc.dates import DateRange, end_month, shift_month
from legal_calc.params import POLICY, NoAuthority, PolicySnapshot
from legal_calc.retirement_age import RetirementInput, calculate

RAG = Path(__file__).resolve().parents[3] / "rag_system"
sys.path.insert(0, str(RAG))
with patch.dict(os.environ, {"GEMINI_API_KEY": "test-only"}):
    from createDB import LIBREOFFICE_BIN, read_file


def normalize(text):
    return " ".join(unicodedata.normalize("NFC", text).split())


@lru_cache(maxsize=None)
def articles(path, footnote=None):
    corpus = (RAG / "db_bhxh").resolve()
    source = (corpus / path).resolve()
    if not source.is_relative_to(corpus):
        raise ValueError(path)
    if footnote is None:
        text = read_file(str(source))
        if source.suffix == ".doc" and not re.search(r"(?m)^Điều\s+\d+\.", text):
            # Bản DOC có thể đánh số Điều bằng danh sách tự động. Xuất TXT để giữ số cùng tiêu đề.
            with TemporaryDirectory() as tmp:
                directory = Path(tmp)
                profile = (directory / "profile").as_uri()
                subprocess.run([LIBREOFFICE_BIN, "-env:UserInstallation=" + profile, "--headless",
                                "--convert-to", "txt:Text (encoded):UTF8", "--outdir", tmp, str(source)],
                               check=True, capture_output=True, timeout=60)
                exported = (directory / source.with_suffix(".txt").name).read_text(encoding="utf-8-sig")
                text = "\n".join(line.strip() for line in exported.splitlines())
    else:
        word = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        with ZipFile(source) as doc:
            notes = ElementTree.fromstring(doc.read("word/footnotes.xml"))
        note = notes.find(f"{word}footnote[@{word}id='{footnote}']")
        text = "\n".join("".join(p.itertext()).strip() for p in note.findall(word + "p"))
    raw = unicodedata.normalize("NFC", text)
    if path.startswith("cong_van/"):
        parts = re.split(r"(?m)^(\d+)\.\s+", raw)
        return tuple(("Mục " + n, section) for n, section in zip(parts[1::2], parts[2::2]))
    parts = re.split(r"(?m)^Điều\s+(\d+)\.", raw)
    return tuple(zip(parts[1::2], parts[2::2]))


def matches(citation):
    for number, section in articles(citation.path, citation.footnote):
        if number != citation.article:
            continue
        quote = normalize(citation.quote)
        if number.startswith("Mục "):
            # Trích nguyên hàng đến hết cột lịch sử. Căn cứ phải có cả loại cơ sở và tiêu đề cột.
            return any(citation.clause + ":" in line and quote in normalize(line)
                       for line in section.splitlines())
        position = normalize(section).find(quote)
        if position < 0:
            continue
        clause = re.match(r"\d+", citation.clause)
        if not clause:
            return True
        # Có đoạn trích kéo dài qua hai khoản. Kiểm khoản mở đầu.
        starts = [(len(normalize(section[:m.start()])), m[1])
                  for m in re.finditer(r"(?m)^(\d+)\.\s", section)]
        if any(n == clause[0] and start <= position < end
               for (start, n), (end, _) in zip(starts, starts[1:] + [(len(section) + 1, "")])):
            return True
    return False


class PolicyTests(unittest.TestCase):
    def test_quotes_in_original_article_and_clause(self):
        for row in POLICY.rows:
            for source in row.sources:
                with self.subTest(key=row.key, article=source.article, clause=source.clause):
                    self.assertTrue(matches(source), source)

    def test_inventory_and_declared_gaps(self):
        self.assertEqual(len(POLICY.rows), 151)
        expected = {"base_before_july", "min_wage_2025", "buyback_interest_2026",
                    "rural_poverty_2026", "local_social_extra", "local_voluntary_extra",
                    "health_special_2026"}
        self.assertEqual({p.key for p in POLICY.rows if not p.sources}, expected)
        for p in POLICY.rows:
            self.assertTrue(p.unit)
            if p.key in expected:
                self.assertIsNone(p.value)
                with self.assertRaises(NoAuthority):
                    POLICY.resolve(p.key, p.start or date(2026, 12, 1))
            else:
                self.assertIsNotNone(p.value)
                self.assertIs(POLICY.resolve(p.key, p.start), p)

    def test_no_overlapping_intervals(self):
        for row in POLICY.rows:
            if row.end and row.start:
                self.assertLessEqual(row.start, row.end)
            for other in POLICY.rows:
                if other is row or (row.family or row.key, row.scope) != (other.family or other.key, other.scope):
                    continue
                self.assertTrue((row.end or date.max) < (other.start or date.min)
                                or (other.end or date.max) < (row.start or date.min))

    def test_new_benefit_rules_start_on_the_documented_effective_date(self):
        # Luật 74 Điều 54.1, Luật 41 Điều 140.1, TT 12 Điều 20.1,
        # NĐ 176 Điều 8.1 và lời dẫn Luật 51/2024 trong VBHN 40.
        starts = {
            date(2016, 7, 1): ("injury_classification",),
            date(2026, 1, 1): ("unemployment_transition",),
            date(2025, 1, 1): ("health_groups_legacy", "health_group_full", "health_group_lower"),
            date(2025, 7, 1): ("pension_start_month", "health_full_percent", "health_card_validity",
                               "sick_eligible", "survivor_lump_gate", "funeral_court_recipient",
                               "social_transition"),
        }
        for day, keys in starts.items():
            before = day - timedelta(days=1)
            for key in keys:
                with self.subTest(key=key):
                    self.assertEqual(POLICY.resolve(key, day).start, day)
                    for period in (before, DateRange(before, day)):
                        with self.assertRaises(NoAuthority):
                            POLICY.resolve(key, period)
        first = date(2025, 7, 1)
        self.assertEqual(POLICY.resolve("health_groups", first - timedelta(days=1)).key, "health_groups_legacy")
        self.assertEqual(POLICY.resolve("health_groups", first).key, "health_groups")

    def test_one_version_must_cover_whole_period(self):
        with self.assertRaises(NoAuthority):
            POLICY.resolve("base_2026", DateRange.year(2026))
        with self.assertRaises(NoAuthority):
            POLICY.resolve("base_2026", date(2026, 6, 30))
        self.assertEqual(POLICY.resolve("base_2026", date(2026, 7, 1)).value, 2530000)
        old = POLICY.resolve("mat_mother_old", date(2026, 6, 30))
        with self.assertRaises(NoAuthority):
            POLICY.resolve(old.key, old.end + timedelta(days=1))

    def test_version_selection_and_scope(self):
        old = POLICY.resolve("base_2026", date(2026, 7, 1))
        future = replace(old, start=date(2030, 1, 1))
        versions = PolicySnapshot((replace(old, end=date(2029, 12, 31)), future))
        self.assertIs(versions.resolve(old.key, date(2030, 1, 1)), future)
        with self.assertRaises(NoAuthority):
            PolicySnapshot((old, future)).resolve(old.key, date(2030, 1, 1))
        with self.assertRaises(NoAuthority):
            PolicySnapshot((replace(old, scope="tỉnh A"),)).resolve(old.key, old.start, "tỉnh B")

    def test_logical_family_resolves_old_new_and_detects_overlap(self):
        day = date(2026, 7, 1)
        old = POLICY.resolve("mat_mother", day - timedelta(days=1))
        new = POLICY.resolve("mat_mother", day)
        self.assertEqual((old.key, new.key), ("mat_mother_old", "mat_mother_new"))
        with self.assertRaises(NoAuthority):
            POLICY.resolve("mat_mother", DateRange.year(2026))
        with self.assertRaises(NoAuthority):
            PolicySnapshot((replace(old, end=day), new)).resolve("mat_mother", day)

    def test_all_dated_birth_rows_of_appendix_i(self):
        on = date(2026, 12, 1)
        source = POLICY.resolve("retirement_birth_table", on).sources[0]
        raw = read_file(str(RAG / "db_bhxh" / source.path))
        appendix = raw.split("\nPhụ lục I\n", 1)[1].split("\nPhụ lục II\n", 1)[0]
        counts = {"male": 0, "female": 0}
        for line in appendix.splitlines():
            cells = dict(cell.split(": ", 1) for cell in line.split(" | ") if ": " in cell)
            for sex, prefix in (("male", "Lao động nam - "), ("female", "Lao động nữ - ")):
                month = cells.get(prefix + "Thời điểm sinh - Tháng", "")
                if not month.isdecimal():  # Hàng cuối là quy tắc mở, đã có ca kiểm trần.
                    continue
                born = date(int(cells[prefix + "Thời điểm sinh - Năm"]), int(month), 1)
                payment = prefix + "Thời điểm hưởng lương hưu - "
                year = cells.get(payment + "Năm") or cells[payment + "Nãm"]
                first_payment = date(int(year), int(cells[payment + "Tháng"]), 1)
                r = calculate(RetirementInput(as_of=on, mode="retirement_month", sex=sex, birth=born))
                with self.subTest(sex=sex, birth=born):
                    self.assertEqual(r.value("retirement_on"), end_month(shift_month(first_payment, -1)))
                counts[sex] += 1
        self.assertGreater(min(counts.values()), 0)
