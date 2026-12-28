import json
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.vlm_tables import OpenRouterTableExtractor, tables_from_model_output


def _fake_client(content: str):
    message = SimpleNamespace(content=content)
    choice = SimpleNamespace(message=message)
    response = SimpleNamespace(choices=[choice])
    completions = SimpleNamespace(create=lambda **kwargs: response)
    return SimpleNamespace(chat=SimpleNamespace(completions=completions))


class VlmTableParsingTests(unittest.TestCase):
    def test_valid_output_becomes_table_block(self):
        raw = json.dumps({"tables": [{"caption": "Franchises", "headers": ["Garantie", "Montant"], "rows": [["Vol", "300 euros"]]}]})
        result = tables_from_model_output(raw, num_page=4)
        self.assertEqual(result.errors, [])
        table = result.tables[0]
        self.assertEqual(table.num_page, 4)
        self.assertEqual(table.headers, ["Garantie", "Montant"])
        self.assertEqual(table.rows, [["Vol", "300 euros"]])
        self.assertEqual(table.caption, "Franchises")
        self.assertEqual(table.extraction_method, "vlm_openrouter")

    def test_code_fences_and_prose_are_tolerated(self):
        raw = 'Voici le résultat :\n```json\n{"tables": []}\n```'
        result = tables_from_model_output(raw, num_page=2)
        self.assertEqual(result.tables, [])
        self.assertEqual(result.errors, [])

    def test_row_width_mismatch_is_rejected_and_reported(self):
        raw = json.dumps({"tables": [{"headers": ["A", "B"], "rows": [["only one"]]}]})
        result = tables_from_model_output(raw, num_page=7)
        self.assertEqual(result.tables, [])
        self.assertTrue(any("rejected" in e for e in result.errors))

    def test_invalid_json_is_reported_not_silent(self):
        result = tables_from_model_output("pas du JSON du tout", num_page=3)
        self.assertEqual(result.tables, [])
        self.assertTrue(any("invalid JSON" in e for e in result.errors))

    def test_api_failure_is_reported(self):
        client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=mock.Mock(side_effect=RuntimeError("quota")))))
        extractor = OpenRouterTableExtractor(model="m", client=client)
        result = extractor.extract_page(b"png", num_page=9)
        self.assertEqual(result.tables, [])
        self.assertTrue(any("VLM call failed" in e for e in result.errors))

    def test_extractor_sends_page_image_and_parses_answer(self):
        payload = json.dumps({"tables": [{"headers": ["X"], "rows": [["1"]]}]})
        extractor = OpenRouterTableExtractor(model="m", client=_fake_client(payload))
        result = extractor.extract_page(b"\x89PNG", num_page=5)
        self.assertEqual(len(result.tables), 1)
        self.assertEqual(result.tables[0].num_page, 5)

    def test_missing_key_fails_clearly(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(RuntimeError):
                OpenRouterTableExtractor()

    def test_groq_key_alone_is_not_a_provider(self):
        with mock.patch.dict(os.environ, {"GROQ_API_KEY": "unused"}, clear=True):
            with self.assertRaises(RuntimeError):
                OpenRouterTableExtractor()


if __name__ == "__main__":
    unittest.main()
