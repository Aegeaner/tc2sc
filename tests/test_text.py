from __future__ import annotations

import pytest

from tc2sc.models import OcrLine, PageOCR
from tc2sc.text import (
    convert_text,
    join_fragments,
    make_converter,
    normalize_ocr_text,
    parse_page_spec,
    strip_page_artifacts,
)


def test_normalize_ocr_text_cleans_cjk_spaces_but_keeps_latin_words():
    raw = "臺 灣 的 Python 語 言 ， 很 好 用 。\u200b"
    assert normalize_ocr_text(raw) == "臺灣的 Python 語言，很好用。"
    assert normalize_ocr_text("  hello   world  ") == "hello world"


def test_join_fragments_handles_cjk_and_latin_line_breaks():
    assert join_fragments("臺灣位於", "東亞") == "臺灣位於東亞"
    assert join_fragments("hello", "world") == "hello world"
    assert join_fragments("inter-", "national") == "international"
    assert join_fragments("第一行，", "第二行。") == "第一行，第二行。"


def test_opencc_configs_and_validation():
    tw2s = make_converter("tw2s")
    assert convert_text(tw2s, "隨著時代變遷，臺灣的語言。") == "随着时代变迁，台湾的语言。"
    tw2sp = make_converter("tw2sp")
    assert "软件" in convert_text(tw2sp, "臺灣的軟體與網路資訊")
    with pytest.raises(ValueError):
        make_converter("../evil")


def test_parse_page_spec():
    assert parse_page_spec(None, 5) == [0, 1, 2, 3, 4]
    assert parse_page_spec("1-3,5", 5) == [0, 1, 2, 4]
    assert parse_page_spec("3-", 5) == [2, 3, 4]
    with pytest.raises(ValueError):
        parse_page_spec("0-2", 5)
    with pytest.raises(ValueError):
        parse_page_spec("4-2", 5)
    with pytest.raises(ValueError):
        parse_page_spec("6", 5)


def test_strip_page_numbers_and_repeated_running_headers():
    pages = []
    for i in range(3):
        lines = [
            OcrLine("臺灣史綱", 0.99, (100, 20, 360, 70), page=i),
            OcrLine(f"這是第{i + 1}頁的正文內容。", 0.99, (100, 500, 900, 550), page=i),
            OcrLine(str(i + 1), 0.99, (280, 950, 320, 990), page=i),
        ]
        pages.append(PageOCR(index=i, width=1000, height=1000, lines=lines))

    removed = strip_page_artifacts(pages)
    assert removed == 6
    for i, page in enumerate(pages):
        assert [line.text for line in page.lines] == [f"這是第{i + 1}頁的正文內容。"]


def test_strip_artifacts_keeps_numbers_inside_body():
    pages = [
        PageOCR(
            index=0,
            width=1000,
            height=1000,
            lines=[OcrLine("2024", 0.99, (400, 480, 600, 520), page=0)],
        )
    ]
    assert strip_page_artifacts(pages) == 0
    assert pages[0].lines[0].text == "2024"
