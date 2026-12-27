import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.evaluator import evaluate_document
from src.extractor import HybridPDFExtractor
from src.parser import parse_document


@unittest.skipUnless((ROOT / "CG3auto.pdf").exists(), "CG3auto.pdf not present locally (not tracked in git)")
class CG3autoInvariantTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pages, mode = HybridPDFExtractor().extract(str(ROOT / "CG3auto.pdf"))
        cls.doc = parse_document(pages, str(ROOT / "CG3auto.pdf"), mode)
        cls.doc.quality_report = evaluate_document(cls.doc)
        cls.data = cls.doc.to_dict()

    def find_section(self, prefix: str):
        for section in self.data["sections"]:
            if section["titre"].startswith(prefix):
                return section
        self.fail(f"Section not found: {prefix}")

    def test_section_structure(self):
        titles = [s["titre"] for s in self.data["sections"]]
        self.assertEqual(len(titles), 10)
        self.assertEqual(titles[0], "Sommaire")
        self.assertEqual(titles[1], "Glossaire")
        self.assertIn("dans le temps", titles[-1])
        self.assertEqual(self.data["sections"][0]["clauses"], [])

    def test_article_parentage(self):
        expected = {
            "Article 5": "Titre II",
            "Article 12": "Titre IV",
            "Article 13": "Titre V",
            "Article 17": "Titre VI",
        }
        for prefix, section_prefix in expected.items():
            section = self.find_section(section_prefix)
            clauses = [c["titre"] for c in section["clauses"]]
            self.assertTrue(
                any(title.startswith(prefix + " ") or title == prefix for title in clauses),
                f"{prefix} not under {section_prefix}: {clauses}",
            )

    def test_numbered_clauses_and_elements_are_ordered(self):
        for section in self.data["sections"]:
            keys = []
            for clause in section["clauses"]:
                match = re.match(r"^Article\s+(\d+)", clause["titre"])
                if match:
                    keys.append(int(match.group(1)))
            self.assertEqual(keys, sorted(keys), section["titre"])
            for clause in section["clauses"]:
                article = re.match(r"^Article\s+(\d+)", clause["titre"])
                if not article or not clause["elements"]:
                    continue
                number = int(article.group(1))
                if number in {13, 17, 18}:
                    for element in clause["elements"]:
                        prefix = element["titre"].split(".")[0]
                        self.assertEqual(int(prefix), number, element["titre"])

    def test_all_elements_21_ordered_numerically(self):
        clause = next(
            c for s in self.data["sections"] for c in s["clauses"]
            if c["titre"].startswith("Article 22")
        )
        suffixes = [
            tuple(int(p) for p in re.match(r"^(\d+)\.(\d+)", e["titre"]).groups())
            for e in clause["elements"]
        ]
        self.assertEqual(suffixes, sorted(suffixes))

    def test_tables_complete_and_valid(self):
        tables = []

        def gather(node):
            tables.extend(node.get("tables", []))
            for clause in node.get("clauses", []):
                gather(clause)
                for element in clause.get("elements", []):
                    gather(element)

        for section in self.data["sections"]:
            gather(section)
        self.assertEqual(len(tables), 7)
        self.assertEqual(sorted(t["num_page"] for t in tables), [4, 11, 11, 14, 15, 19, 21])
        for table in tables:
            self.assertTrue(table["headers"])
            self.assertTrue(table["rows"])
            for row in table["rows"]:
                self.assertEqual(len(row), len(table["headers"]))
                self.assertTrue(any(cell.strip() for cell in row), row)
        borderless = [t for t in tables if t["extraction_method"] == "borderless_alignment"]
        self.assertEqual(len(borderless), 2)
        self.assertTrue(any("euros" in cell for t in borderless for row in t["rows"] for cell in row))
        self.assertEqual(self.data["quality_report"]["table_integrity_score"], 1.0)

    def test_native_tables_keep_real_layout(self):
        tables = [
            table
            for section in self.data["sections"]
            for clause in section.get("clauses", [])
            for element in clause.get("elements", [])
            for table in [*clause.get("tables", []), *element.get("tables", [])]
        ] + [table for section in self.data["sections"] for table in section.get("tables", [])]

        page14 = next(t for t in tables if t["num_page"] == 14)
        self.assertEqual(page14["headers"][0], "Qui peut résilier ?")
        self.assertEqual(len(page14["headers"]), 3)
        self.assertEqual(len(page14["rows"]), 12)
        self.assertFalse(any(row[0] == "Qui peut résilier ?" for row in page14["rows"]))

        page15 = next(t for t in tables if t["num_page"] == 15)
        self.assertIn("(suite)", page15["headers"][0])
        self.assertFalse(any(row[0] == "(suite)" for row in page15["rows"]))
        self.assertEqual(len(page15["rows"]), 7)

        page21 = next(t for t in tables if t["num_page"] == 21)
        self.assertEqual(page21["headers"], ["Bases juridiques", "Finalités de traitement"])
        self.assertEqual(len(page21["rows"]), 4)
        self.assertIn("Exécution", page21["rows"][0][0])
        self.assertIn("Consentement", page21["rows"][0][0])
        self.assertNotIn("Complémentaire", [row[0] for row in page21["rows"]])
        self.assertTrue(all(row[1] for row in page21["rows"]))

    def test_fiche_subsections_are_clauses(self):
        fiche = self.find_section("Fiche")
        titles = [c["titre"] for c in fiche["clauses"]]
        for prefix in ["2.1.", "2.2.", "3.1.", "3.2.", "3.3.", "3.4."]:
            self.assertTrue(any(t.startswith(prefix) for t in titles), f"{prefix} not a clause: {titles}")
        self.assertTrue(all(not c["elements"] for c in fiche["clauses"]))

    def test_quality_report_is_clean_for_native_pdf(self):
        report = self.data["quality_report"]
        self.assertEqual(report["overall_confidence"], 1.0)
        self.assertEqual(report["text_coverage_ratio"], 1.0)
        self.assertEqual(report["warnings"], [])


