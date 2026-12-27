"""Extraction des tableaux de pages scannées par un modèle de vision (Groq).

Activée uniquement si l'option est demandée et que GROQ_API_KEY est défini.
La sortie du modèle est traitée comme non fiable : elle doit être un JSON strict,
et chaque tableau est validé (en-têtes, largeur des lignes). Toute réponse
invalide est consignée dans le rapport au lieu d'être ignorée silencieusement.
"""

from __future__ import annotations

import base64
import json
import os
import re
from dataclasses import dataclass, field
from typing import Any

from src.models import TableBlock

DEFAULT_MODEL = "meta-llama/llama-4-scout-17b-16e-instruct"
EXTRACTION_METHOD = "vlm_groq"

PROMPT = """Tu lis une page de Conditions Générales d'assurance (français).
Réponds avec un JSON strict, sans texte autour, sans balises de code, de la forme :
{"tables": [{"caption": "titre ou null", "headers": ["..."], "rows": [["...", "..."]]}],
 "text": "tout le texte de la page, hors tableaux, paragraphes séparés par une ligne vide"}
Règles :
- Recopie les valeurs et le texte EXACTEMENT tels qu'ils apparaissent (accents, apostrophes, montants). N'invente, ne résume, ne corrige rien.
- Dans "text", sépare les mots correctement : ne colle pas deux mots et ne coupe pas un mot en deux.
- Dans "text", n'inclus pas le contenu des tableaux (il est dans "tables").
- Chaque ligne d'un tableau a exactement autant de cellules que d'en-têtes ; une cellule vide est "".
- Sans tableau, "tables" est une liste vide. Sans texte lisible, "text" est "".
"""

_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)


@dataclass
class VlmResult:
    tables: list[TableBlock] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    # Paragraphes de texte relus par le modèle (hors tableaux), vides si non demandé ou échec.
    paragraphs: list[str] = field(default_factory=list)


def _parse_json(raw: str) -> dict[str, Any]:
    cleaned = _FENCE_RE.sub("", raw).strip()
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("no JSON object in model output")
    return json.loads(cleaned[start : end + 1])


def _validate_table(raw: Any, num_page: int) -> TableBlock:
    if not isinstance(raw, dict):
        raise ValueError("table is not an object")
    headers = raw.get("headers")
    rows = raw.get("rows")
    if not isinstance(headers, list) or not headers or not all(isinstance(h, str) for h in headers):
        raise ValueError("headers missing or not a list of strings")
    if not isinstance(rows, list) or not rows:
        raise ValueError("rows missing or empty")
    clean_rows: list[list[str]] = []
    for row in rows:
        if not isinstance(row, list) or len(row) != len(headers):
            raise ValueError(f"row width {len(row) if isinstance(row, list) else '?'} != {len(headers)} headers")
        clean_rows.append([str(cell) if cell is not None else "" for cell in row])
    caption = raw.get("caption")
    return TableBlock(
        num_page=num_page,
        headers=[h.strip() for h in headers],
        rows=clean_rows,
        caption=caption if isinstance(caption, str) and caption.strip() else None,
        confidence=0.8,
        status="ok",
        bbox=None,
        extraction_method=EXTRACTION_METHOD,
    )


def tables_from_model_output(raw: str, num_page: int) -> VlmResult:
    result = VlmResult()
    try:
        payload = _parse_json(raw)
    except (ValueError, json.JSONDecodeError) as exc:
        result.errors.append(f"page {num_page}: invalid JSON from VLM ({exc})")
        return result
    tables = payload.get("tables", [])
    if not isinstance(tables, list):
        result.errors.append(f"page {num_page}: 'tables' is not a list")
        return result
    text = payload.get("text", "")
    if isinstance(text, str):
        result.paragraphs = [para.strip() for para in re.split(r"\n\s*\n", text) if para.strip()]
    for index, raw_table in enumerate(tables):
        try:
            result.tables.append(_validate_table(raw_table, num_page))
        except ValueError as exc:
            result.errors.append(f"page {num_page}, table {index}: rejected ({exc})")
    return result


DEFAULT_OPENROUTER_MODEL = "google/gemma-4-31b-it:free"


class _OpenRouterClient:
    """Minimal OpenAI-compatible client for OpenRouter using urllib."""

    def __init__(self, api_key: str) -> None:
        self.api_key = api_key
        self.chat = self
        self.completions = self

    def create(self, *, model: str, messages: list[dict[str, Any]], temperature: float = 0.0, max_tokens: int = 4096) -> Any:
        import urllib.request
        body = json.dumps({"model": model, "messages": messages, "temperature": temperature, "max_tokens": max_tokens}).encode("utf-8")
        req = urllib.request.Request(
            "https://openrouter.ai/api/v1/chat/completions",
            data=body,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=90) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        content = payload["choices"][0]["message"]["content"]
        return type("Resp", (), {"choices": [type("Choice", (), {"message": type("Msg", (), {"content": content})()})()]})()


class GroqTableExtractor:
    """Appel au modèle de vision (Groq ou OpenRouter). Le client est injectable pour les tests."""

    def __init__(self, model: str | None = None, client: Any | None = None) -> None:
        if client is None:
            or_key = os.environ.get("OPENROUTER_API_KEY")
            groq_key = os.environ.get("GROQ_API_KEY")
            if or_key:
                self.model = model or os.environ.get("OPENROUTER_VLM_MODEL", DEFAULT_OPENROUTER_MODEL)
                client = _OpenRouterClient(api_key=or_key)
            elif groq_key:
                self.model = model or os.environ.get("GROQ_VLM_MODEL", DEFAULT_MODEL)
                from groq import Groq

                client = Groq(api_key=groq_key)
            else:
                raise RuntimeError("OPENROUTER_API_KEY or GROQ_API_KEY is not set; VLM table extraction is disabled.")
        else:
            self.model = model or os.environ.get("GROQ_VLM_MODEL", DEFAULT_MODEL)
        self.client = client

    def extract_page(self, png_bytes: bytes, num_page: int) -> VlmResult:
        image_b64 = base64.b64encode(png_bytes).decode("ascii")
        try:
            response = self.client.chat.completions.create(
                model=self.model,
                temperature=0,
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": PROMPT},
                            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{image_b64}"}},
                        ],
                    }
                ],
            )
            raw = response.choices[0].message.content or ""
        except Exception as exc:  # réseau, quota, modèle indisponible : signalé, pas masqué
            return VlmResult(errors=[f"page {num_page}: VLM call failed ({type(exc).__name__}: {exc})"])
        return tables_from_model_output(raw, num_page)
