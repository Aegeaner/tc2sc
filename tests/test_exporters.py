from __future__ import annotations

import unicodedata
import xml.etree.ElementTree as ET
import zipfile

import pytest

from tc2sc.exporters import (
    ExportError,
    export_document,
    export_epub,
    export_markdown,
    export_pdf,
    export_txt,
    find_chromium,
    normalize_formats,
    render_markdown,
    render_txt,
)
from tc2sc.models import Block, Document


def _sample_doc() -> Document:
    return Document(
        title="测试之书",
        subtitle="一个副标题",
        author="作者甲",
        blocks=[
            Block("heading", "第一章 开始", 1, [1]),
            Block("paragraph", "第一段正文，含 <特殊> & 符号。", 0, [1]),
            Block("heading", "第一节 小节", 2, [1]),
            Block("paragraph", "第二段正文。", 0, [1, 2]),
            Block("heading", "第二章 继续", 1, [2]),
            Block("paragraph", "第三段正文。", 0, [2]),
        ],
        stats={"processed_pages": 2},
    )


def test_normalize_formats_and_aliases():
    assert normalize_formats(None) == ["epub", "pdf", "txt"]
    assert normalize_formats("text,markdown,EPUB,pdf") == [
        "txt",
        "md",
        "epub",
        "pdf",
    ]
    with pytest.raises(ValueError):
        normalize_formats("docx")
    with pytest.raises(ValueError):
        normalize_formats("json")


def test_txt_and_markdown_exports(tmp_path):
    doc = _sample_doc()
    txt = export_txt(doc, tmp_path / "book.txt")
    text = txt.read_text(encoding="utf-8")
    assert text.startswith("测试之书\n")
    assert "一个副标题" in text
    assert "第一章 开始" in text
    assert "第一段正文，含 <特殊> & 符号。" in text
    assert render_txt(doc) == text

    md = export_markdown(doc, tmp_path / "book.md")
    markdown = md.read_text(encoding="utf-8")
    assert markdown.startswith("# 测试之书\n")
    assert "## 第一章 开始" in markdown
    assert "### 第一节 小节" in markdown
    assert render_markdown(doc) == markdown


def test_epub_is_valid_structured_epub3(tmp_path):
    doc = _sample_doc()
    out = export_epub(doc, tmp_path / "book.epub")
    with zipfile.ZipFile(out) as archive:
        names = archive.namelist()
        assert names[0] == "mimetype"
        assert archive.getinfo("mimetype").compress_type == zipfile.ZIP_STORED
        assert archive.read("mimetype") == b"application/epub+zip"

        for name in names:
            if name.endswith((".xhtml", ".opf", ".ncx", ".xml")):
                ET.fromstring(archive.read(name))

        container = ET.fromstring(archive.read("META-INF/container.xml"))
        ns = {"c": "urn:oasis:names:tc:opendocument:xmlns:container"}
        rootfile = container.find(".//c:rootfile", ns)
        assert rootfile is not None
        assert rootfile.attrib["full-path"] == "EPUB/content.opf"

        opf = archive.read("EPUB/content.opf").decode("utf-8")
        assert "<dc:title>测试之书</dc:title>" in opf
        assert "<dc:creator>作者甲</dc:creator>" in opf
        assert "<dc:language>zh-CN</dc:language>" in opf
        assert "dcterms:modified" in opf
        assert "nav.xhtml" in opf

        nav = archive.read("EPUB/nav.xhtml").decode("utf-8")
        assert 'epub:type="toc"' in nav
        assert "text/chap_001.xhtml" in nav
        assert "第二章 继续" in nav

        chap1 = archive.read("EPUB/text/chap_001.xhtml").decode("utf-8")
        chap2 = archive.read("EPUB/text/chap_002.xhtml").decode("utf-8")
        assert "<h1>第一章 开始</h1>" in chap1
        assert "<h2>第一节 小节</h2>" in chap1
        assert "&lt;特殊&gt; &amp; 符号" in chap1
        assert "第二段正文" in chap1
        assert "第三段正文" not in chap1
        assert "<h1>第二章 继续</h1>" in chap2
        assert "第三段正文" in chap2


def test_export_document_writes_text_formats(tmp_path):
    doc = _sample_doc()
    outputs = export_document(doc, tmp_path / "out", "book", "txt,md,epub")
    assert set(outputs) == {"txt", "md", "epub"}
    for path in outputs.values():
        assert path.is_file() and path.stat().st_size > 0


@pytest.mark.skipif(find_chromium() is None, reason="Chromium/Chrome not installed")
def test_pdf_export_has_text_and_bookmarks(tmp_path):
    from pypdf import PdfReader

    doc = _sample_doc()
    out = export_pdf(doc, tmp_path / "book.pdf")
    reader = PdfReader(str(out))
    assert len(reader.pages) >= 3
    outline = reader.outline
    titles = [item.title for item in outline if hasattr(item, "title")]
    assert titles[:3] == ["测试之书", "第一章 开始", "第二章 继续"]
    extracted = unicodedata.normalize(
        "NFKC", "\n".join((page.extract_text() or "") for page in reader.pages)
    )
    compact = extracted.replace("\n", "")
    assert "第一章 开始" in compact
    assert "第一段正文" in compact
    assert "第三段正文" in compact


def test_pdf_export_errors_clearly_without_browser(tmp_path):
    doc = _sample_doc()
    with pytest.raises(ExportError):
        export_pdf(doc, tmp_path / "book.pdf", chromium=str(tmp_path / "missing-browser"))
