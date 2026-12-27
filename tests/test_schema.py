"""Validate extracted JSON outputs against schema/document.schema.json."""

import json
import os
import unittest

import jsonschema

from src.models import Clause, DocumentMetadata, Element, ExtractedDocument, Section, TextBlock


class SchemaTests(unittest.TestCase):
    def test_schema_is_valid_json_and_matches_model(self):
        schema_path = os.path.join("schema", "document.schema.json")
        with open(schema_path, encoding="utf-8") as fh:
            schema = json.load(fh)
        self.assertIn("metadata", schema["required"])
        self.assertEqual(schema["properties"]["metadata"]["properties"]["schema_version"]["type"], "string")

        doc = ExtractedDocument(
            metadata=DocumentMetadata(
                source_file="sample.pdf",
                source_sha256="abc123",
                total_pages=1,
                extraction_mode="native",
            ),
            sections=[
                Section(
                    id="s1",
                    numbering="1",
                    titre="1 - OBJET",
                    num_page=1,
                    block=[TextBlock(text="Texte", num_page=1, confidence=None, method="native")],
                    clauses=[
                        Clause(
                            id="s1.c1",
                            parent_id="s1",
                            numbering="1.1",
                            titre="1.1 - Portée",
                            num_page=1,
                            elements=[
                                Element(
                                    id="s1.c1.e1",
                                    parent_id="s1.c1",
                                    numbering="a",
                                    titre="a) Détail",
                                    num_page=1,
                                )
                            ],
                        )
                    ],
                )
            ],
            quality_report={"warnings": [{"code": "SPLIT_WORDS", "message": "test", "count": 1}]},
        ).to_dict()

        for key in schema["required"]:
            self.assertIn(key, doc)
        for key in schema["properties"]["metadata"]["required"]:
            self.assertIn(key, doc["metadata"])
        self.assertEqual(doc["metadata"]["schema_version"], "1.2")
        self.assertEqual(doc["metadata"]["page_sizes"], [])
        blk = doc["sections"][0]["block"][0]
        self.assertIsNone(blk["confidence"])
        self.assertEqual(blk["method"], "native")
        self.assertEqual(blk["order"], 0)
        self.assertIn("id", blk)
        self.assertNotIn("line_bboxes", blk)

        errors = list(jsonschema.Draft202012Validator(schema).iter_errors(doc))
        self.assertEqual(errors, [])

        invalid = json.loads(json.dumps(doc))
        invalid["quality_report"]["warnings"][0]["unexpected"] = True
        self.assertTrue(
            list(jsonschema.Draft202012Validator(schema).iter_errors(invalid))
        )


if __name__ == "__main__":
    unittest.main()
