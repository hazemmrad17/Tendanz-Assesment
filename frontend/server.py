"""Lightweight local server for the Material 3 side-by-side extraction viewer."""

from __future__ import annotations

import json
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import numpy as np
from PIL import Image
import pymupdf as fitz
from rapidocr import RapidOCR

ROOT = Path(__file__).resolve().parent.parent
FRONTEND_DIR = ROOT / "frontend"
OUTPUT_DIR = ROOT / "output"

_OCR_ENGINE: RapidOCR | None = None
_BBOX_CACHE: dict[tuple[str, int], dict] = {}


def _get_ocr() -> RapidOCR:
    global _OCR_ENGINE
    if _OCR_ENGINE is None:
        _OCR_ENGINE = RapidOCR()
    return _OCR_ENGINE

DOCS = {
    "CG2SR": ROOT / "CG2SR.pdf",
    "CG3auto": ROOT / "CG3auto.pdf",
}


class ViewerHandler(SimpleHTTPRequestHandler):
    """Serves the Material 3 frontend, JSON outputs, and on-demand PDF page renders."""

    def translate_path(self, path: str) -> str:
        parsed = urlparse(path).path
        if parsed == "/" or parsed == "/index.html":
            return str(FRONTEND_DIR / "index.html")
        return str(FRONTEND_DIR / parsed.lstrip("/"))

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        qs = parse_qs(parsed.query)

        if parsed.path == "/api/docs":
            available = [
                name for name, pdf in DOCS.items()
                if pdf.exists() and (OUTPUT_DIR / f"{name}.json").exists()
            ]
            self._send_json({"docs": available})
            return

        if parsed.path == "/api/json":
            doc_name = qs.get("doc", ["CG2SR"])[0]
            json_path = OUTPUT_DIR / f"{doc_name}.json"
            if not json_path.exists():
                self.send_error(404, "JSON not found")
                return
            data = json_path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        if parsed.path == "/api/page":
            doc_name = qs.get("doc", ["CG2SR"])[0]
            page_num = int(qs.get("page", ["1"])[0])
            pdf_path = DOCS.get(doc_name)
            if not pdf_path or not pdf_path.exists():
                self.send_error(404, "PDF not found")
                return
            doc = fitz.open(str(pdf_path))
            if page_num < 1 or page_num > len(doc):
                doc.close()
                self.send_error(400, "Page out of range")
                return
            page = doc[page_num - 1]
            pix = page.get_pixmap(matrix=fitz.Matrix(150 / 72.0, 150 / 72.0), alpha=False)
            png_bytes = pix.tobytes("png")
            doc.close()

            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(png_bytes)))
            self.end_headers()
            self.wfile.write(png_bytes)
            return

        if parsed.path == "/api/bboxes":
            doc_name = qs.get("doc", ["CG2SR"])[0]
            page_num = int(qs.get("page", ["1"])[0])
            cache_key = (doc_name, page_num)
            if cache_key in _BBOX_CACHE:
                self._send_json(_BBOX_CACHE[cache_key])
                return

            pdf_path = DOCS.get(doc_name)
            if not pdf_path or not pdf_path.exists():
                self.send_error(404, "PDF not found")
                return
            doc = fitz.open(str(pdf_path))
            if page_num < 1 or page_num > len(doc):
                doc.close()
                self.send_error(400, "Page out of range")
                return
            page = doc[page_num - 1]
            w, h = page.rect.width, page.rect.height
            boxes = []
            for b in page.get_text("blocks"):
                x0, y0, x1, y1, text, _, btype = b
                if btype == 0 and text.strip():
                    boxes.append({
                        "x0": round(x0 / w, 4),
                        "y0": round(y0 / h, 4),
                        "x1": round(x1 / w, 4),
                        "y1": round(y1 / h, 4),
                        "text": text.strip()[:120],
                    })

            if not boxes:
                pix = page.get_pixmap(matrix=fitz.Matrix(150 / 72.0, 150 / 72.0), alpha=False)
                img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                res = _get_ocr()(np.array(img))
                pw, ph = float(pix.width), float(pix.height)
                if res and getattr(res, "boxes", None) is not None:
                    for box, txt in zip(res.boxes, res.txts):
                        xs = [pt[0] for pt in box]
                        ys = [pt[1] for pt in box]
                        if str(txt).strip():
                            boxes.append({
                                "x0": round(min(xs) / pw, 4),
                                "y0": round(min(ys) / ph, 4),
                                "x1": round(max(xs) / pw, 4),
                                "y1": round(max(ys) / ph, 4),
                                "text": str(txt).strip()[:120],
                            })

            doc.close()
            payload = {"width": w, "height": h, "boxes": boxes}
            _BBOX_CACHE[cache_key] = payload
            self._send_json(payload)
            return

        super().do_GET()

    def _send_json(self, payload: dict) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


if __name__ == "__main__":
    port = 8765
    print(f"Material 3 Viewer running at http://localhost:{port}")
    ThreadingHTTPServer(("127.0.0.1", port), ViewerHandler).serve_forever()
