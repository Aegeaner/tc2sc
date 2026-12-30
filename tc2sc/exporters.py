"""Exporters: structured EPUB 3, print-ready PDF, TXT and Markdown."""

from __future__ import annotations

import hashlib
import html
import os
import shutil
import subprocess
import tempfile
import uuid
import zipfile
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path

from .models import Document
from .text import clean_xml_text

FORMATS = ("epub", "pdf", "txt", "md")
DEFAULT_FORMATS = ("epub", "pdf", "txt")
_FORMAT_ALIASES = {
    "epub": "epub",
    "pdf": "pdf",
    "txt": "txt",
    "text": "txt",
    "md": "md",
    "markdown": "md",
}


class ExportError(RuntimeError):
    """Raised when an output format cannot be generated."""


def normalize_formats(formats: str | Iterable[str] | None) -> list[str]:
    if formats is None:
        return list(DEFAULT_FORMATS)
    if isinstance(formats, str):
        raw_items = formats.replace(";", ",").split(",")
    else:
        raw_items = list(formats)
    result: list[str] = []
    for raw in raw_items:
        item = str(raw).strip().lower()
        if not item:
            continue
        if item not in _FORMAT_ALIASES:
            raise ValueError(
                f"不支持的输出格式 {raw!r}；可选：{', '.join(FORMATS)}"
            )
        norm = _FORMAT_ALIASES[item]
        if norm not in result:
            result.append(norm)
    if not result:
        raise ValueError("至少需要一个输出格式")
    return result


def _clean(text: str) -> str:
    return clean_xml_text(text or "")


def _esc(text: str) -> str:
    return html.escape(_clean(text), quote=False)


def _attr(text: str) -> str:
    return html.escape(_clean(text), quote=True)


def _chapter_html_blocks(chapter) -> list[str]:
    """Render blocks to HTML, normalising chapter-relative heading levels."""
    shift = 1 if chapter.split_level == 2 else 0
    parts: list[str] = []
    for index, block in enumerate(chapter.blocks):
        if block.type == "heading":
            if index == 0 and chapter.split_level in (1, 2):
                level = 1
            else:
                level = min(3, max(1, block.level - shift))
            parts.append(f"<h{level}>{_esc(block.text)}</h{level}>")
        elif block.text.strip():
            parts.append(f"<p>{_esc(block.text)}</p>")
    return parts


# --------------------------------------------------------------------------- #
# TXT / Markdown
# --------------------------------------------------------------------------- #


def render_txt(doc: Document) -> str:
    title = doc.title.strip() or "未命名文档"
    width = sum(2 if ord(ch) > 127 else 1 for ch in title)
    lines: list[str] = [title, "=" * max(8, min(40, width))]
    if doc.subtitle:
        lines.append(doc.subtitle)
    if doc.author:
        lines.append(doc.author)
    for block in doc.blocks:
        if not block.text.strip():
            continue
        lines.append("")
        lines.append(block.text.strip())
    return "\n".join(lines).rstrip() + "\n"


def export_txt(doc: Document, path: str | Path) -> Path:
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render_txt(doc), encoding="utf-8")
    return out


def render_markdown(doc: Document) -> str:
    title = doc.title.strip() or "未命名文档"
    lines: list[str] = [f"# {title}"]
    if doc.subtitle:
        lines.extend(["", f"*{doc.subtitle}*"])
    if doc.author:
        lines.extend(["", doc.author])
    for block in doc.blocks:
        if not block.text.strip():
            continue
        lines.append("")
        if block.type == "heading":
            level = min(6, max(2, block.level + 1))
            lines.append(f"{'#' * level} {block.text.strip()}")
        else:
            lines.append(block.text.strip())
    return "\n".join(lines).rstrip() + "\n"


def export_markdown(doc: Document, path: str | Path) -> Path:
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render_markdown(doc), encoding="utf-8")
    return out


# --------------------------------------------------------------------------- #
# EPUB 3
# --------------------------------------------------------------------------- #

