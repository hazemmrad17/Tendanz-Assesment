import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.extractor import _deoverlap_ocr_lines
from src.geometry import clamp_box, iou, px_to_points, union
from src.models import (
    Clause,
    DocumentMetadata,
    Element,
    ExtractedDocument,
    Section,
    TextBlock,
)
from src.parser import _fill_page_boxes, _merge_with_rects


class GeometryTests(unittest.TestCase):
    def test_union_ignores_missing_boxes(self):
        self.assertEqual(union([[0, 0, 2, 2], None, [1, 1, 5, 3]]), [0, 0, 5, 3])
        self.assertIsNone(union([None, None]))

    def test_iou(self):
        self.assertAlmostEqual(iou([0, 0, 2, 2], [0, 0, 2, 2]), 1.0)
        self.assertEqual(iou([0, 0, 1, 1], [5, 5, 6, 6]), 0.0)

    def test_pixels_to_points(self):
        self.assertEqual(px_to_points([220, 220, 440, 440], 220 / 72), [72.0, 72.0, 144.0, 144.0])

    def test_clamp_box_limits_and_normalizes(self):
        self.assertEqual(clamp_box([-5, -10, 120, 150], 100, 200), [0.0, 0.0, 100.0, 150.0])
        self.assertEqual(clamp_box([120, 10, -5, 20], 100, 200), [0.0, 10.0, 100.0, 20.0])
        self.assertIsNone(clamp_box([100, 10, 100, 20], 100, 200))
        self.assertIsNone(clamp_box(None, 100, 200))

    def test_deoverlap_ocr_lines_clamps_and_splits_vertical_overlap(self):
        lines = [
            {"x0": -5, "y0": -5, "x1": 110, "y1": 18, "text": "a", "score": 0.9},
            {"x0": 0, "y0": 10, "x1": 100, "y1": 32, "text": "b", "score": 0.9},
        ]
        _deoverlap_ocr_lines(lines, 100, 40)
        self.assertEqual(lines[0]["x0"], 0.0)
        self.assertEqual(lines[0]["x1"], 100.0)
        self.assertEqual(lines[0]["y0"], 0.0)
        self.assertEqual(lines[0]["y1"], 14.0)
        self.assertEqual(lines[1]["y0"], 14.0)
        self.assertGreaterEqual(lines[1]["y0"], lines[0]["y1"])

    def test_deoverlap_keeps_side_by_side_columns_intact(self):
        lines = [
            {"x0": 0, "y0": 0, "x1": 40, "y1": 20, "text": "left", "score": 0.9},
            {"x0": 60, "y0": 5, "x1": 100, "y1": 25, "text": "right", "score": 0.9},
        ]
        _deoverlap_ocr_lines(lines, 100, 40)
        self.assertEqual(lines[0]["y1"], 20.0)
        self.assertEqual(lines[1]["y0"], 5.0)

    def test_merge_keeps_union_of_merged_lines(self):
        lines = ["Titre de l'article", "suite du titre"]
        rects = [[0, 0, 100, 10], [0, 10, 80, 20]]
        merged, merged_rects = _merge_with_rects(lines, rects)
        self.assertEqual(len(merged), len(merged_rects))
        if len(merged) == 1:
            self.assertEqual(merged_rects[0], [0, 0, 100, 20])
        else:
            self.assertEqual(merged_rects, rects)

    def test_node_bbox_stays_own_title_and_page_boxes_never_mix_pages(self):
        child = Clause(titre="1.1 - Sous-partie", num_page=1, bbox=[10, 300, 200, 320])
        child.block = [TextBlock(text="texte", num_page=1, bbox=[10, 320, 220, 400])]
        child.elements = [
            Element(titre="1.1.1 - Détail", num_page=2, bbox=[50, 60, 200, 80])
        ]
        section = Section(titre="1 - PARTIE", num_page=1, bbox=[10, 100, 300, 120])
        section.block = [TextBlock(text="intro", num_page=1, bbox=[10, 120, 250, 140])]
        section.clauses = [child]
        page_boxes = _fill_page_boxes(section)
        self.assertEqual(section.bbox, [10, 100, 300, 120])
        self.assertEqual(
            page_boxes,
            [
                {"num_page": 1, "bbox": [10, 100, 300, 400]},
                {"num_page": 2, "bbox": [50, 60, 200, 80]},
            ],
        )
        self.assertEqual(section.page_boxes, page_boxes)
        self.assertEqual(child.page_boxes[1], {"num_page": 2, "bbox": [50, 60, 200, 80]})

    def test_titleless_node_bbox_is_limited_to_its_own_page(self):
        clause = Clause(
            titre="1.1 - Sans boîte de titre",
            num_page=2,
            bbox=None,
            block=[TextBlock(text="texte", num_page=2, bbox=[5, 6, 20, 30])],
        )
        _fill_page_boxes(clause)
        self.assertEqual(clause.bbox, [5, 6, 20, 30])
        self.assertEqual(clause.page_boxes, [{"num_page": 2, "bbox": [5, 6, 20, 30]}])

    def test_serialization_strips_internal_line_boxes(self):
        block = TextBlock(
            text="Texte",
            num_page=1,
            bbox=[1, 2, 3, 4],
            line_bboxes=[[1, 2, 3, 4]],
            order=2,
            id="s1.b1",
        )
        doc = ExtractedDocument(
            metadata=DocumentMetadata(source_file="sample.pdf", total_pages=1),
            sections=[Section(titre="1 - OBJET", num_page=1, id="s1", block=[block])],
        )
        data = doc.to_dict()
        serialized = json.dumps(data)
        self.assertNotIn("line_bboxes", serialized)
        self.assertEqual(data["sections"][0]["block"][0]["id"], "s1.b1")
        self.assertEqual(data["sections"][0]["block"][0]["order"], 2)
        self.assertEqual(data["metadata"]["schema_version"], "1.2")


if __name__ == "__main__":
    unittest.main()
