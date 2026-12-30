"""Structure recovery from OCR line boxes.

Handles both modern horizontal text (including simple two-column pages) and
traditional vertical text (columns read top-to-bottom, right-to-left).
"""

from __future__ import annotations

import math
import re
import statistics
from collections.abc import Callable
from typing import Any

from .models import Block, Document, OcrLine, PageOCR
from .text import (
    LIST_START_RE,
    is_terminal_text,
    join_fragments,
    join_texts,
    normalize_ocr_text,
    strip_page_artifacts,
)

CHAPTER_RE = re.compile(
    r"^\s*第\s*[0-9０-９零〇一二三四五六七八九十百千兩两]+\s*[章篇部卷]"
)
SECTION_RE = re.compile(
    r"^\s*第\s*[0-9０-９零〇一二三四五六七八九十百千兩两]+\s*[節节]"
)
_NOT_HEADING_END_RE = re.compile(r"[。！？!?；;，,、：:]\s*$")


def _line_size(line: OcrLine, vertical: bool) -> float:
    return line.width if vertical else line.height


def _weighted_median(pairs: list[tuple[float, float]], default: float = 40.0) -> float:
    pairs = [(float(v), float(w)) for v, w in pairs if v > 0 and w > 0]
    if not pairs:
        return default
    pairs.sort(key=lambda p: p[0])
    total = sum(w for _, w in pairs)
    acc = 0.0
    for value, weight in pairs:
        acc += weight
        if acc >= total / 2.0:
            return value
    return pairs[-1][0]


def _vertical_hint(lines: list[OcrLine]) -> bool:
    vertical_chars = 0
    horizontal_chars = 0
    for line in lines:
        if line.height >= line.width * 1.35:
            vertical_chars += len(line.text)
        elif line.width >= line.height * 1.35:
            horizontal_chars += len(line.text)
    return vertical_chars > horizontal_chars


def _structured_heading_text(text: str) -> bool:
    return bool(CHAPTER_RE.match(text) or SECTION_RE.match(text))


_HEADING_NUMBER_RE = re.compile(
    r"^(第\s*[0-9０-９零〇一二三四五六七八九十百千兩两]+\s*[章篇部卷節节])\s*(.+)$"
)


def _format_heading_text(text: str) -> str:
    """Restore a readable space after 第X章/第X节, which OCR often drops."""
    t = text.strip()
    match = _HEADING_NUMBER_RE.match(t)
    if match:
        return f"{match.group(1)} {match.group(2).strip()}"
    return t


def _heading_level(text: str, size_ratio: float) -> int:
    """Return 0 for body text, 1..3 for heading levels."""
    t = text.strip()
    if not t or len(t) > 48:
        return 0
    if CHAPTER_RE.match(t) and len(t) <= 32:
        return 1
    if SECTION_RE.match(t) and len(t) <= 32:
        return 2
    if size_ratio >= 1.52:
        return 1
    if size_ratio >= 1.26:
        return 2
    if (
        size_ratio >= 1.11
        and len(t) <= 24
        and not _NOT_HEADING_END_RE.search(t)
    ):
        return 3
    return 0


def _estimate_body_size(pages: list[PageOCR]) -> float:
    pairs: list[tuple[float, float]] = []
    for page in pages:
        vertical = page.orientation == "vertical"
        for line in page.lines:
            if not line.text:
                continue
            size = _line_size(line, vertical)
            if size > 0:
                pairs.append((size, max(1, len(line.text))))
    return _weighted_median(pairs, default=40.0)


