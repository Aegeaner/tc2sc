"""Synthetic scanned-PDF fixtures for tests (no binary files committed)."""

from __future__ import annotations

import functools
import shutil
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

_FONT_CANDIDATES = {
    False: (
        "/usr/share/fonts/noto-cjk/NotoSerifCJK-Regular.ttc",
        "/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc",
        "/usr/share/fonts/truetype/noto/NotoSerifCJK-Regular.ttc",
    ),
    True: (
        "/usr/share/fonts/noto-cjk/NotoSerifCJK-Bold.ttc",
        "/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc",
        "/usr/share/fonts/truetype/noto/NotoSerifCJK-Bold.ttc",
    ),
}


@functools.cache
def _resolve_font(bold: bool) -> tuple[Path, int] | None:
    if shutil.which("fc-match"):
        pattern = "Noto Serif CJK TC:style=Bold" if bold else "Noto Serif CJK TC"
        try:
            output = subprocess.check_output(
                ["fc-match", "-f", "%{file}\n%{index}\n%{family}", pattern],
                text=True,
                timeout=5,
            )
            lines = output.splitlines()
            if len(lines) >= 3:
                path = Path(lines[0])
                index = int(lines[1] or 0)
                family = lines[2]
                if path.is_file() and "Noto Serif CJK" in family:
                    return path, index
        except (OSError, subprocess.SubprocessError, ValueError):
            pass
    for candidate in _FONT_CANDIDATES[bold]:
        path = Path(candidate)
        if path.is_file():
            return path, 3  # Noto Serif CJK TC face inside the TTC
    return None


def fonts_available() -> bool:
    return _resolve_font(False) is not None and _resolve_font(True) is not None


def _font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    resolved = _resolve_font(bold)
    if resolved is None:
        raise RuntimeError("Noto Serif CJK TC font is required for test fixtures")
    path, index = resolved
    return ImageFont.truetype(str(path), size, index=index)


def _scan_effect(image: Image.Image, seed: int) -> Image.Image:
    arr = np.array(image).astype(np.float32)
    rng = np.random.default_rng(seed)
    arr += rng.normal(0, 2.5, arr.shape)
    arr = np.clip(arr, 0, 255).astype(np.uint8)
    return Image.fromarray(arr).filter(ImageFilter.GaussianBlur(0.3))


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, max_width: float) -> list[str]:
    lines: list[str] = []
    current = ""
    for ch in text:
        if ch == "\n":
            lines.append(current)
            current = ""
        elif current and draw.textlength(current + ch, font=font) > max_width:
            lines.append(current)
            current = ch
        else:
            current += ch
    if current:
        lines.append(current)
    return lines


