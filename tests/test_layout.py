from __future__ import annotations

from tc2sc.layout import build_document
from tc2sc.models import OcrLine, PageOCR
from tc2sc.text import make_converter


def _line(text: str, x0: float, y0: float, x1: float, y1: float, page: int = 0) -> OcrLine:
    return OcrLine(text=text, score=0.99, box=(x0, y0, x1, y1), page=page)


def _doc(pages: list[PageOCR]):
    return build_document(
        pages,
        make_converter("tw2s").convert,
        fallback_title="fallback",
    )


def test_horizontal_title_headings_paragraphs_and_indent():
    lines = [
        _line("臺灣歷史", 250, 70, 750, 140),  # centered title
        _line("導論", 330, 170, 670, 210),  # centered subtitle
        _line("第一章 臺灣歷史", 100, 270, 520, 310),  # larger chapter heading
        _line("這是第一段的第一行，", 100, 400, 900, 430),
        _line("接著是第二行。", 100, 442, 420, 472),
        _line("這是第二段，", 160, 530, 900, 560),  # first-line indent
        _line("而且換行了。", 100, 572, 400, 602),
    ]
    page = PageOCR(index=0, width=1000, height=1400, lines=lines)
    doc = _doc([page])

    assert doc.title == "台湾历史"
    assert doc.subtitle == "导论"
    assert doc.blocks[0].type == "heading"
    assert doc.blocks[0].level == 1
    assert doc.blocks[0].text == "第一章 台湾历史"
    paragraphs = [b.text for b in doc.blocks if b.type == "paragraph"]
    assert paragraphs == ["这是第一段的第一行，接着是第二行。", "这是第二段，而且换行了。"]


def test_two_column_reading_order_left_column_first():
    lines = [
        _line("左欄第一行文字", 80, 200, 460, 230),
        _line("左欄第二行文字。", 80, 242, 440, 272),
        _line("右欄第一行文字", 560, 200, 940, 230),
        _line("右欄第二行文字。", 560, 242, 920, 272),
    ]
    page = PageOCR(index=0, width=1000, height=1400, lines=lines)
    doc = _doc([page])
    paragraphs = [b.text for b in doc.blocks if b.type == "paragraph"]
    assert paragraphs == ["左栏第一行文字左栏第二行文字。", "右栏第一行文字右栏第二行文字。"]


def test_vertical_columns_read_right_to_left_and_split_indented_paragraph():
    lines = [
        _line("臺灣史", 860, 80, 910, 400),  # title, rightmost and larger
        _line("第一段第一列", 780, 160, 810, 500),
        _line("第一段第二列。", 700, 160, 730, 400),
        _line("第二段第一列", 620, 220, 650, 500),  # top-indented new paragraph
        _line("第二段第二列。", 540, 160, 570, 450),
    ]
    page = PageOCR(index=0, width=1000, height=1400, lines=lines)
    doc = _doc([page])

    assert doc.title == "台湾史"
    assert doc.blocks and all(b.type == "paragraph" for b in doc.blocks)
    assert [b.text for b in doc.blocks] == [
        "第一段第一列第一段第二列。",
        "第二段第一列第二段第二列。",
    ]
