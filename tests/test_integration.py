from __future__ import annotations

import unicodedata
import xml.etree.ElementTree as ET
import zipfile

import pytest
from helpers import fonts_available, make_horizontal_pdf, make_vertical_pdf

from tc2sc.exporters import export_document, find_chromium
from tc2sc.pipeline import analyze_pdf

pytestmark = pytest.mark.skipif(
    not fonts_available(), reason="Noto Serif CJK fonts are required for scanned fixtures"
)


def _all_text(doc) -> str:
    return "\n".join(b.text for b in doc.blocks)


def test_horizontal_scanned_pdf_end_to_end(tmp_path):
    pdf_path = make_horizontal_pdf(tmp_path / "tw_scan.pdf")
    doc = analyze_pdf(
        pdf_path,
        workers=2,
        threads=2,
        dpi=200,
        progress=False,
    )

    assert doc.title == "台湾历史与文化"
    assert doc.subtitle == "从早期移民到现代社会"
    assert doc.language == "zh-CN"

    headings = [(b.level, b.text) for b in doc.blocks if b.type == "heading"]
    assert headings == [
        (1, "第一章 台湾的历史"),
        (2, "第一节 早期社会"),
        (1, "第二章 经济与社会"),
        (2, "第一节 产业转型"),
    ]
    paragraphs = [b.text for b in doc.blocks if b.type == "paragraph"]
    assert len(paragraphs) == 10
    assert paragraphs[0].startswith("台湾位于东亚与东南亚的交界")
    assert "海上贸易的重要据点" in paragraphs[0]
    assert paragraphs[1].startswith("十七世纪时，台湾成为国际贸易网络的一部分")
    assert "随着时代变迁" in _all_text(doc)
    assert "历史不是过去的遗迹" in _all_text(doc)

    text = _all_text(doc)
    for traditional in ("臺灣", "歷史", "社會", "經濟", "網路", "軟體", "隨着"):
        assert traditional not in text, traditional
    assert doc.stats["processed_pages"] == 2
    assert doc.stats["mean_ocr_score"] > 0.95

    out_dir = tmp_path / "out"
    outputs = export_document(doc, out_dir, "tw_scan", "epub,pdf,txt,md")
    assert set(outputs) == {"epub", "pdf", "txt", "md"}
    for path in outputs.values():
        assert path.is_file() and path.stat().st_size > 0

    txt = outputs["txt"].read_text(encoding="utf-8")
    assert "台湾历史与文化" in txt
    assert "第一章 台湾的历史" in txt
    assert "第一节 早期社会" in txt
    assert "臺灣" not in txt

    with zipfile.ZipFile(outputs["epub"]) as archive:
        assert archive.read("mimetype") == b"application/epub+zip"
        for name in archive.namelist():
            if name.endswith((".xhtml", ".opf", ".ncx", ".xml")):
                ET.fromstring(archive.read(name))
        chap1 = archive.read("EPUB/text/chap_001.xhtml").decode("utf-8")
        assert "<h1>第一章 台湾的历史</h1>" in chap1
        assert "<h2>第一节 早期社会</h2>" in chap1
        assert "台湾位于东亚与东南亚的交界" in chap1

    if find_chromium() is not None:
        from pypdf import PdfReader

        reader = PdfReader(str(outputs["pdf"]))
        assert len(reader.pages) >= 2
        outline_titles = [item.title for item in reader.outline if hasattr(item, "title")]
        assert "第一章 台湾的历史" in outline_titles
        assert "第二章 经济与社会" in outline_titles
        extracted = unicodedata.normalize(
            "NFKC", "\n".join((p.extract_text() or "") for p in reader.pages)
        ).replace("\n", "")
        assert "第一章 台湾的历史" in extracted
        assert "台湾位于东亚与东南亚的交界" in extracted


def test_vertical_scanned_pdf_end_to_end(tmp_path):
    pdf_path = make_vertical_pdf(tmp_path / "vertical_scan.pdf")
    doc = analyze_pdf(
        pdf_path,
        workers=1,
        threads=4,
        dpi=200,
        progress=False,
    )

    assert doc.title == "台湾历史与文化"
    assert doc.stats["selected_pages"] == [1]
    assert [b.type for b in doc.blocks] == ["paragraph", "paragraph"]

    first, second = (b.text for b in doc.blocks)
    assert first.startswith("台湾位于东亚与东南亚的交界")
    assert first.endswith("带来了各自的语言信仰。")
    assert second.startswith("十七世纪时台湾成为国际贸易网络的一部分")
    assert second.endswith("长期的互动与交流。")
    assert "臺灣" not in first + second