EPUB_CSS = """@charset "UTF-8";
html { font-size: 100%; }
body {
  margin: 0.6em 0.8em;
  line-height: 1.8;
  font-family: "Noto Serif CJK SC", "Source Han Serif SC", "Songti SC", "SimSun", serif;
  text-align: justify;
}
p { margin: 0 0 0.55em; text-indent: 2em; orphans: 2; widows: 2; }
h1, h2, h3 { line-height: 1.4; font-weight: 700; text-align: left; page-break-after: avoid; }
h1 { font-size: 1.65em; margin: 1.2em 0 0.8em; }
h2 { font-size: 1.3em; margin: 1.1em 0 0.6em; }
h3 { font-size: 1.12em; margin: 1em 0 0.5em; }
.title-page { text-align: center; margin-top: 28%; }
.title-page .book-title {
  text-align: center; font-size: 2.2em; line-height: 1.45; margin: 0 0 1em;
  letter-spacing: 0.08em; text-indent: 0;
}
.title-page .subtitle { text-align: center; text-indent: 0; font-size: 1.2em; color: #555; margin: 0 0 2.2em; }
.title-page .author { text-align: center; text-indent: 0; font-size: 1em; color: #444; }
nav ol { list-style: none; padding-left: 0; }
nav li { margin: 0.35em 0; }
nav a { text-decoration: none; }
"""


def _epub_xhtml(title: str, body: str, *, css_href: str = "../styles/book.css", body_class: str = "") -> str:
    class_attr = f' class="{_attr(body_class)}"' if body_class else ""
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<!DOCTYPE html>\n"
        '<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="zh-CN" lang="zh-CN">\n'
        "<head>\n"
        '  <meta charset="utf-8"/>\n'
        f"  <title>{_esc(title)}</title>\n"
        f'  <link rel="stylesheet" type="text/css" href="{_attr(css_href)}"/>\n'
        "</head>\n"
        f"<body{class_attr}>\n{body}\n</body>\n"
        "</html>\n"
    )


def _title_page_html(doc: Document) -> str:
    parts = [f'<h1 class="book-title">{_esc(doc.title)}</h1>']
    if doc.subtitle:
        parts.append(f'<p class="subtitle">{_esc(doc.subtitle)}</p>')
    if doc.author:
        parts.append(f'<p class="author">{_esc(doc.author)}</p>')
    return "\n".join(parts)


def _epub_identifier(doc: Document) -> str:
    digest = hashlib.sha256(
        (doc.title + "\n" + "\n".join(b.text for b in doc.blocks)).encode("utf-8")
    ).hexdigest()[:24]
    return f"urn:uuid:{uuid.uuid5(uuid.NAMESPACE_URL, 'tc2sc:' + digest)}"


