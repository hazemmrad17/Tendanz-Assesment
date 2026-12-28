import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.extractor import PageContent
from src.models import TableBlock, TextBlock
from src.vlm_apply import apply_vlm_to_page
from src.vlm_policy import VlmBudget, page_has_split_words, page_looks_like_table
from src.vlm_tables import VlmResult


class FakeReader:
    def __init__(self, result):
        self.result = result
        self.calls = 0

    def extract_page(self, png, num_page):
        self.calls += 1
        return self.result


def make_page(texts):
    blocks = [TextBlock(text=t, num_page=1) for t in texts]
    return PageContent(num_page=1, is_scanned=True, blocks=list(blocks), tables=[], flow=list(blocks))


class ApplyTests(unittest.TestCase):
    def test_policy_triggers(self):
        rows = ["Vol 300 € 150 € 80 %", "Bris 120 € 60 € 50 %", "Incendie 500 € 250 € 100 %"]
        self.assertTrue(page_looks_like_table(rows))
        self.assertFalse(page_looks_like_table(["Le contrat est soumis à la loi française."]))
        self.assertTrue(page_has_split_words(["af fér en te Pi ll im ma tri culé rue Pi ll"]))
        self.assertFalse(page_has_split_words(["La convention est soumise à la loi française."]))

    def test_table_duplicates_removed_and_table_added(self):
        page = make_page(["Vol 300 € 150 €", "Le contrat garantit les biens assurés."])
        table = TableBlock(num_page=1, headers=["Garantie", "Montant 1", "Montant 2"], rows=[["Vol", "300 €", "150 €"]], extraction_method="vlm_openrouter")
        reader = FakeReader(VlmResult(tables=[table], paragraphs=[]))
        apply_vlm_to_page(page, b"png1", reader, VlmBudget(), need_tables=True, need_text=False)
        self.assertEqual(len(page.tables), 1)
        self.assertEqual([b.text for b in page.blocks], ["Le contrat garantit les biens assurés."])
        self.assertTrue(any("duplicate" in n for n in page.vlm_notes))

    def test_text_replaced_when_closer_and_cleaner(self):
        page = make_page(["toute action judiciaire y af fér en te sera du ressort"])
        clean = ["toute action judiciaire y afférente sera du ressort"]
        reader = FakeReader(VlmResult(paragraphs=clean))
        apply_vlm_to_page(page, b"png2", reader, VlmBudget(), need_tables=False, need_text=True)
        self.assertEqual(page.blocks[0].text, clean[0])

    def test_hallucinated_text_is_rejected(self):
        original = "La convention est soumise à la loi française."
        page = make_page([original])
        reader = FakeReader(VlmResult(paragraphs=["Totalement autre contenu sans rapport avec le document source du tout."]))
        apply_vlm_to_page(page, b"png3", reader, VlmBudget(), need_tables=False, need_text=True)
        self.assertEqual(page.blocks[0].text, original)
        self.assertTrue(any("rejected" in n for n in page.vlm_notes))

    def test_budget_stops_calls_and_is_reported(self):
        budget = VlmBudget(max_calls=1)
        reader = FakeReader(VlmResult(paragraphs=[]))
        apply_vlm_to_page(make_page(["a b c"]), b"p-a", reader, budget, need_tables=False, need_text=True)
        page2 = make_page(["d e f"])
        apply_vlm_to_page(page2, b"p-b", reader, budget, need_tables=False, need_text=True)
        self.assertEqual(reader.calls, 1)
        self.assertEqual(budget.summary()["skipped_by_budget"], 1)
        self.assertTrue(any("budget" in e for e in page2.extraction_errors))

    def test_identical_page_is_cached_not_resent(self):
        budget = VlmBudget()
        reader = FakeReader(VlmResult(paragraphs=[]))
        apply_vlm_to_page(make_page(["x"]), b"same", reader, budget, need_tables=False, need_text=True)
        apply_vlm_to_page(make_page(["x"]), b"same", reader, budget, need_tables=False, need_text=True)
        self.assertEqual(reader.calls, 1)


if __name__ == "__main__":
    unittest.main()