def _extract_front_matter(
    page: PageOCR,
    lines: list[OcrLine],
    body_size: float,
    vertical: bool,
) -> tuple[str | None, str | None, list[OcrLine]]:
    """Detect a book title/subtitle on the first text page and remove them."""
    if not lines:
        return None, None, lines

    title_line: OcrLine | None = None
    remaining = list(lines)

    if not vertical:
        candidates = []
        for line in lines:
            ratio = line.height / body_size
            if (
                len(line.text) <= 32
                and ratio >= 1.55
                and not _structured_heading_text(line.text)
                and line.center_y < page.height * 0.50
                and abs(line.center_x - page.width / 2.0) <= page.width * 0.18
            ):
                candidates.append(line)
        if candidates:
            title_line = max(candidates, key=lambda l: (l.height, -l.y0))
    else:
        candidates = []
        for line in lines:
            ratio = line.width / body_size
            if (
                len(line.text) <= 32
                and ratio >= 1.42
                and not _structured_heading_text(line.text)
                and line.center_y < page.height * 0.38
                and line.center_x > page.width * 0.50
            ):
                candidates.append(line)
        if not candidates:
            # Mixed layout: a centered horizontal title on an otherwise vertical page.
            for line in lines:
                ratio = line.height / body_size
                if (
                    len(line.text) <= 32
                    and ratio >= 1.55
                    and not _structured_heading_text(line.text)
                    and line.center_y < page.height * 0.40
                    and abs(line.center_x - page.width / 2.0) <= page.width * 0.18
                ):
                    candidates.append(line)
        if candidates:
            title_line = max(candidates, key=lambda l: (_line_size(l, _is_tall(l)), -l.y0))

    if title_line is None:
        return None, None, lines

    remaining = [l for l in remaining if l is not title_line]
    title = normalize_ocr_text(title_line.text)
    title_size = _line_size(title_line, title_line.height > title_line.width * 1.2)

    subtitle_line: OcrLine | None = None
    if vertical:
        # Vertical subtitle: the next larger column immediately to the left.
        candidates = []
        for line in remaining:
            ratio = line.width / body_size
            if (
                line.center_x < title_line.center_x - body_size * 0.4
                and line.center_x > page.width * 0.25
                and line.center_y < page.height * 0.38
                and 1.10 <= ratio < title_size / body_size
                and len(line.text) <= 40
                and not _structured_heading_text(line.text)
                and not _NOT_HEADING_END_RE.search(line.text)
                and line.width < title_line.width * 0.98
            ):
                candidates.append(line)
        if candidates:
            subtitle_line = max(candidates, key=lambda l: l.center_x)
        if subtitle_line is None:
            candidates = [
                l
                for l in remaining
                if l.height >= l.width
                and 1.10 <= l.height / body_size < title_size / body_size
                and len(l.text) <= 40
                and l.center_y < page.height * 0.35
                and abs(l.center_x - page.width / 2.0) <= page.width * 0.20
                and not _structured_heading_text(l.text)
                and not _NOT_HEADING_END_RE.search(l.text)
            ]
            if candidates:
                subtitle_line = min(candidates, key=lambda l: l.y0)
    else:
        candidates = []
        for line in remaining:
            size = line.height
            ratio = size / body_size
            below_title = (
                line.y0 >= title_line.y1 - body_size * 0.25
                and line.y0 <= title_line.y1 + page.height * 0.25
            )
            if (
                below_title
                and 1.10 <= ratio < title_size / body_size
                and size < title_line.height * 0.98
                and len(line.text) <= 40
                and abs(line.center_x - page.width / 2.0) <= page.width * 0.20
                and not _structured_heading_text(line.text)
                and not _NOT_HEADING_END_RE.search(line.text)
            ):
                candidates.append(line)
        if candidates:
            subtitle_line = min(candidates, key=lambda l: l.y0)

    subtitle = None
    if subtitle_line is not None:
        subtitle = normalize_ocr_text(subtitle_line.text)
        remaining = [l for l in remaining if l is not subtitle_line]

    return title, subtitle, remaining


def _is_tall(line: OcrLine) -> bool:
    return line.height > line.width * 1.2


def _interval_gaps(
    intervals: list[tuple[float, float]], tol: float
) -> list[tuple[float, float]]:
    if len(intervals) < 2:
        return []
    intervals = sorted(intervals)
    merged: list[list[float]] = []
    for start, end in intervals:
        if not merged or start > merged[-1][1] + tol:
            merged.append([start, end])
        else:
            merged[-1][1] = max(merged[-1][1], end)
    return [
        (merged[i + 1][0] - merged[i][1], (merged[i][1] + merged[i + 1][0]) / 2.0)
        for i in range(len(merged) - 1)
    ]