def export_epub(doc: Document, path: str | Path) -> Path:
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)

    chapters = doc.chapters()
    identifier = _epub_identifier(doc)
    modified = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    title_xhtml = _epub_xhtml(
        doc.title,
        _title_page_html(doc),
        css_href="../styles/book.css",
        body_class="title-page",
    )

    chapter_files: list[tuple[str, str, str]] = []  # (filename, label, xhtml)
    for idx, chapter in enumerate(chapters, start=1):
        filename = f"chap_{idx:03d}.xhtml"
        parts = _chapter_html_blocks(chapter)
        body = "\n".join(parts) if parts else f"<p>{_esc(chapter.label)}</p>"
        xhtml = _epub_xhtml(
            f"{chapter.label} - {doc.title}", body, css_href="../styles/book.css"
        )
        chapter_files.append((filename, chapter.label, xhtml))

    nav_items = ['<li><a href="text/title.xhtml">书名页</a></li>']
    for filename, label, _ in chapter_files:
        nav_items.append(f'<li><a href="text/{filename}">{_esc(label)}</a></li>')
    nav_body = (
        '<nav epub:type="toc" id="toc">\n<h1>目录</h1>\n<ol>\n'
        + "\n".join(nav_items)
        + "\n</ol>\n</nav>"
    )
    nav_xhtml = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<!DOCTYPE html>\n"
        '<html xmlns="http://www.w3.org/1999/xhtml" '
        'xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="zh-CN" lang="zh-CN">\n'
        "<head>\n"
        '  <meta charset="utf-8"/>\n'
        f"  <title>目录 - {_esc(doc.title)}</title>\n"
        '  <link rel="stylesheet" type="text/css" href="styles/book.css"/>\n'
        "</head>\n"
        f"<body>\n{nav_body}\n</body>\n"
        "</html>\n"
    )

    nav_points = [
        (
            '<navPoint id="nav-1" playOrder="1"><navLabel><text>书名页</text></navLabel>'
            '<content src="text/title.xhtml"/></navPoint>'
        )
    ]
    for idx, (filename, label, _) in enumerate(chapter_files, start=2):
        nav_points.append(
            f'<navPoint id="nav-{idx}" playOrder="{idx}">'
            f"<navLabel><text>{_esc(label)}</text></navLabel>"
            f'<content src="text/{filename}"/></navPoint>'
        )
    ncx = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">\n'
        "<head>\n"
        f'  <meta name="dtb:uid" content="{_attr(identifier)}"/>\n'
        '  <meta name="dtb:depth" content="1"/>\n'
        '  <meta name="dtb:totalPageCount" content="0"/>\n'
        '  <meta name="dtb:maxPageNumber" content="0"/>\n'
        "</head>\n"
        f"<docTitle><text>{_esc(doc.title)}</text></docTitle>\n"
        "<navMap>\n" + "\n".join(nav_points) + "\n</navMap>\n</ncx>\n"
    )

    manifest_items = [
        '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>',
        '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>',
        '<item id="css" href="styles/book.css" media-type="text/css"/>',
        '<item id="titlepage" href="text/title.xhtml" media-type="application/xhtml+xml"/>',
    ]
    spine_items = ['<itemref idref="titlepage"/>']
    for idx, (filename, _, _) in enumerate(chapter_files, start=1):
        manifest_items.append(
            f'<item id="chap{idx}" href="text/{filename}" media-type="application/xhtml+xml"/>'
        )
        spine_items.append(f'<itemref idref="chap{idx}"/>')

    creator = (
        f"\n  <dc:creator>{_esc(doc.author)}</dc:creator>" if doc.author else ""
    )
    opf = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" '
        'unique-identifier="book-id" xml:lang="zh-CN">\n'
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">\n'
        f'  <dc:identifier id="book-id">{_attr(identifier)}</dc:identifier>\n'
        f"  <dc:title>{_esc(doc.title)}</dc:title>\n"
        "  <dc:language>zh-CN</dc:language>\n"
        f"{creator}"
        f'  <meta property="dcterms:modified">{modified}</meta>\n'
        "</metadata>\n"
        "<manifest>\n" + "\n".join("  " + s for s in manifest_items) + "\n</manifest>\n"
        '<spine toc="ncx">\n' + "\n".join("  " + s for s in spine_items) + "\n</spine>\n"
        "</package>\n"
    )

    container = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">\n'
        "  <rootfiles>\n"
        '    <rootfile full-path="EPUB/content.opf" media-type="application/oebps-package+xml"/>\n'
        "  </rootfiles>\n"
        "</container>\n"
    )

    entries: list[tuple[str, bytes, int]] = [
        ("mimetype", b"application/epub+zip", zipfile.ZIP_STORED),
        ("META-INF/container.xml", container.encode("utf-8"), zipfile.ZIP_DEFLATED),
        ("EPUB/content.opf", opf.encode("utf-8"), zipfile.ZIP_DEFLATED),
        ("EPUB/nav.xhtml", nav_xhtml.encode("utf-8"), zipfile.ZIP_DEFLATED),
        ("EPUB/toc.ncx", ncx.encode("utf-8"), zipfile.ZIP_DEFLATED),
        ("EPUB/styles/book.css", EPUB_CSS.encode("utf-8"), zipfile.ZIP_DEFLATED),
        ("EPUB/text/title.xhtml", title_xhtml.encode("utf-8"), zipfile.ZIP_DEFLATED),
    ]
    for filename, _, xhtml in chapter_files:
        entries.append(
            (f"EPUB/text/{filename}", xhtml.encode("utf-8"), zipfile.ZIP_DEFLATED)
        )

    with zipfile.ZipFile(out, "w") as archive:
        for name, data, compression in entries:
            if name == "mimetype":
                info = zipfile.ZipInfo(name)
                info.compress_type = zipfile.ZIP_STORED
                info.external_attr = 0o644 << 16
                archive.writestr(info, data)
            else:
                archive.writestr(name, data, compress_type=compression)
    return out


