from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class OcrLine:
    """One OCR text line in page pixel coordinates."""

    text: str
    score: float
    box: tuple[float, float, float, float]
    page: int = 0

    @property
    def x0(self) -> float:
        return self.box[0]

    @property
    def y0(self) -> float:
        return self.box[1]

    @property
    def x1(self) -> float:
        return self.box[2]

    @property
    def y1(self) -> float:
        return self.box[3]

    @property
    def width(self) -> float:
        return max(0.0, self.x1 - self.x0)

    @property
    def height(self) -> float:
        return max(0.0, self.y1 - self.y0)

    @property
    def center_x(self) -> float:
        return (self.x0 + self.x1) / 2.0

    @property
    def center_y(self) -> float:
        return (self.y0 + self.y1) / 2.0


@dataclass(slots=True)
class PageOCR:
    """OCR output for a single rendered PDF page."""

    index: int
    width: int
    height: int
    lines: list[OcrLine] = field(default_factory=list)
    elapsed: float = 0.0
    orientation: str = "horizontal"

    @property
    def mean_score(self) -> float:
        if not self.lines:
            return 0.0
        return sum(line.score for line in self.lines) / len(self.lines)


@dataclass(slots=True)
class Block:
    """A logical document block shared by every exporter."""

    type: str  # "heading" or "paragraph"
    text: str
    level: int = 0
    pages: list[int] = field(default_factory=list)


@dataclass(slots=True)
class Chapter:
    title: str | None
    label: str
    blocks: list[Block]
    split_level: int = 0


@dataclass(slots=True)
class Document:
    title: str
    subtitle: str | None = None
    author: str | None = None
    language: str = "zh-CN"
    blocks: list[Block] = field(default_factory=list)
    stats: dict[str, Any] = field(default_factory=dict)

    def chapters(self) -> list[Chapter]:
        """Split blocks into chapters at the highest heading level present.

        Falls back to a single untitled chapter when the book has no usable
        chapter-level headings.
        """
        headings = [b for b in self.blocks if b.type == "heading"]
        if any(b.level == 1 for b in headings):
            split_level = 1
        elif any(b.level == 2 for b in headings):
            split_level = 2
        else:
            split_level = 0

        if split_level == 0:
            return [
                Chapter(
                    title=None,
                    label=self.title or "正文",
                    blocks=list(self.blocks),
                    split_level=0,
                )
            ]

        front: list[Block] = []
        chapters: list[Chapter] = []
        current: Chapter | None = None
        for block in self.blocks:
            if block.type == "heading" and block.level == split_level:
                current = Chapter(
                    title=block.text,
                    label=block.text,
                    blocks=[block],
                    split_level=split_level,
                )
                chapters.append(current)
            elif current is None:
                front.append(block)
            else:
                current.blocks.append(block)

        result: list[Chapter] = []
        if front:
            result.append(Chapter(title=None, label="前言", blocks=front, split_level=0))
        result.extend(chapters)
        return result
