import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.split_detect import find_split_pairs


class SplitDetectTests(unittest.TestCase):
    def test_clean_french_text_has_no_pairs(self):
        text = (
            "La convention est soumise à la loi française et toute action judiciaire "
            "y afférente sera du ressort exclusif des tribunaux français."
        )
        self.assertEqual(find_split_pairs(text).pairs, [])

    def test_split_word_fragments_are_reported(self):
        text = "toute action judiciaire y af fér en te sera du ressort"
        pairs = find_split_pairs(text).pairs
        self.assertIn(("af", "fér"), pairs)

    def test_function_words_are_not_flagged(self):
        text = "il ne se pas de la loi"
        self.assertEqual(find_split_pairs(text).pairs, [])


if __name__ == "__main__":
    unittest.main()


from src.ocr_cleanup import fix_ordinals


class OrdinalTests(unittest.TestCase):
    def test_first_ordinal_ocr_variants_fixed(self):
        self.assertEqual(fix_ordinals("au 1ºr jour"), "au 1er jour")
        self.assertEqual(fix_ordinals("le 1º jour"), "le 1º jour")  # règle volontairement étroite

    def test_other_text_untouched(self):
        self.assertEqual(fix_ordinals("12 mois"), "12 mois")
