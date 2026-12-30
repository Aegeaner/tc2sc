"""Rendering and OCR workers.

Each worker renders pages in memory with pypdfium2 and runs RapidOCR's
PP-OCRv6 ONNX pipeline. Workers never receive image buffers through IPC; they
only open the source PDF path and return compact line geometry + text.
"""

from __future__ import annotations

import multiprocessing as mp
import os
import sys
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from .models import OcrLine, PageOCR
from .text import normalize_ocr_text

_ENGINE: Any = None
_PDF: Any = None
_DPI: int = 200
_THREADS: int = 4
_MAX_SIDE: int = 2400


def resolve_runtime(
    workers: int, threads: int, page_count: int
) -> tuple[int, int]:
    """Choose worker count and per-worker ONNX threads.

    Auto mode caps at 4 workers because each ONNX worker uses roughly 0.65 GB
    RSS in practice; a 4-worker default is safe on 8 GB machines while still
    giving a large speedup over sequential OCR.
    """
    cpu = os.cpu_count() or 1
    if workers <= 0:
        workers = min(4, cpu, max(1, page_count))
    else:
        workers = max(1, min(int(workers), max(1, page_count)))
    if threads <= 0:
        if workers == 1:
            threads = min(8, cpu)
        else:
            threads = max(1, min(4, cpu // workers))
    threads = max(1, int(threads))
    return workers, threads


def _close_worker_pdf() -> None:
    global _PDF
    if _PDF is not None:
        try:
            _PDF.close()
        except Exception:
            pass
        _PDF = None


def _worker_init(pdf_path: str, dpi: int, threads: int, max_side: int) -> None:
    global _PDF, _DPI, _THREADS, _MAX_SIDE
    import pypdfium2 as pdfium

    _DPI = int(dpi)
    _THREADS = int(threads)
    _MAX_SIDE = int(max_side)
    _close_worker_pdf()
    _PDF = pdfium.PdfDocument(pdf_path)


def _get_engine():
    global _ENGINE
    if _ENGINE is None:
        from rapidocr import RapidOCR

        params = {
            "Global.log_level": "error",
            "Global.max_side_len": _MAX_SIDE,
            "Global.text_score": 0.5,
            "EngineConfig.onnxruntime.enable_cpu_mem_arena": False,
            "EngineConfig.onnxruntime.inter_op_num_threads": 1,
            "EngineConfig.onnxruntime.intra_op_num_threads": _THREADS,
        }
        _ENGINE = RapidOCR(params=params)
    return _ENGINE


def _ocr_page_task(page_index: int) -> dict[str, Any]:
    if _PDF is None:
        raise RuntimeError("OCR worker 未初始化")
    try:
        page = _PDF[page_index]
        bitmap = page.render(scale=_DPI / 72.0)
        pil_image = bitmap.to_pil().convert("RGB")
        width, height = pil_image.size
        try:
            bitmap.close()
        except Exception:
            pass

        import numpy as np

        image = np.asarray(pil_image)
        engine = _get_engine()
        result = engine(image)

        raw_lines: list[dict[str, Any]] = []
        txts = getattr(result, "txts", None)
        scores = getattr(result, "scores", None)
        boxes = getattr(result, "boxes", None)
        if txts is not None and scores is not None and boxes is not None:
            for text, score, box in zip(txts, scores, boxes):
                clean = normalize_ocr_text(str(text))
                if not clean:
                    continue
                arr = np.asarray(box, dtype=float).reshape(-1, 2)
                x0 = float(np.clip(arr[:, 0].min(), 0, width))
                y0 = float(np.clip(arr[:, 1].min(), 0, height))
                x1 = float(np.clip(arr[:, 0].max(), 0, width))
                y1 = float(np.clip(arr[:, 1].max(), 0, height))
                if x1 - x0 < 1.0 or y1 - y0 < 1.0:
                    continue
                raw_lines.append(
                    {
                        "text": clean,
                        "score": float(score),
                        "box": [x0, y0, x1, y1],
                    }
                )
        return {
            "index": page_index,
            "width": int(width),
            "height": int(height),
            "lines": raw_lines,
            "elapsed": float(getattr(result, "elapse", 0.0) or 0.0),
        }
    except Exception as exc:
        raise RuntimeError(f"第 {page_index + 1} 页 OCR 失败：{exc}") from exc


def _to_page_ocr(payload: dict[str, Any]) -> PageOCR:
    lines = [
        OcrLine(
            text=item["text"],
            score=float(item["score"]),
            box=tuple(float(v) for v in item["box"]),  # type: ignore[arg-type]
            page=int(payload["index"]),
        )
        for item in payload["lines"]
    ]
    return PageOCR(
        index=int(payload["index"]),
        width=int(payload["width"]),
        height=int(payload["height"]),
        lines=lines,
        elapsed=float(payload.get("elapsed", 0.0)),
    )


def ocr_pdf(
    pdf_path: str | Path,
    page_indices: list[int],
    *,
    dpi: int = 200,
    workers: int = 4,
    threads: int = 4,
    max_side: int = 2400,
    progress: bool = True,
) -> list[PageOCR]:
    """OCR the selected 0-based pages and return results in page order."""
    pdf_path = str(Path(pdf_path))
    if not page_indices:
        return []

    progress_bar = None
    if progress:
        try:
            from tqdm import tqdm

            progress_bar = tqdm(
                total=len(page_indices),
                desc="OCR",
                unit="页",
                file=sys.stderr,
                dynamic_ncols=True,
            )
        except Exception:
            progress_bar = None

    payloads: dict[int, dict[str, Any]] = {}
    try:
        if workers <= 1 or len(page_indices) == 1:
            _worker_init(pdf_path, dpi, threads, max_side)
            for index in page_indices:
                payloads[index] = _ocr_page_task(index)
                if progress_bar is not None:
                    progress_bar.update(1)
            _close_worker_pdf()
        else:
            # Spawn avoids forking a process that has already initialized
            # ONNX Runtime / PDFium (which can deadlock or crash children).
            context = mp.get_context("spawn")
            with ProcessPoolExecutor(
                max_workers=min(workers, len(page_indices)),
                mp_context=context,
                initializer=_worker_init,
                initargs=(pdf_path, int(dpi), int(threads), int(max_side)),
            ) as executor:
                futures = {
                    executor.submit(_ocr_page_task, index): index
                    for index in page_indices
                }
                for future in as_completed(futures):
                    payload = future.result()
                    payloads[int(payload["index"])] = payload
                    if progress_bar is not None:
                        progress_bar.update(1)
    finally:
        if progress_bar is not None:
            progress_bar.close()

    return [_to_page_ocr(payloads[i]) for i in sorted(payloads)]