# --------------------------------------------------------------------------- #
# PDF via Chromium (headless) for proper CJK typography and PDF bookmarks
# --------------------------------------------------------------------------- #

PDF_CSS = """@charset "UTF-8";
@page { size: A4; margin: 22mm 20mm 24mm 20mm; }
html { font-size: 11.5pt; }
body {
  margin: 0;
  font-family: "Zhuque Fangsong (technical preview)", "Noto Serif CJK SC",
    "Source Han Serif SC", "Songti SC", "SimSun", serif;
  color: #1b1b1b;
  line-height: 1.85;
  text-align: justify;
}
.title-page {
  min-height: 245mm;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-direction: column;
  text-align: center;
  break-after: page;
  page-break-after: always;
}
.title-block { max-width: 150mm; }
.title-page .book-title {
  font-size: 31pt;
  line-height: 1.45;
  letter-spacing: 0.10em;
  margin: 0 0 0.6em;
  font-weight: 700;
  text-indent: 0;
}
.title-page .subtitle {
  font-size: 15pt;
  line-height: 1.6;
  color: #555;
  margin: 0 0 2.4em;
  text-indent: 0;
}
.title-page .author { font-size: 12pt; color: #444; margin: 0; text-indent: 0; }
.chapter { margin: 0; }
.chapter + .chapter { break-before: page; page-break-before: always; }
h1, h2, h3 {
  font-weight: 700;
  line-height: 1.45;
  text-align: left;
  break-after: avoid;
  page-break-after: avoid;
}
h1 { font-size: 21pt; margin: 0 0 0.75em; letter-spacing: 0.04em; }
h2 { font-size: 15.5pt; margin: 1.5em 0 0.55em; }
h3 { font-size: 12.8pt; margin: 1.25em 0 0.45em; }
p { margin: 0 0 0.42em; text-indent: 2em; orphans: 2; widows: 2; }
"""


def render_pdf_html(doc: Document) -> str:
    chapters = doc.chapters()
    body_parts = [
        '<section class="title-page"><div class="title-block">'
        + _title_page_html(doc)
        + "</div></section>"
    ]
    for chapter in chapters:
        parts = _chapter_html_blocks(chapter)
        if not parts:
            continue
        body_parts.append(
            '<section class="chapter">\n' + "\n".join(parts) + "\n</section>"
        )
    author_meta = (
        f'\n  <meta name="author" content="{_attr(doc.author)}"/>' if doc.author else ""
    )
    return (
        "<!DOCTYPE html>\n"
        '<html lang="zh-CN">\n'
        "<head>\n"
        '  <meta charset="utf-8"/>\n'
        f"  <title>{_esc(doc.title)}</title>{author_meta}\n"
        f"  <style>\n{PDF_CSS}\n  </style>\n"
        "</head>\n"
        "<body>\n" + "\n".join(body_parts) + "\n</body>\n"
        "</html>\n"
    )


def find_chromium(explicit: str | None = None) -> str | None:
    if explicit:
        # An explicit path is authoritative: never silently use another browser.
        if os.path.sep in explicit:
            p = Path(explicit).expanduser()
            return str(p) if p.is_file() and os.access(p, os.X_OK) else None
        return shutil.which(explicit)

    env_path = os.environ.get("TC2SC_CHROMIUM")
    candidates = [env_path] if env_path else []
    candidates.extend(
        ["chromium", "chromium-browser", "google-chrome", "google-chrome-stable", "chrome"]
    )
    for candidate in candidates:
        if not candidate:
            continue
        if os.path.sep in candidate:
            p = Path(candidate).expanduser()
            if p.is_file() and os.access(p, os.X_OK):
                return str(p)
        else:
            found = shutil.which(candidate)
            if found:
                return found
    return None


