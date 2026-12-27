import json
import sys
import unittest
from collections import defaultdict
from pathlib import Path

import jsonschema
import pymupdf

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.geometry import iou


def _walk(node, acc):
    for block in node.get("block", []):
        acc["blocks"].append(block)
    for table in node.get("tables", []):
        acc["tables"].append(table)
    acc["nodes"].append(node)
    for child in [*node.get("clauses", []), *node.get("elements", [])]:
        _walk(child, acc)


def _load(name):
    out = ROOT / "output" / f"{name}.json"
    if not out.exists():
        raise unittest.SkipTest(f"output/{name}.json missing")
    raw = out.read_text(encoding="utf-8")
    doc = json.loads(raw)
    acc = {"blocks": [], "tables": [], "nodes": []}
    for section in doc["sections"]:
        _walk(section, acc)
    return doc, acc, raw


class OutputGeometryAssertions:
    def assert_common_invariants(self, doc, acc, raw):
        self.assertNotIn("line_bboxes", raw)
        page_sizes = {
            int(size["num_page"]): (float(size["width"]), float(size["height"]))
            for size in doc["metadata"]["page_sizes"]
        }
        total_pages = doc["metadata"]["total_pages"]
        self.assertEqual(sorted(page_sizes), list(range(1, total_pages + 1)))

        self.assertTrue(all(node.get("page_boxes") for node in acc["nodes"]))
        for node in acc["nodes"]:
            for page_box in node["page_boxes"]:
                width, height = page_sizes[page_box["num_page"]]
                x0, y0, x1, y1 = page_box["bbox"]
                self.assertGreaterEqual(x0, 0)
                self.assertGreaterEqual(y0, 0)
                self.assertLessEqual(x1, width + 0.2)
                self.assertLessEqual(y1, height + 0.2)

            content = [*node.get("block", []), *node.get("tables", [])]
            orders = [item["order"] for item in content]
            self.assertEqual(len(orders), len(set(orders)))
            self.assertEqual(sorted(orders), list(range(len(orders))))

        ids = [node["id"] for node in acc["nodes"]]
        ids += [block["id"] for block in acc["blocks"]]
        ids += [table["id"] for table in acc["tables"]]
        self.assertTrue(all(ids))
        self.assertEqual(len(ids), len(set(ids)))

        for item in [*acc["blocks"], *acc["tables"]]:
            bbox = item.get("bbox")
            if not bbox:
                continue
            width, height = page_sizes[item["num_page"]]
            x0, y0, x1, y1 = bbox
            self.assertGreaterEqual(x0, 0)
            self.assertGreaterEqual(y0, 0)
            self.assertLessEqual(x1, width + 0.2)
            self.assertLessEqual(y1, height + 0.2)
            self.assertLessEqual(x0, x1)
            self.assertLessEqual(y0, y1)

        for node in acc["nodes"]:
            bbox = node.get("bbox")
            if not bbox:
                continue
            width, height = page_sizes[node["num_page"]]
            x0, y0, x1, y1 = bbox
            self.assertGreaterEqual(x0, 0)
            self.assertGreaterEqual(y0, 0)
            self.assertLessEqual(x1, width + 0.2)
            self.assertLessEqual(y1, height + 0.2)

        for furniture in doc.get("page_furniture", []):
            bbox = furniture.get("bbox")
            if not bbox:
                continue
            width, height = page_sizes[furniture["num_page"]]
            x0, y0, x1, y1 = bbox
            self.assertGreaterEqual(x0, 0)
            self.assertGreaterEqual(y0, 0)
            self.assertLessEqual(x1, width + 0.2)
            self.assertLessEqual(y1, height + 0.2)