def make_horizontal_pdf(path: Path) -> Path:
    """Two-page horizontal Traditional Chinese scanned PDF with headings/quotes."""
    width, height, margin = 1654, 2339, 150
    body = _font(42)
    h1 = _font(68, True)
    h2 = _font(54, True)
    title = _font(92, True)
    subtitle = _font(54, True)

    def make_page(content: list[tuple[str, str]]) -> Image.Image:
        image = Image.new("RGB", (width, height), (250, 248, 243))
        draw = ImageDraw.Draw(image)

        def paragraph(text: str, top: int, indent: int = 84, color=(20, 20, 20)) -> int:
            lines = _wrap(draw, text, body, width - 2 * margin - indent)
            for i, line in enumerate(lines):
                draw.text(
                    (margin + (indent if i == 0 else 0), top),
                    line,
                    font=body,
                    fill=color,
                )
                top += 68
            return top

        y = margin
        for kind, text in content:
            if kind == "title":
                draw.text((width // 2, y), text, font=title, fill=(15, 15, 15), anchor="ma")
                y += 150
            elif kind == "subtitle":
                draw.text((width // 2, y), text, font=subtitle, fill=(45, 45, 45), anchor="ma")
                y += 120
            elif kind == "h1":
                y += 20
                draw.text((margin, y), text, font=h1, fill=(10, 10, 10))
                y += 110
            elif kind == "h2":
                y += 10
                draw.text((margin, y), text, font=h2, fill=(20, 20, 20))
                y += 90
            elif kind == "p":
                y = paragraph(text, y)
                y += 26
            elif kind == "quote":
                y = paragraph(text, y, indent=120, color=(70, 70, 70))
                y += 26
            elif kind == "spacer":
                y += int(text)
        return _scan_effect(image, seed=7)

    page1 = make_page(
        [
            ("title", "臺灣歷史與文化"),
            ("subtitle", "從早期移民到現代社會"),
            ("spacer", "70"),
            ("h1", "第一章 臺灣的歷史"),
            (
                "p",
                "臺灣位於東亞與東南亞的交界，自古以來就是海上貿易的重要據點。數百年來，不同族群先後來到這座島嶼，帶來了各自的語言、信仰與生活方式。",
            ),
            (
                "p",
                "十七世紀時，臺灣成為國際貿易網絡的一部分。來自福建與廣東的移民渡海而來，在這片土地上開墾、經商，並與原住民族展開長期的互動與交流。",
            ),
            ("h2", "第一節 早期社會"),
            (
                "p",
                "早期的聚落多分布於平原與海岸地帶。人們依靠農業、漁業與貿易維生，逐漸形成具有地方特色的社會組織與文化傳統。",
            ),
            ("quote", "歷史不是過去的遺跡，而是理解現在的重要線索。"),
            (
                "p",
                "隨著時代變遷，臺灣社會不斷吸收新的思想與技術，在保留自身文化特色的同時，也積極參與區域與全球的交流。",
            ),
        ]
    )
    page2 = make_page(
        [
            ("title", "第二章 經濟與社會"),
            (
                "p",
                "二十世紀中葉以後，臺灣的經濟結構發生顯著變化。農業在整體經濟中的比重逐漸下降，工業與服務業則快速成長，帶動了城市發展與人口流動。",
            ),
            ("h2", "第一節 產業轉型"),
            (
                "p",
                "許多家庭經營的小型工廠，成為推動出口成長的重要力量。這些工廠靈活調整生產方式，累積技術經驗，為後來的產業升級奠定基礎。",
            ),
            (
                "p",
                "同時，教育普及與交通建設改善了人們的生活條件。新興的中產階級逐漸形成，對政治參與和社會改革提出新的要求。",
            ),
            ("quote", "經濟發展與社會公平，是現代國家必須同時面對的課題。"),
            (
                "p",
                "進入二十一世紀，資訊科技與全球市場帶來新的機會與挑戰。如何在創新與永續之間取得平衡，成為臺灣社會持續思考的問題。",
            ),
        ]
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    page1.save(path, save_all=True, append_images=[page2], resolution=200.0)
    return path


def make_vertical_pdf(path: Path) -> Path:
    """One-page vertical Traditional Chinese page: right-to-left columns, two paragraphs."""
    width, height = 1654, 2339
    image = Image.new("RGB", (width, height), (249, 247, 241))
    draw = ImageDraw.Draw(image)

    title_text = "臺灣歷史與文化"
    title_font = _font(84, True)
    body_font = _font(46)

    # Title: rightmost vertical column.
    tx, ty = width - 285, 180
    for ch in title_text:
        draw.text((tx, ty), ch, font=title_font, fill=(15, 15, 15))
        ty += 104

    p1 = "臺灣位於東亞與東南亞的交界自古以來就是海上貿易的重要據點數百年來不同族群先後來到這座島嶼帶來了各自的語言信仰。"
    p2 = "十七世紀時臺灣成為國際貿易網絡的一部分來自福建與廣東的移民渡海而來在這片土地上開墾經商並與原住民族展開長期的互動與交流。"
    per_column = 24

    def draw_paragraph(text: str, start_x: int, indent_first: bool) -> int:
        columns = [text[i : i + per_column] for i in range(0, len(text), per_column)]
        x = start_x
        for ci, column in enumerate(columns):
            y = 360 if (ci == 0 and indent_first) else 260
            for ch in column:
                draw.text((x, y), ch, font=body_font, fill=(20, 20, 20))
                y += 62
            x -= 180
        return x

    x = draw_paragraph(p1, width - 520, indent_first=True)
    draw_paragraph(p2, x, indent_first=True)

    image = _scan_effect(image, seed=3)
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, resolution=200.0)
    return path
