"""Text cleanup, fragment joining, page-artifact removal and OpenCC conversion."""

from __future__ import annotations

import math
import re
import unicodedata
from collections import defaultdict

from .models import OcrLine, PageOCR

CJK = r"\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff"
_CJK_RE = re.compile(f"[{CJK}]")
_CJK_GAP_RE = re.compile(f"([{CJK}])\\s+(?=[{CJK}])")
_CJK_PUNCT = "，。！？；：、）》」』】〕〉…—"
_CJK_OPEN = "（《「『【〔〈"
_PUNCT_GAP_RE = re.compile(f"\\s*([{re.escape(_CJK_PUNCT)}])\\s*")
_OPEN_GAP_RE = re.compile(f"\\s*([{re.escape(_CJK_OPEN)}])\\s*")

TERMINAL_END_RE = re.compile(r"[。！？!?…][」』】）》）\"']?\s*$")
TERMINAL_CHARS = "。！？!?…"

# Pure page numbers in Latin, Chinese numerals, or with decorative dashes.
PAGE_NUMBER_RE = re.compile(
    r"^[\s\-—–·•]*"
    r"(?:\d{1,4}|[ivxlcdm]{1,8}|[IVXLCDM]{1,8}|[〇零一二三四五六七八九十百千]{1,8}"
    r"|第\s*\d{1,4}\s*[頁页])"
    r"[\s\-—–·•]*$"
)

LIST_START_RE = re.compile(
    r"^\s*(?:"
    r"[•●○▪■□◆◇·※]"
    r"|[-*]\s+"
    r"|\d{1,3}\s*[.、)）]"
    r"|[一二三四五六七八九十]{1,3}\s*、"
    r"|[（(]\s*(?:\d{1,3}|[一二三四五六七八九十]{1,3})\s*[)）]"
    r"|[①-⑳]"
    r")"
)

_ASCII_WORD = re.compile(r"[A-Za-z0-9]")


def normalize_ocr_text(text: str) -> str:
    """Normalize OCR whitespace without damaging Chinese or Latin text."""
    if not text:
        return ""
    text = text.replace("\u3000", " ").replace("\u00a0", " ")
    text = re.sub(r"[\u200b-\u200f\ufeff\u2060]", "", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t\f\v]+", " ", text)
    text = re.sub(r"\s*\n\s*", "\n", text)

    text = _PUNCT_GAP_RE.sub(r"\1", text)
    text = _OPEN_GAP_RE.sub(r"\1", text)
    previous = None
    while previous != text:
        previous = text
        text = _CJK_GAP_RE.sub(r"\1", text)
    text = re.sub(r" {2,}", " ", text)
    return text.strip()


def _is_ascii_word_char(ch: str) -> bool:
    return bool(ch) and ch.isascii() and (ch.isalnum() or ch in "'\"")


def join_fragments(left: str, right: str) -> str:
    """Join two wrapped-line fragments in reading order."""
    left = left.rstrip()
    right = right.lstrip()
    if not left:
        return right
    if not right:
        return left

    # Preserve an English soft hyphen only when it clearly splits a word.
    if (
        left.endswith("-")
        and len(left) >= 2
        and left[-2].isascii()
        and left[-2].isalpha()
        and right[0].islower()
    ):
        return left[:-1] + right
    if _is_ascii_word_char(left[-1]) and _is_ascii_word_char(right[0]):
        return left + " " + right
    return left + right


def join_texts(parts: list[str]) -> str:
    result = ""
    for part in parts:
        part = normalize_ocr_text(part)
        if part:
            result = join_fragments(result, part)
    return normalize_ocr_text(result)


def is_terminal_text(text: str) -> bool:
    return bool(TERMINAL_END_RE.search(text.rstrip()))


def is_cjk(ch: str) -> bool:
    return bool(_CJK_RE.match(ch))


def clean_xml_text(text: str) -> str:
    """Drop characters forbidden in XML 1.0."""
    return "".join(
        ch
        for ch in text
        if ch in "\t\n\r" or unicodedata.category(ch) != "Cc"
    )