@unittest.skipUnless((ROOT / "output" / "CG2SR.json").exists(), "output/CG2SR.json not generated")
class CG2SRInvariantTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with (ROOT / "output" / "CG2SR.json").open(encoding="utf-8") as f:
            cls.data = json.load(f)

    def test_sections_and_preamble(self):
        sections = self.data["sections"]
        self.assertEqual(len(sections), 26)
        self.assertIn(sections[0]["titre"], ("PREAMBULE", "PRÉAMBULE"))
        numbers = []
        for section in sections:
            match = re.match(r"^(\d{1,2})\s*[-–]", section["titre"])
            if match:
                numbers.append(int(match.group(1)))
        self.assertEqual(numbers, list(range(1, 26)))

    def test_expected_clause_keys_captured_and_ordered(self):
        keys = []
        for section in self.data["sections"]:
            for clause in section["clauses"]:
                match = re.match(r"^(\d{1,2}\.\d{1,2})", clause["titre"])
                if match:
                    keys.append(match.group(1))
        expected = {
            "5.1", "5.2", "5.3", "5.4", "6.1", "6.2",
            "14.1", "14.2", "15.1", "15.2",
            "16.1", "16.2", "16.3", "16.4", "16.5",
            "17.1", "17.2", "18.1", "18.2", "18.3",
            "21.1", "21.2", "25.1", "25.2",
        }
        self.assertTrue(expected.issubset(set(keys)), sorted(expected - set(keys)))
        self.assertLess(keys.index("5.1"), keys.index("5.2"))
        self.assertLess(keys.index("18.1"), keys.index("18.2"))

    def test_ocr_quality_reports_honest_limits(self):
        report = self.data["quality_report"]
        self.assertEqual(report["confidence_basis"], "ocr")
        self.assertIsNone(report["table_integrity_score"])
        self.assertGreater(report["overall_confidence"], 0.0)
        self.assertLess(report["overall_confidence"], 1.0)
        self.assertGreater(report["suspicious_long_tokens"], 0)

    def test_scanned_footer_is_page_furniture_not_body(self):
        furniture = [
            item for item in self.data["page_furniture"]
            if item["num_page"] == 5 and "registre" in item["text"].lower()
        ]
        self.assertEqual(len(furniture), 1)
        self.assertGreater(furniture[0]["bbox"][1], 760)

        def body_blocks(node):
            yield from node.get("block", [])
            for clause in node.get("clauses", []):
                yield from body_blocks(clause)
                for element in clause.get("elements", []):
                    yield from body_blocks(element)

        texts = [
            block["text"]
            for section in self.data["sections"]
            for block in body_blocks(section)
            if block["num_page"] == 5
        ]
        self.assertFalse(any("csca" in text.lower() for text in texts))

    def test_warning_has_existing_target_block(self):
        warnings = [
            w for w in self.data["quality_report"]["warnings"]
            if w["code"] == "SPLIT_WORDS"
        ]
        self.assertEqual(len(warnings), 1)
        target_id = warnings[0].get("target_id")
        self.assertTrue(target_id)
        leaf_ids = set()

        def collect(node):
            leaf_ids.update(block["id"] for block in node.get("block", []))
            for clause in node.get("clauses", []):
                collect(clause)
                for element in clause.get("elements", []):
                    collect(element)

        for section in self.data["sections"]:
            collect(section)
        self.assertIn(target_id, leaf_ids)
        self.assertEqual(warnings[0]["page"], 1)


@unittest.skipUnless((ROOT / "output" / "CG3auto.json").exists(), "output/CG3auto.json not generated")
class CG3autoWarningTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with (ROOT / "output" / "CG3auto.json").open(encoding="utf-8") as f:
            cls.data = json.load(f)

    def test_overlap_warning_targets_an_overlapping_block(self):
        warning = next(
            w for w in self.data["quality_report"]["warnings"]
            if w["code"] == "BLOCK_OVERLAP"
        )
        target_id = warning.get("target_id")
        self.assertTrue(target_id)
        leaf_ids = set()

        def collect(node):
            leaf_ids.update(block["id"] for block in node.get("block", []))
            for clause in node.get("clauses", []):
                collect(clause)
                for element in clause.get("elements", []):
                    collect(element)

        for section in self.data["sections"]:
            collect(section)
        self.assertIn(target_id, leaf_ids)
        self.assertEqual(warning["page"], 7)


if __name__ == "__main__":
    unittest.main()
