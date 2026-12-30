"""PDF metadata and validation helpers (pure Python, fork-safe)."""

from __future__ import annotations

from pathlib import Path
from typing import Any


class PdfOpenError(RuntimeError):
    """Raised when a PDF cannot be opened or is encrypted."""


def get_pdf_info(path: str | Path) -> dict[str, Any]:
    from pypdf import PdfReader

    pdf_path = Path(path)
    if not pdf_path.is_file():
        raise PdfOpenError(f"找不到 PDF 文件：{pdf_path}")
    try:
        reader = PdfReader(str(pdf_path))
    except Exception as exc:  # pypdf raises several error types
        raise PdfOpenError(f"无法打开 PDF：{pdf_path}（{exc}）") from exc

    if reader.is_encrypted:
        raise PdfOpenError(
            f"PDF 已加密，无法读取：{pdf_path}。请先用 qpdf --decrypt 或 PDF 工具解除密码。"
        )

    try:
        page_count = len(reader.pages)
    except Exception as exc:
        raise PdfOpenError(f"读取 PDF 页数失败：{exc}") from exc
    if page_count <= 0:
        raise PdfOpenError(f"PDF 没有页面：{pdf_path}")

    metadata: dict[str, str] = {}
    try:
        raw_meta = reader.metadata or {}
        for key, value in dict(raw_meta).items():
            if value is None:
                continue
            metadata[str(key).lstrip("/")] = str(value).strip()
    except Exception:
        metadata = {}

    return {"page_count": page_count, "metadata": metadata}