def _xy_cut_regions(lines: list[OcrLine], body_size: float) -> list[list[OcrLine]]:
    """Recursive XY-cut: columns first (left-to-right), then horizontal bands."""
    if not lines:
        return []

    def recurse(group: list[OcrLine]) -> list[list[OcrLine]]:
        if len(group) <= 1:
            return [group] if group else []

        # Vertical gutters take priority so two-column bodies are read column-wise.
        x_gaps = _interval_gaps(
            [(l.x0, l.x1) for l in group], tol=body_size * 0.35
        )
        for gap, split in sorted(x_gaps, reverse=True):
            if gap < body_size * 1.15:
                break
            left = [l for l in group if l.x1 <= split + 1e-6]
            right = [l for l in group if l.x0 >= split - 1e-6]
            if left and right and len(left) + len(right) == len(group):
                return recurse(left) + recurse(right)

        y_gaps = _interval_gaps(
            [(l.y0, l.y1) for l in group], tol=body_size * 0.25
        )
        for gap, split in sorted(y_gaps, reverse=True):
            if gap < body_size * 0.95:
                break
            top = [l for l in group if l.y1 <= split + 1e-6]
            bottom = [l for l in group if l.y0 >= split - 1e-6]
            if top and bottom and len(top) + len(bottom) == len(group):
                return recurse(top) + recurse(bottom)

        return [sorted(group, key=lambda l: (l.y0, l.x0))]

    return recurse(list(lines))


def _horizontal_region_blocks(
    lines: list[OcrLine], body_size: float, page_no: int
) -> list[Block]:
    if not lines:
        return []
    lines = sorted(lines, key=lambda l: (l.y0, l.x0))
    left_margin = min(l.x0 for l in lines)
    right_values = sorted(l.x1 for l in lines)
    right_margin = right_values[max(0, math.ceil(len(right_values) * 0.9) - 1)]

    blocks: list[Block] = []
    current: list[OcrLine] = []

    def flush() -> None:
        nonlocal current
        if not current:
            return
        text = join_texts([l.text for l in current])
        if text:
            blocks.append(Block("paragraph", text, 0, [page_no]))
        current = []

    prev: OcrLine | None = None
    for line in lines:
        ratio = line.height / body_size
        level = _heading_level(line.text, ratio)
        if level:
            flush()
            text = normalize_ocr_text(line.text)
            if text:
                blocks.append(Block("heading", text, level, [page_no]))
            prev = line
            continue

        if current and prev is not None:
            gap = line.y0 - prev.y1
            indented = line.x0 - left_margin >= body_size * 0.75
            prev_short = prev.x1 < right_margin - body_size * 1.5
            prev_terminal = is_terminal_text(prev.text)
            starts_list = bool(LIST_START_RE.match(line.text))
            new_paragraph = (
                gap > body_size * 0.72
                or indented
                or (prev_short and prev_terminal)
                or starts_list
            )
            if new_paragraph:
                flush()

        current.append(line)
        prev = line

    flush()
    return blocks


def _cluster_vertical_columns(
    lines: list[OcrLine], body_size: float
) -> list[list[OcrLine]]:
    groups: list[dict[str, Any]] = []
    threshold = max(body_size * 0.65, 8.0)
    for line in sorted(lines, key=lambda l: (l.center_x, l.y0)):
        target = None
        for group in reversed(groups):
            if abs(line.center_x - group["cx"]) <= threshold:
                target = group
                break
        if target is None:
            groups.append(
                {
                    "cx": line.center_x,
                    "sum_cx": line.center_x,
                    "count": 1,
                    "lines": [line],
                }
            )
        else:
            target["lines"].append(line)
            target["sum_cx"] += line.center_x
            target["count"] += 1
            target["cx"] = target["sum_cx"] / target["count"]
    groups.sort(key=lambda g: g["cx"], reverse=True)
    return [g["lines"] for g in groups]


