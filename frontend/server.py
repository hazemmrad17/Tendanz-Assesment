"""Lightweight local server for the Material 3 side-by-side extraction viewer."""

from __future__ import annotations

import json
import os
import sys
import threading
import time
import uuid
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pymupdf as fitz

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
FRONTEND_DIR = ROOT / "frontend"
OUTPUT_DIR = ROOT / "output"


def _discover_docs() -> dict[str, Path]:
    docs: dict[str, Path] = {}
    for folder in (ROOT, ROOT / "unseen"):
        if folder.exists():
            for pdf in sorted(folder.glob("*.pdf")):
                docs.setdefault(pdf.stem, pdf)
    return docs


DOCS = _discover_docs()
_JOBS: dict[str, dict] = {}
_JOBS_LOCK = threading.Lock()


def _is_uploaded(pdf_path: Path) -> bool:
    return (ROOT / "unseen") in pdf_path.parents


def _output_json_path(doc_name: str) -> Path | None:
    if not doc_name or Path(doc_name).name != doc_name:
        return None
    return OUTPUT_DIR / f"{doc_name}.json"


def _load_openrouter_env() -> None:
    env_path = ROOT / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        if "=" not in line or line.strip().startswith("#"):
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key in {"OPENROUTER_API_KEY", "OPENROUTER_VLM_MODEL"} and value:
            os.environ.setdefault(key, value)


def _progress_percent(stage: str, current: int, total: int) -> int:
    if stage == "prepare":
        return 2
    if stage == "extract":
        if total <= 0:
            return 3
        return min(95, 3 + int(round(92 * current / total)))
    if stage == "parse":
        return 96
    if stage == "evaluate":
        return 98
    if stage == "save":
        return 99
    if stage == "done":
        return 100
    return 0


def _update_job(job_id: str, **changes) -> None:
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
        if job is None:
            return
        job.update(changes)
        job["updated_at"] = time.time()


def _prune_jobs_locked() -> None:
    if len(_JOBS) <= 60:
        return
    finished = sorted(
        (job.get("updated_at", 0.0), job_id)
        for job_id, job in _JOBS.items()
        if job.get("status") in {"done", "error"}
    )
    for _, job_id in finished[: max(1, len(_JOBS) - 40)]:
        _JOBS.pop(job_id, None)