def make_converter(config: str = "t2s"):
    """Create an OpenCC converter, validating the config against traversal."""
    import opencc

    allowed = {"t2s", "tw2s", "tw2sp", "hk2s"}
    if config not in allowed:
        raise ValueError(f"unsupported OpenCC config {config!r}; choose from {sorted(allowed)}")
    return opencc.OpenCC(config)


def convert_text(converter, text: str) -> str:
    if not text:
        return ""
    return converter.convert(text)


def _page_is_vertical(page: PageOCR) -> bool:
    vertical_chars = 0
    horizontal_chars = 0
    for line in page.lines:
        if line.height >= line.width * 1.35:
            vertical_chars += len(line.text)
        elif line.width >= line.height * 1.35:
            horizontal_chars += len(line.text)
    return vertical_chars > horizontal_chars


def _near_edge(line: OcrLine, page: PageOCR, vertical: bool) -> bool:
    w, h = page.width, page.height
    if vertical:
        return (
            line.center_x < 0.08 * w
            or line.center_x > 0.92 * w
            or line.center_y < 0.06 * h
            or line.center_y > 0.94 * h
        )
    return line.center_y < 0.09 * h or line.center_y > 0.91 * h


def _in_running_header_band(line: OcrLine, page: PageOCR, vertical: bool) -> bool:
    w, h = page.width, page.height
    if vertical:
        return (
            line.x1 < 0.12 * w
            or line.x0 > 0.88 * w
            or line.y1 < 0.10 * h
            or line.y0 > 0.90 * h
        )
    return line.y1 < 0.11 * h or line.y0 > 0.89 * h


def strip_page_artifacts(pages: list[PageOCR]) -> int:
    """Remove likely page numbers and repeated running headers/footers.

    Mutates the pages' line lists. Returns the number of removed lines.
    """
    removed = 0
    vertical_by_page = [_page_is_vertical(page) for page in pages]

    # 1) Obvious page numbers, only in the page margin.
    for page, vertical in zip(pages, vertical_by_page):
        kept: list[OcrLine] = []
        for line in page.lines:
            text = normalize_ocr_text(line.text)
            if not text:
                removed += 1
                continue
            if PAGE_NUMBER_RE.match(text) and _near_edge(line, page, vertical):
                removed += 1
                continue
            line.text = text
            kept.append(line)
        page.lines = kept

    # 2) Repeated running headers/footers. Only safe with 3+ pages.
    if len(pages) >= 3:
        page_sets: dict[str, set[int]] = defaultdict(set)
        for page, vertical in zip(pages, vertical_by_page):
            for line in page.lines:
                if len(line.text) > 40:
                    continue
                if _in_running_header_band(line, page, vertical):
                    page_sets[line.text].add(page.index)
        min_pages = max(2, math.ceil(len(pages) * 0.5))
        repeated = {text for text, idxs in page_sets.items() if len(idxs) >= min_pages}
        if repeated:
            for page, vertical in zip(pages, vertical_by_page):
                kept = []
                for line in page.lines:
                    if (
                        line.text in repeated
                        and len(line.text) <= 40
                        and _in_running_header_band(line, page, vertical)
                    ):
                        removed += 1
                        continue
                    kept.append(line)
                page.lines = kept
    return removed


def parse_page_spec(spec: str | None, total_pages: int) -> list[int]:
    """Parse a 1-based page range like ``1-3,7,10-`` into 0-based indices."""
    if total_pages <= 0:
        raise ValueError("PDF 没有页面")
    if not spec or spec.strip().lower() == "all":
        return list(range(total_pages))

    selected: set[int] = set()
    for raw_part in spec.split(","):
        part = raw_part.strip()
        if not part:
            continue
        if "-" in part:
            start_s, end_s = part.split("-", 1)
            start = int(start_s) if start_s.strip() else 1
            end = int(end_s) if end_s.strip() else total_pages
        else:
            start = end = int(part)
        if start < 1 or end < 1 or start > total_pages or end > total_pages:
            raise ValueError(f"页码范围 {part!r} 超出 1-{total_pages}")
        if end < start:
            raise ValueError(f"页码范围 {part!r} 起始页大于结束页")
        selected.update(range(start - 1, end))
    if not selected:
        raise ValueError("未选择任何页面")
    return sorted(selected)
