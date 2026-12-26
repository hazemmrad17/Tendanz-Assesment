import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.vlm_policy import tabular_row_count


def line(x0, x1, y, h=20):
    return {"x0": x0, "x1": x1, "y0": y, "y1": y + h, "text": "t", "score": 0.99}


class TabularSignalTests(unittest.TestCase):
    def test_aligned_three_column_rows_are_a_table(self):
        lines = []
        for row in range(4):
            y = 100 + row * 40
            lines += [line(80, 250, y), line(400, 520, y), line(700, 820, y)]
        self.assertGreaterEqual(tabular_row_count(lines, 1000), 3)

    def test_two_column_prose_is_not_a_table(self):
        lines = []
        for row in range(12):
            y = 100 + row * 30
            lines += [line(80, 460, y), line(520, 920, y)]
        self.assertEqual(tabular_row_count(lines, 1000), 0)

    def test_two_signature_like_rows_are_not_a_table(self):
        lines = [line(80, 400, 900), line(600, 700, 900), line(760, 800, 900),
                 line(80, 400, 940), line(600, 700, 940), line(760, 800, 940)]
        self.assertEqual(tabular_row_count(lines, 1000), 0)


if __name__ == "__main__":
    unittest.main()