def _run_job(job_id: str, pdf_path: Path, stem: str) -> None:
    _update_job(
        job_id,
        status="running",
        stage="prepare",
        percent=2,
        message="Préparation du document...",
    )

    def on_progress(stage: str, current: int, total: int, message: str) -> None:
        _update_job(
            job_id,
            stage=stage,
            current=current,
            total=total,
            percent=_progress_percent(stage, current, total),
            message=message,
        )

    try:
        from src.pipeline import extract_document

        doc, _pages, _mode = extract_document(pdf_path, progress=on_progress)
        _update_job(
            job_id,
            stage="save",
            percent=99,
            message="Enregistrement du JSON...",
        )
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        (OUTPUT_DIR / f"{stem}.json").write_text(
            json.dumps(doc.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
        )
        DOCS[stem] = pdf_path
        _update_job(
            job_id,
            status="done",
            stage="done",
            percent=100,
            message="Extraction terminée",
            error=None,
        )
    except Exception as exc:
        print(f"[ERROR] Extraction failed for {stem}: {exc}", file=sys.stderr)
        _update_job(
            job_id,
            status="error",
            stage="error",
            message=f"Échec de l'extraction : {exc}",
            error=str(exc),
        )


def _start_job(pdf_path: Path, stem: str) -> str:
    job_id = uuid.uuid4().hex[:12]
    with _JOBS_LOCK:
        _prune_jobs_locked()
        _JOBS[job_id] = {
            "id": job_id,
            "doc": stem,
            "filename": pdf_path.name,
            "status": "queued",
            "stage": "prepare",
            "current": 0,
            "total": 0,
            "percent": 1,
            "message": "Préparation du document...",
            "error": None,
            "updated_at": time.time(),
        }
    threading.Thread(
        target=_run_job,
        args=(job_id, pdf_path, stem),
        daemon=True,
        name=f"extract-{stem}",
    ).start()
    return job_id


class ViewerHandler(SimpleHTTPRequestHandler):
    """Serves the Material 3 frontend, JSON outputs, and on-demand PDF page renders."""

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def translate_path(self, path: str) -> str:
        parsed = urlparse(path).path
        if parsed == "/" or parsed == "/index.html":
            return str(FRONTEND_DIR / "index.html")
        return str(FRONTEND_DIR / parsed.lstrip("/"))

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        qs = parse_qs(parsed.query)

        if parsed.path == "/api/docs":
            DOCS.update(_discover_docs())
            available = [
                name for name, pdf in DOCS.items()
                if pdf.exists() and (OUTPUT_DIR / f"{name}.json").exists()
            ]
            uploaded = [name for name in available if _is_uploaded(DOCS[name])]
            self._send_json({"docs": available, "uploaded": uploaded})
            return

        if parsed.path == "/api/job":
            job_id = qs.get("id", [""])[0]
            with _JOBS_LOCK:
                job = dict(_JOBS[job_id]) if job_id in _JOBS else None
            if job is None:
                self._send_json({"error": "Job not found"}, status=404)
                return
            self._send_json(job)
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

        super().do_GET()

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        qs = parse_qs(parsed.query)
        if parsed.path == "/api/vlm-fix":
            doc_name = qs.get("doc", [""])[0]
            try:
                page_num = int(qs.get("page", ["1"])[0])
            except ValueError:
                self._send_json({"error": "Invalid page number"}, status=400)
                return
            pdf_path = DOCS.get(doc_name)
            if not pdf_path or not pdf_path.exists():
                self._send_json({"error": "PDF not found"}, status=404)
                return
            _load_openrouter_env()
            try:
                from src.vlm_tables import OpenRouterTableExtractor
                extractor = OpenRouterTableExtractor()
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=503)
                return
            doc = fitz.open(str(pdf_path))
            if page_num < 1 or page_num > len(doc):
                doc.close()
                self._send_json({"error": "Page out of range"}, status=400)
                return
            pix = doc[page_num - 1].get_pixmap(matrix=fitz.Matrix(150 / 72.0, 150 / 72.0), alpha=False)
            png_bytes = pix.tobytes("png")
            doc.close()
            res = extractor.extract_page(png_bytes, page_num)
            self._send_json({"paragraphs": res.paragraphs, "errors": res.errors, "model": extractor.model})
            return

        if parsed.path == "/api/save-json":
            doc_name = qs.get("doc", [""])[0]
            json_path = _output_json_path(doc_name)
            if json_path is None or not json_path.exists():
                self._send_json({"error": "JSON not found"}, status=404)
                return
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0:
                self._send_json({"error": "Empty body"}, status=400)
                return
            try:
                payload = json.loads(self.rfile.read(length).decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                self._send_json({"error": "Invalid JSON body"}, status=400)
                return
            if not isinstance(payload, dict):
                self._send_json({"error": "JSON body must be an object"}, status=400)
                return
            json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            self._send_json({"saved": True})
            return

        if parsed.path == "/api/delete":
            doc_name = qs.get("doc", [""])[0]
            if not doc_name:
                self._send_json({"error": "Missing doc"}, status=400)
                return
            pdf_path = DOCS.get(doc_name)
            if not pdf_path or not pdf_path.exists():
                self._send_json({"error": "PDF not found"}, status=404)
                return
            if not _is_uploaded(pdf_path):
                self._send_json({"error": "Only uploaded PDFs can be deleted"}, status=403)
                return
            json_path = _output_json_path(doc_name)
            if json_path is not None and json_path.exists():
                json_path.unlink()
            pdf_path.unlink()
            DOCS.pop(doc_name, None)
            self._send_json({"deleted": doc_name})
            return

        if parsed.path == "/api/rescan":
            doc_name = qs.get("doc", [""])[0]
            pdf_path = DOCS.get(doc_name)
            if not pdf_path or not pdf_path.exists():
                self.send_error(404, "PDF not found")
                return
            job_id = _start_job(pdf_path, doc_name)
            self._send_json({"doc": doc_name, "job": job_id})
            return

        if parsed.path != "/api/upload":
            self.send_error(404, "Not found")
            return
        raw_name = qs.get("name", ["uploaded.pdf"])[0]
        safe_stem = Path(raw_name).stem.replace(" ", "_") or "uploaded"
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            self.send_error(400, "Empty body")
            return
        data = self.rfile.read(length)
        unseen_dir = ROOT / "unseen"
        unseen_dir.mkdir(parents=True, exist_ok=True)
        pdf_path = unseen_dir / f"{safe_stem}.pdf"
        pdf_path.write_bytes(data)
        DOCS[safe_stem] = pdf_path
        job_id = _start_job(pdf_path, safe_stem)
        self._send_json({"doc": safe_stem, "job": job_id})

    def _send_json(self, payload: dict, status: int = 200) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


if __name__ == "__main__":
    port = 8765
    print(f"Material 3 Viewer running at http://localhost:{port}")
    ThreadingHTTPServer(("127.0.0.1", port), ViewerHandler).serve_forever()