class BboxOutputTests(OutputGeometryAssertions, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc, cls.acc, cls.raw = _load("CG3auto")

    def test_output_validates_against_schema(self):
        schema = json.loads((ROOT / "schema" / "document.schema.json").read_text(encoding="utf-8"))
        errors = list(jsonschema.Draft202012Validator(schema).iter_errors(self.doc))
        self.assertEqual(errors, [])

    def test_every_table_has_a_box(self):
        self.assertTrue(self.acc["tables"])
        self.assertTrue(all(t.get("bbox") for t in self.acc["tables"]))

    def test_almost_every_block_has_a_box(self):
        blocks = self.acc["blocks"]
        with_box = sum(1 for b in blocks if b.get("bbox"))
        self.assertGreaterEqual(with_box / len(blocks), 0.99)

    def test_block_text_sits_inside_its_box(self):
        doc = pymupdf.open(ROOT / "CG3auto.pdf")
        checked = inside = 0
        for block in self.acc["blocks"][:60]:
            if not block.get("bbox"):
                continue
            words = block["text"].split()[:3]
            hits = doc[block["num_page"] - 1].search_for(" ".join(words)) if words else []
            if not hits:
                continue
            checked += 1
            box = pymupdf.Rect(block["bbox"])
            inside += any(box.intersects(h) for h in hits)
        self.assertGreater(checked, 20)
        self.assertGreaterEqual(inside / checked, 0.95)

    def test_borderless_tables_do_not_trigger_false_mismatch(self):
        codes = [w["code"] for w in self.doc["quality_report"]["warnings"] if isinstance(w, dict)]
        self.assertEqual(codes.count("TABLE_BBOX_MISMATCH"), 0)
        borderless = [
            t for t in self.acc["tables"]
            if t["extraction_method"] == "borderless_alignment"
        ]
        self.assertEqual(len(borderless), 2)
        self.assertTrue(all(t["header_match"] is None for t in borderless))

    def test_common_geometry_and_serialization_invariants(self):
        self.assert_common_invariants(self.doc, self.acc, self.raw)

    def test_repeated_text_blocks_have_distinct_boxes(self):
        by_text = defaultdict(list)
        for block in self.acc["blocks"]:
            if block.get("bbox"):
                by_text[(block["num_page"], block["text"])].append(block)
        repeated = [items for items in by_text.values() if len(items) > 1]
        self.assertTrue(repeated)
        for items in repeated:
            boxes = [tuple(item["bbox"]) for item in items]
            self.assertEqual(len(boxes), len(set(boxes)))

    def test_native_overlaps_are_limited_to_source_overlaps(self):
        pairs = []
        by_page = defaultdict(list)
        for block in self.acc["blocks"]:
            if block.get("bbox"):
                by_page[block["num_page"]].append(block)
        for page, blocks in by_page.items():
            for i, first in enumerate(blocks):
                for second in blocks[i + 1:]:
                    if iou(first["bbox"], second["bbox"]) > 0.1:
                        pairs.append((page, first["id"], second["id"]))
        self.assertLessEqual(len(pairs), 5)
        self.assertTrue(all(iou(a["bbox"], b["bbox"]) <= 0.3 for a in self.acc["blocks"]
                            for b in self.acc["blocks"]
                            if a["num_page"] == b["num_page"] and a["id"] < b["id"]
                            and a.get("bbox") and b.get("bbox")))


class ScannedOutputTests(OutputGeometryAssertions, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc, cls.acc, cls.raw = _load("CG2SR")

    def test_output_validates_against_schema(self):
        schema = json.loads((ROOT / "schema" / "document.schema.json").read_text(encoding="utf-8"))
        errors = list(jsonschema.Draft202012Validator(schema).iter_errors(self.doc))
        self.assertEqual(errors, [])

    def test_method_preserved_and_common_invariants_hold(self):
        self.assertTrue(self.acc["blocks"])
        self.assertTrue(all(b["method"] == "ocr" for b in self.acc["blocks"]))
        self.assert_common_invariants(self.doc, self.acc, self.raw)

    def test_ocr_blocks_do_not_overlap(self):
        by_page = defaultdict(list)
        for block in self.acc["blocks"]:
            if block.get("bbox"):
                by_page[block["num_page"]].append(block)
        overlaps = []
        for page, blocks in by_page.items():
            for i, first in enumerate(blocks):
                for second in blocks[i + 1:]:
                    value = iou(first["bbox"], second["bbox"])
                    if value > 0.05:
                        overlaps.append((page, round(value, 3), first["id"], second["id"]))
        self.assertEqual(overlaps, [])


if __name__ == "__main__":
    unittest.main()
