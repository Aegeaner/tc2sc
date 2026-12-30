"""High-level PDF -> structured Simplified Chinese Document pipeline."""

from __future__ import annotations

import time
from pathlib import Path

from .layout import build_document
from .models import Document
from .ocr import ocr_pdf, resolve_runtime
from .pdf import get_pdf_info
from .text import make_converter, parse_page_spec


def analyze_pdf(
    pdf_path: str | Path,
    *,
    dpi: int = 200,
    workers: int = 0,
    threads: int = 0,
    max_side: int = 2400,
    page_spec: str | None = None,
    conversion: str = "tw2s",
    title: str | None = None,
    author: str | None = None,
    progress: bool = True,
) -> Document:
    """OCR a scanned Traditional Chinese PDF and return a Simplified Document."""
    started = time.perf_counter()
    source_path = Path(pdf_path)
    if dpi < 72 or dpi > 600:
        raise ValueError("DPI 必须在 72 到 600 之间")
    if max_side < 320:
        raise ValueError("max_side 必须至少为 320")

    info = get_pdf_info(source_path)
    page_indices = parse_page_spec(page_spec, info["page_count"])
    resolved_workers, resolved_threads = resolve_runtime(
        workers, threads, len(page_indices)
    )

    converter = make_converter(conversion)

    pages = ocr_pdf(
        source_path,
        page_indices,
        dpi=dpi,
        workers=resolved_workers,
        threads=resolved_threads,
        max_side=max_side,
        progress=progress,
    )

    if not any(page.lines for page in pages):
        raise RuntimeError(
            "未识别到任何文字。请检查 PDF 是否为清晰的扫描件，或尝试提高 --dpi。"
        )

    document = build_document(
        pages,
        converter.convert,
        title_override=title,
        author_override=author,
        metadata=info["metadata"],
        fallback_title=source_path.stem,
    )
    document.stats["total_seconds"] = round(time.perf_counter() - started, 2)
    return document
