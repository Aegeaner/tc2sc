"""Command-line entry point for tc2sc."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .exporters import DEFAULT_FORMATS, ExportError, export_document, normalize_formats
from .pdf import PdfOpenError
from .pipeline import analyze_pdf


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tc2sc",
        description=(
            "从繁体中文扫描版 PDF 中 OCR 提取文字，转换为简体中文，"
            "并输出结构化 EPUB / PDF / TXT / Markdown。"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "示例：\n"
            "  tc2sc  book.pdf\n"
            "  tc2sc  book.pdf -o out --formats epub,pdf,txt,md\n"
            "  tc2sc  book.pdf --pages 1-30 --dpi 300 --workers 4\n"
            "  tc2sc  book.pdf --conversion tw2sp --title '台湾史'\n"
        ),
    )
    parser.add_argument("input", type=Path, help="繁体中文扫描版 PDF 文件")
    parser.add_argument(
        "-o",
        "--output-dir",
        type=Path,
        default=None,
        help="输出目录（默认：PDF 同级的 <文件名>_output）",
    )
    parser.add_argument(
        "-f",
        "--formats",
        default=",".join(DEFAULT_FORMATS),
        help="输出格式，逗号分隔：epub,pdf,txt,md；默认 epub,pdf,txt",
    )
    parser.add_argument("--title", default=None, help="覆盖文档标题（默认从首页或文件名推断）")
    parser.add_argument("--author", default=None, help="作者（默认读取 PDF 元数据）")
    parser.add_argument(
        "--conversion",
        choices=("tw2s", "t2s", "tw2sp", "hk2s"),
        default="tw2s",
        help="OpenCC 配置：tw2s=台湾繁体转简体（默认，含“著→着”等台湾用字），"
        "t2s=通用繁转简，tw2sp=台湾用语转大陆用语，hk2s=香港繁转简",
    )
    parser.add_argument(
        "--dpi",
        type=int,
        default=200,
        help="页面渲染 DPI，默认 200；小字号或低质量扫描可提高到 300",
    )
    parser.add_argument(
        "--max-side",
        type=int,
        default=2400,
        dest="max_side",
        help="OCR 前图像最长边上限（像素），默认 2400；高 DPI 时同步调大",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=0,
        help="并行 OCR 进程数；0=自动（最多 4 个，每个约 0.65 GB 内存）",
    )
    parser.add_argument(
        "--threads",
        type=int,
        default=0,
        help="每个 OCR 进程的 ONNX 线程数；0=自动",
    )
    parser.add_argument(
        "--pages",
        default=None,
        help="仅处理指定页面（从 1 开始），例如 1-20,25；默认全部页面",
    )
    parser.add_argument(
        "--chromium",
        default=None,
        help="Chromium/Chrome 可执行文件路径；也可用环境变量 TC2SC_CHROMIUM",
    )
    parser.add_argument("--quiet", action="store_true", help="不显示进度条和完成摘要")
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )
    return parser


def _format_outputs(outputs: dict[str, Path]) -> str:
    labels = {"epub": "EPUB", "pdf": "PDF", "txt": "TXT", "md": "Markdown"}
    return "\n".join(
        f"  {labels.get(fmt, fmt.upper()):8} {path}" for fmt, path in outputs.items()
    )


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    input_path: Path = args.input
    if not input_path.exists():
        print(f"错误：找不到输入文件：{input_path}", file=sys.stderr)
        return 1
    if not input_path.is_file():
        print(f"错误：输入路径不是文件：{input_path}", file=sys.stderr)
        return 1

    try:
        formats = normalize_formats(args.formats)
    except ValueError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1

    output_dir = args.output_dir or input_path.with_name(f"{input_path.stem}_output")

    try:
        document = analyze_pdf(
            input_path,
            dpi=args.dpi,
            workers=args.workers,
            threads=args.threads,
            max_side=args.max_side,
            page_spec=args.pages,
            conversion=args.conversion,
            title=args.title,
            author=args.author,
            progress=not args.quiet,
        )
        outputs = export_document(
            document,
            output_dir,
            input_path.stem,
            formats,
            chromium=args.chromium,
        )
    except KeyboardInterrupt:
        print("\n已取消。", file=sys.stderr)
        return 130
    except (PdfOpenError, ExportError, ValueError, RuntimeError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1

    if not args.quiet:
        stats = document.stats
        print(
            f"完成：{stats.get('processed_pages', 0)} 页，"
            f"用时 {stats.get('total_seconds', 0)} 秒，"
            f"OCR 平均置信度 {stats.get('mean_ocr_score', 0):.3f}，"
            f"标题《{document.title}》"
        )
        print(_format_outputs(outputs))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
