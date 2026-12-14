import json
import unittest
from pathlib import Path

from app.chunking import chunk_regulation
from app.retrieve import has_query_terms, retrieve
from app.samples import SAMPLES
from app.store import prepare_index

ROOT = Path(__file__).resolve().parents[1]
INDEX = ROOT / "data" / "index.json"


class ChunkTests(unittest.TestCase):
    def test_splits_drug_clauses_not_inner_lists(self):
        text = """9.54. Enzalutamide（如 Xtandi）：
1.治療高風險非轉移性去勢抗性前列腺癌。
(1)須經事前審查核准後使用。
9.55.Ruxolitinib(如 Jakavi)：
1.用於骨髓纖維化。
"""
        chunks = chunk_regulation(text, section="9")
        self.assertEqual([clause_id for clause_id, _ in chunks], ["9.54", "9.55"])
        self.assertIn("事前審查", chunks[0][1])

    def test_tongze_chinese_numbering(self):
        text = "一、本保險醫事服務機構申報之藥品，以收載於本標準者為限。\n二、本保險醫療用藥由保險人審查之。\n"
        chunks = chunk_regulation(text, section="通則")
        self.assertEqual([clause_id for clause_id, _ in chunks], ["通則一", "通則二"])

    def test_dose_line_is_not_a_clause(self):
        text = "2.8.2.9.Tadalafil（如 Adcirca）：\n1.限用於肺動脈高血壓。\n2.5 mg 不是新條文。\n"
        chunks = chunk_regulation(text, section="2")
        self.assertEqual([clause_id for clause_id, _ in chunks], ["2.8.2.9"])


@unittest.skipUnless(INDEX.exists(), "index not built")
class IndexTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.index = prepare_index(json.loads(INDEX.read_text(encoding="utf-8")))

    def test_index_covers_every_chapter(self):
        sections = {chapter["section"] for chapter in self.index["chapters"]}
        self.assertIn("通則", sections)
        for number in range(1, 16):
            self.assertIn(str(number), sections)
        self.assertGreater(self.index["clause_count"], 400)
        self.assertEqual(self.index["site_updated_roc"], "115-12-01")

    def test_urology_and_prior_review_retrieval(self):
        by_id = {}
        ok = next(sample["note"] for sample in SAMPLES if sample["id"] == "enzalutamide-ok")
        bph = next(sample["note"] for sample in SAMPLES if sample["id"] == "tadalafil-bph")
        thin = next(sample["note"] for sample in SAMPLES if sample["id"] == "enzalutamide-thin")
        for note in (ok, thin):
            hits = retrieve(self.index, note)
            by_id = {clause["id"] for clause in hits}
            self.assertIn("9.54", by_id)
            self.assertIn("事前審查", self._text(hits, "9.54"))
        tadalafil_hits = retrieve(self.index, bph)
        tadalafil_ids = {clause["id"] for clause in tadalafil_hits}
        self.assertIn("2.8.2.9", tadalafil_ids)
        self.assertIn("肺動脈高血壓", self._text(tadalafil_hits, "2.8.2.9"))

    def test_unknown_drug_is_not_guessed(self):
        note = "擬處方 notarealdrugium 10 mg 每日一次，治療良性攝護腺肥大。"
        hits = retrieve(self.index, note)
        self.assertEqual(hits, [])
        self.assertTrue(has_query_terms(self.index, note))

    def test_tamsulosin_finds_combination_clause_not_a_lab_decimal(self):
        note = "擬處方 tamsulosin（哈樂）0.4 mg 每日一次，治療良性攝護腺肥大。PSA 2.1 ng/mL。"
        hits = retrieve(self.index, note)
        ids = {clause["id"] for clause in hits}
        self.assertIn("5.2.2.2", ids)
        self.assertNotIn("2.1", ids)

    def _text(self, hits, clause_id):
        return next(clause["text"] for clause in hits if clause["id"] == clause_id)


if __name__ == "__main__":
    unittest.main()
