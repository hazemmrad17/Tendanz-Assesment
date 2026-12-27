import json
import sys
import unittest
from pathlib import Path

import jsonschema
import pymupdf

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _walk(node, acc):
    for block in node.get("block", []):
        acc["blocks"].append(block)
    for table in node.get("tables", []):
        acc["tables"].append(table)
    acc["nodes"].append(node)
    for child in [*node.get("clauses", []), *node.get("elements", [])]:
        _walk(child, acc)


class BboxOutputTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        out = ROOT / "output" / "CG3auto.json"
        if not out.exists():
            raise unittest.SkipTest("output/CG3auto.json missing")
        cls.doc = json.loads(out.read_text(encoding="utf-8"))
        cls.acc = {"blocks": [], "tables": [], "nodes": []}
        for section in cls.doc["sections"]:
            _walk(section, cls.acc)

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

    def test_mismatched_table_boxes_are_reported(self):
        codes = [w["code"] for w in self.doc["quality_report"]["warnings"] if isinstance(w, dict)]
        self.assertEqual(codes.count("TABLE_BBOX_MISMATCH"), 2)


if __name__ == "__main__":
    unittest.main()