def export_pdf(
    doc: Document, path: str | Path, *, chromium: str | None = None
) -> Path:
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    browser = find_chromium(chromium)
    if not browser:
        raise ExportError(
            "未找到 Chromium/Chrome，无法生成 PDF。请安装 chromium，或用 "
            "--chromium 指定路径，或改用 --formats epub,txt,md。"
        )

    html_text = render_pdf_html(doc)
    out.unlink(missing_ok=True)
    with tempfile.TemporaryDirectory(prefix="tc2sc-") as tmp:
        tmp_path = Path(tmp)
        html_path = tmp_path / "book.html"
        html_path.write_text(html_text, encoding="utf-8")
        profile = tmp_path / "chromium-profile"
        base_cmd = [
            browser,
            "--headless=new",
            "--disable-gpu",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-extensions",
            "--disable-background-networking",
            "--disable-dev-shm-usage",
            "--hide-scrollbars",
            "--no-pdf-header-footer",
            "--generate-pdf-document-outline",
            f"--print-to-pdf={out}",
            html_path.as_uri(),
        ]
        # Containers and some CI sandboxes cannot use Chromium's setuid/user
        # namespace sandbox. Try the sandboxed launch first, then retry without it.
        is_root = hasattr(os, "geteuid") and os.geteuid() == 0
        for no_sandbox in ([True] if is_root else [False, True]):
            out.unlink(missing_ok=True)
            shutil.rmtree(profile, ignore_errors=True)
            profile.mkdir()
            cmd = [base_cmd[0], f"--user-data-dir={profile}", *base_cmd[1:]]
            if no_sandbox:
                cmd.insert(1, "--no-sandbox")
            try:
                proc = subprocess.run(
                    cmd, capture_output=True, text=True, timeout=180, check=False
                )
            except FileNotFoundError as exc:
                raise ExportError(f"无法启动 Chromium：{browser}") from exc
            except subprocess.TimeoutExpired as exc:
                raise ExportError("Chromium 生成 PDF 超时（180 秒）") from exc
            if proc.returncode == 0 and out.exists() and out.stat().st_size > 0:
                return out
        detail = (proc.stderr or proc.stdout or "").strip()[-800:]
        raise ExportError(
            f"Chromium 生成 PDF 失败（浏览器：{browser}，退出码 {proc.returncode}）：{detail}"
        )
    return out


# --------------------------------------------------------------------------- #
# Orchestration
# --------------------------------------------------------------------------- #


def export_document(
    doc: Document,
    output_dir: str | Path,
    stem: str,
    formats: str | Iterable[str] | None = None,
    *,
    chromium: str | None = None,
) -> dict[str, Path]:
    """Write every requested format and return a mapping format -> path."""
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    selected = normalize_formats(formats)
    outputs: dict[str, Path] = {}

    # Non-PDF formats first, so a missing browser never loses text exports.
    for fmt in selected:
        if fmt == "pdf":
            continue
        target = out_dir / f"{stem}.{fmt}"
        if fmt == "epub":
            export_epub(doc, target)
        elif fmt == "txt":
            export_txt(doc, target)
        elif fmt == "md":
            export_markdown(doc, target)
        outputs[fmt] = target

    if "pdf" in selected:
        target = out_dir / f"{stem}.pdf"
        try:
            export_pdf(doc, target, chromium=chromium)
        except ExportError as exc:
            written = ", ".join(path.name for path in outputs.values())
            suffix = f"；其他格式已写入：{written}" if written else ""
            raise ExportError(f"{exc}{suffix}") from exc
        outputs["pdf"] = target

    ordered = {fmt: outputs[fmt] for fmt in selected if fmt in outputs}
    return ordered