def _vertical_units(column: list[OcrLine], body_size: float) -> list[dict[str, Any]]:
    units: list[dict[str, Any]] = []
    ordered = sorted(column, key=lambda l: (l.y0, l.x0))
    current: dict[str, Any] | None = None
    for line in ordered:
        size = line.width
        can_merge = (
            current is not None
            and abs(size - current["size"]) <= max(body_size * 0.14, 2.0)
            and line.y0 - current["bottom"] <= body_size * 0.80
        )
        if can_merge and current is not None:
            current["lines"].append(line)
            current["bottom"] = max(current["bottom"], line.y1)
            widths = sorted(l.width for l in current["lines"])
            current["size"] = widths[len(widths) // 2]
        else:
            current = {
                "lines": [line],
                "size": size,
                "top": line.y0,
                "bottom": line.y1,
            }
            units.append(current)
    result = []
    for unit in units:
        text = join_texts([l.text for l in unit["lines"]])
        if not text:
            continue
        result.append(
            {
                "text": text,
                "size": unit["size"],
                "top": unit["top"],
                "bottom": unit["bottom"],
            }
        )
    return result


def _vertical_content_blocks(
    lines: list[OcrLine], body_size: float, page_no: int
) -> list[Block]:
    columns = _cluster_vertical_columns(lines, body_size)
    units: list[dict[str, Any]] = []
    for column in columns:
        units.extend(_vertical_units(column, body_size))
    if not units:
        return []

    for unit in units:
        unit["level"] = _heading_level(unit["text"], unit["size"] / body_size)

    body_units = [u for u in units if u["level"] == 0]
    body_top = min((u["top"] for u in body_units), default=0.0)
    long_bottoms = [
        u["bottom"]
        for u in body_units
        if u["bottom"] - u["top"] > body_size * 2.5
    ]
    if long_bottoms:
        typical_bottom = statistics.median(long_bottoms)
    elif body_units:
        typical_bottom = statistics.median([u["bottom"] for u in body_units])
    else:
        typical_bottom = 0.0

    blocks: list[Block] = []
    current: list[str] = []
    prev: dict[str, Any] | None = None

    def flush() -> None:
        nonlocal current
        if not current:
            return
        text = join_texts(current)
        if text:
            blocks.append(Block("paragraph", text, 0, [page_no]))
        current = []

    for unit in units:
        level = unit["level"]
        if level:
            flush()
            if unit["text"]:
                blocks.append(Block("heading", unit["text"], level, [page_no]))
            prev = unit
            continue

        if current and prev is not None:
            indented = unit["top"] > body_top + body_size * 0.85
            prev_short = prev["bottom"] < typical_bottom - body_size * 1.20
            starts_list = bool(LIST_START_RE.match(unit["text"]))
            if indented or (prev_short and is_terminal_text(prev["text"])) or starts_list:
                flush()

        current.append(unit["text"])
        prev = unit

    flush()
    return blocks


def _vertical_page_blocks(
    lines: list[OcrLine], body_size: float, page: PageOCR
) -> list[Block]:
    page_no = page.index + 1
    vertical_lines = [l for l in lines if l.height > l.width * 1.15]
    horizontal_lines = [l for l in lines if l.height <= l.width * 1.15]
    if not vertical_lines:
        return _horizontal_page_blocks(lines, body_size, page)

    vertical_blocks = _vertical_content_blocks(vertical_lines, body_size, page_no)
    if not horizontal_lines:
        return vertical_blocks

    min_top = min(l.y0 for l in vertical_lines)
    max_bottom = max(l.y1 for l in vertical_lines)
    top_lines = [l for l in horizontal_lines if l.y1 <= min_top + body_size * 1.5]
    bottom_lines = [
        l
        for l in horizontal_lines
        if l.y0 >= max_bottom - body_size * 1.5 and l not in top_lines
    ]
    middle_lines = [l for l in horizontal_lines if l not in top_lines and l not in bottom_lines]

    blocks: list[Block] = []
    if top_lines:
        blocks.extend(_horizontal_page_blocks(top_lines, body_size, page))
    blocks.extend(vertical_blocks)
    if bottom_lines:
        blocks.extend(_horizontal_page_blocks(bottom_lines, body_size, page))
    if middle_lines:
        blocks.extend(_horizontal_page_blocks(middle_lines, body_size, page))
    return blocks


def _horizontal_page_blocks(
    lines: list[OcrLine], body_size: float, page: PageOCR
) -> list[Block]:
    page_no = page.index + 1
    blocks: list[Block] = []
    for region in _xy_cut_regions(lines, body_size):
        blocks.extend(_horizontal_region_blocks(region, body_size, page_no))
    return blocks


def _merge_continued_paragraphs(blocks: list[Block]) -> list[Block]:
    """Merge paragraphs that clearly continue (column/page flow)."""
    if not blocks:
        return []
    result = [blocks[0]]
    for block in blocks[1:]:
        prev = result[-1]
        contiguous = False
        if prev.pages and block.pages:
            contiguous = block.pages[0] == prev.pages[-1] or block.pages[0] == prev.pages[-1] + 1
        if (
            prev.type == "paragraph"
            and block.type == "paragraph"
            and contiguous
            and not is_terminal_text(prev.text)
            and not LIST_START_RE.match(block.text)
        ):
            prev.text = normalize_ocr_text(join_fragments(prev.text, block.text))
            prev.pages = sorted(set(prev.pages + block.pages))
        else:
            result.append(block)
    return result


def layout_pages(
    pages: list[PageOCR],
) -> tuple[str | None, str | None, list[Block]]:
    """Recover reading order, headings, paragraphs, title and subtitle."""
    strip_page_artifacts(pages)

    for page in pages:
        page.orientation = "vertical" if _vertical_hint(page.lines) else "horizontal"

    body_size = _estimate_body_size(pages)
    first_text_index = next((i for i, p in enumerate(pages) if p.lines), None)

    title: str | None = None
    subtitle: str | None = None
    all_blocks: list[Block] = []

    for i, page in enumerate(pages):
        lines = list(page.lines)
        if not lines:
            continue
        if i == first_text_index:
            title, subtitle, lines = _extract_front_matter(
                page, lines, body_size, page.orientation == "vertical"
            )
        if not lines:
            continue
        if page.orientation == "vertical":
            blocks = _vertical_page_blocks(lines, body_size, page)
        else:
            blocks = _horizontal_page_blocks(lines, body_size, page)
        all_blocks.extend(blocks)

    all_blocks = _merge_continued_paragraphs(all_blocks)
    return title, subtitle, all_blocks


def build_document(
    pages: list[PageOCR],
    converter: Callable[[str], str],
    *,
    title_override: str | None = None,
    author_override: str | None = None,
    metadata: dict[str, Any] | None = None,
    fallback_title: str = "未命名文档",
) -> Document:
    """Run layout, convert every text to Simplified Chinese, and build a Document."""
    metadata = metadata or {}

    raw_title, raw_subtitle, raw_blocks = layout_pages(pages)

    def convert(text: str | None) -> str:
        if not text:
            return ""
        return normalize_ocr_text(converter(normalize_ocr_text(text)))

    blocks: list[Block] = []
    for block in raw_blocks:
        text = convert(block.text)
        if text:
            if block.type == "heading":
                text = _format_heading_text(text)
            blocks.append(Block(block.type, text, block.level, list(block.pages)))

    converted_title = convert(raw_title)
    converted_subtitle = convert(raw_subtitle) or None

    pdf_title = str(metadata.get("Title") or "").strip()
    pdf_author = str(metadata.get("Author") or "").strip()

    title = (
        (title_override or "").strip()
        or converted_title
        or pdf_title
        or fallback_title
        or "未命名文档"
    )
    author = (author_override or "").strip() or pdf_author or None

    total_weight = sum(len(l.text) for p in pages for l in p.lines)
    weighted_score = (
        sum(l.score * len(l.text) for p in pages for l in p.lines) / total_weight
        if total_weight
        else 0.0
    )
    stats: dict[str, Any] = {
        "processed_pages": len(pages),
        "selected_pages": [page.index + 1 for page in pages],
        "mean_ocr_score": round(weighted_score, 4),
    }

    return Document(
        title=title,
        subtitle=converted_subtitle,
        author=author,
        language="zh-CN",
        blocks=blocks,
        stats=stats,
    )
