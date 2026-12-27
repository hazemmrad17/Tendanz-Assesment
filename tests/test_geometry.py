import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.geometry import iou, px_to_points, union
from src.models import Clause, Section, TextBlock
from src.parser import _fill_bbox, _merge_with_rects


class GeometryTests(unittest.TestCase):
    def test_union_ignores_missing_boxes(self):
        self.assertEqual(union([[0, 0, 2, 2], None, [1, 1, 5, 3]]), [0, 0, 5, 3])
        self.assertIsNone(union([None, None]))

    def test_iou(self):
        self.assertAlmostEqual(iou([0, 0, 2, 2], [0, 0, 2, 2]), 1.0)
        self.assertEqual(iou([0, 0, 1, 1], [5, 5, 6, 6]), 0.0)

    def test_pixels_to_points(self):
        self.assertEqual(px_to_points([220, 220, 440, 440], 220 / 72), [72.0, 72.0, 144.0, 144.0])

    def test_merge_keeps_union_of_merged_lines(self):
        lines = ["Titre de l'article", "suite du titre"]
        rects = [[0, 0, 100, 10], [0, 10, 80, 20]]
        merged, merged_rects = _merge_with_rects(lines, rects)
        self.assertEqual(len(merged), len(merged_rects))
        if len(merged) == 1:
            self.assertEqual(merged_rects[0], [0, 0, 100, 20])
        else:
            self.assertEqual(merged_rects, rects)

    def test_node_box_is_union_of_title_blocks_and_children(self):
        child = Clause(titre="1.1 - Sous-partie", num_page=1, bbox=[10, 300, 200, 320])
        child.block = [TextBlock(text="texte", num_page=1, bbox=[10, 320, 220, 400])]
        section = Section(titre="1 - PARTIE", num_page=1, bbox=[10, 100, 300, 120])
        section.block = [TextBlock(text="intro", num_page=1, bbox=[10, 120, 250, 140])]
        section.clauses = [child]
        self.assertEqual(_fill_bbox(section), [10, 100, 300, 400])


if __name__ == "__main__":
    unittest.main()
