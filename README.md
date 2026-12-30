# tc2sc — 繁体扫描 PDF 转简体结构化电子书

把**图片扫描版繁体中文 PDF** 识别成文字，转换为简体中文，重建标题/章节/段落结构，并输出可直接阅读的 **EPUB / PDF / TXT / Markdown**。

针对传统中文书籍的两种常见排版都做了处理：

- **横排**：单栏、双栏，按先左栏后右栏、从上到下的顺序还原阅读顺序；
- **竖排**：列内从上到下、列间从右到左，并根据首列缩进与短列断段还原段落。

## 特性

- **最新 OCR 栈**：RapidOCR `3.10.1` 内置 **PP-OCRv6 small** ONNX 模型，配合 ONNX Runtime `1.32.0`，无需下载模型、无需 PaddlePaddle；200 DPI A4 单页约 1.5–3 秒。
- **并行 OCR**：按页多进程并行，默认自动最多 4 个 worker（每 worker 约 0.65 GB 内存），渲染在 worker 内完成，页面图像不经过进程间拷贝。
- **结构化还原**：自动区分横排/竖排；XY-cut 处理双栏；识别大字号标题、`第X章/第X节` 层级；按行距、首行缩进、段末标点、列表标记断段；识别竖排缩进；合并跨页/跨栏续段；清理页码与重复页眉页脚。
- **繁转简**：OpenCC `1.4.2`，默认 `tw2s`（台湾繁体用字转简体，如 `隨著 → 随着`），可选 `t2s`、`tw2sp`（台湾用语转大陆用语，如 `軟體 → 软件`）、`hk2s`。
- **可读输出**：
  - **EPUB 3**：书名页、标题目录、按章拆分 XHTML、中文排版 CSS；可重排，适合手机/电子书阅读器；
  - **PDF**：A4 排版、中文仿宋/宋体字体栈、章节分页、PDF 书签（由标题生成）、可搜索文本层；
  - **TXT**：UTF-8 纯文本，书名与段落以空行分隔；
  - **Markdown**：结构化文本，方便检索、二次编辑或接入 RAG / 语料流程。
- **可控成本**：`--pages` 只处理部分页面；`--dpi`、`--max-side`、`--workers`、`--threads` 可调。

## 安装

要求 Linux/macOS，Python ≥ 3.12。PDF 输出需要系统安装 Chromium 或 Chrome（EPUB/TXT/Markdown 不需要）。

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -U pip
pip install -r requirements-dev.txt   # 运行时 + 测试；仅运行用 requirements.txt
pip install -e .
```

本仓库已在以下**最新版**依赖（2026-12-30 验证）上测试：

| 包 | 版本 |
|---|---|
| rapidocr | 3.10.1 |
| onnxruntime | 1.32.0 |
| opencc | 1.4.2 |
| pypdfium2 | 5.16.1 |
| pypdf | 7.4.2 |
| numpy | 2.6.0 |
| opencv-python-headless | 5.1.0.95 |
| Pillow | 13.0.0 |
| pytest（开发） | 9.2.0 |

> 说明：评测过 PaddleOCR 3.8.0 + PaddlePaddle 3.3.1，其 CPU oneDNN 后端在本机直接崩溃（`ConvertPirAttribute2RuntimeAttribute not support ...`），关闭 oneDNN 后单页需 30 秒以上。因此选用同为最新版的 RapidOCR + ONNX Runtime + PP-OCRv6，而不是降级或使用旧模型。

### 字体与 Chromium

- 建议安装 `Noto Serif CJK`（`noto-fonts-cjk`）和 `Zhuque Fangsong`（朱雀仿宋，Arch 包 `ttf-zhuque-fangsong`）。PDF 的字体栈优先使用朱雀仿宋（复制文本时汉字码位准确），没有时回退到 Noto Serif CJK。
- Chromium 会自动从 `chromium`、`chromium-browser`、`google-chrome`、`google-chrome-stable`、`chrome` 中查找；也可以用 `--chromium /path/to/chrome` 或环境变量 `TC2SC_CHROMIUM` 指定。

## 快速开始

```bash
# 默认输出到 PDF 同级的 <文件名>_output/，生成 epub、pdf、txt
tc2sc book.pdf

# 指定输出目录和格式
tc2sc book.pdf -o out --formats epub,pdf,txt,md

# 只处理前 50 页；小字号扫描提高到 300 DPI，并同步放宽 OCR 最长边
tc2sc book.pdf --pages 1-50 --dpi 300 --max-side 3600 --workers 4

# 台湾用语本地化（軟體→软件、網路→网络、資訊→信息）
tc2sc book.pdf --conversion tw2sp

# 只导出结构化文本，不启动 Chromium
tc2sc book.pdf --formats txt,md --quiet

# 也可作为模块运行
python -m tc2sc book.pdf
```

输出示例：

```text
完成：2 页，用时 5.5 秒，OCR 平均置信度 0.999，标题《台湾历史与文化》
  EPUB     /path/book_output/book.epub
  PDF      /path/book_output/book.pdf
  TXT      /path/book_output/book.txt
```

## 命令行参数

| 参数 | 默认 | 说明 |
|---|---|---|
| `input` | 必填 | 繁体中文扫描版 PDF 路径 |
| `-o, --output-dir` | `<PDF目录>/<文件名>_output` | 输出目录 |
| `-f, --formats` | `epub,pdf,txt` | 逗号分隔：`epub,pdf,txt,md`（别名 `markdown`、`text`） |
| `--title` | 自动推断 | 覆盖书名；默认取首页居中大标题，否则 PDF 元数据 / 文件名 |
| `--author` | PDF 元数据 | 作者 |
| `--conversion` | `tw2s` | OpenCC 配置：`tw2s`（默认）、`t2s`、`tw2sp`、`hk2s` |
| `--dpi` | `200` | 页面渲染 DPI；小字或低质量扫描用 `300` |
| `--max-side` | `2400` | OCR 前图像最长边上限；高 DPI 时同步调大，否则会被缩小 |
| `--workers` | `0`（自动） | 并行 OCR 进程数；自动最多 4，内存紧张可设 `1` |
| `--threads` | `0`（自动） | 每 worker 的 ONNX 线程数 |
| `--pages` | 全部 | 1 起始的页码范围，如 `1-20,25`、`30-` |
| `--chromium` | 自动查找 | 指定 Chromium/Chrome 可执行文件 |
| `--quiet` | 关闭 | 不显示进度条和完成摘要 |
| `--version` | — | 显示版本 |

退出码：`0` 成功；`1` 输入/识别/导出错误；`130` 用户中断。

## 输出格式

### EPUB（推荐阅读）

标准 EPUB 3 压缩包：

- `mimetype` 为首个未压缩条目；
- `META-INF/container.xml` → `EPUB/content.opf`；
- 书名页 `EPUB/text/title.xhtml`；
- 按最高级标题分章（有 `h1` 时按 `h1`，否则按 `h2`；都没有则单章）；
- `EPUB/nav.xhtml`（EPUB 3 导航）与 `EPUB/toc.ncx`（旧阅读器兼容）；
- 横排中文 CSS：1.8 倍行距、段首缩进 2 字符、标题避免孤行。

### PDF（打印/存档）

- 通过无头 Chromium 将结构化 HTML 排版为 A4 PDF；
- 书名页独立成页，章节另起一页；
- 标题生成 PDF 书签（outline）；
- 正文中文可搜索、可复制；不添加页眉页脚。

### TXT / Markdown

- TXT：书名 + 下划线 + 副标题/作者；标题与段落之间空行分隔，不硬换行；
- Markdown：`#` 书名，章节标题映射为 `##` / `###` / `####`，段落直接输出。

## 处理流程

```text
PDF
 ├─ pypdf：页数 / 元数据 / 加密检查
 ├─ pypdfium2：逐页内存渲染（默认 200 DPI RGB）
 ├─ RapidOCR（PP-OCRv6 small ONNX，worker 内懒加载）
 ├─ 页面清理：页码、重复页眉页脚
 ├─ 版面分析
 │   ├─ 横排：列优先 XY-cut（双栏）→ 行距/缩进/标点/列表断段 → 标题分级
 │   └─ 竖排：按 x 聚类成列 → 从右到左 → 列内从上到下 → 首列缩进/短列断段
 ├─ OpenCC 繁转简
 └─ 导出 EPUB3 / PDF / TXT / Markdown
```

- **横排双栏**：先找纵向栏间距，找到就按左栏→右栏递归切分；找不到再找横向段间距，避免把通栏标题与双栏正文混读。
- **竖排**：RapidOCR 对高窄文本框会先旋转为横向识别；版面层再严格按 `x` 从右到左重排，所以不依赖 OCR 输出顺序。
- **标题**：首页居中且明显放大的短行识别为书名；下一行略大的居中短行为副标题；`第X章/篇/部/卷` → 一级标题，`第X節` → 二级标题；其余按字号比例分级，并在“第X章”后补回 OCR 常丢失的空格。
- **页眉页脚**：仅删除页面边缘的纯页码，以及 3 页以上文档中在页眉/页脚区域重复出现（覆盖至少一半页面）的短文本。

## 性能与调参

实测（本机 24 逻辑核、A4 合成扫描页、200 DPI、默认 PP-OCRv6 small）：

- 单进程单页约 1.5–3 秒；
- 4 个 worker × 2–6 线程（进程已启动、不含模型首次加载）：4 页约 5.2 秒，8 页约 9.5 秒，折合 1.1–1.3 秒/页；
- CLI 使用 `spawn` 启动干净进程，首次每个 worker 有约 1–2 秒的导入/模型加载开销，长文档会摊薄；
- 每 worker 常驻内存约 650 MB（含模型与 ONNX Runtime）。

建议：

- 常规书籍：默认 `--dpi 200 --max-side 2400` 即可；多数 10–12 pt 印刷体在 200 DPI 下字符高约 30–40 px，PP-OCRv6 足够。
- 小字号/密集注释/低质量扫描：`--dpi 300 --max-side 3600`，并行度不变，耗时约增加 1.5–2 倍。
- 若被缩放到更小尺寸，OCR 精度可能下降；`--dpi` 与 `--max-side` 要一起增加。
- 先小范围试跑：`--pages 1-10` 检查转换配置和版面效果，再跑全书。
- 内存 < 8 GB 时建议 `--workers 2` 或 `1`。

## 测试

```bash
.venv/bin/python -m pytest -q
```

测试会自动生成合成扫描 PDF，无需二进制夹具：

- `tests/test_text.py`：空白清理、中英混排拼接、OpenCC、页码解析、页眉页脚清理；
- `tests/test_layout.py`：横排标题/段落/缩进、双栏阅读顺序、竖排从右到左与缩进断段；
- `tests/test_exporters.py`：EPUB3 结构与 XML 合法性、TXT/Markdown、PDF 文本层与书签；
- `tests/test_integration.py`：2 页横排繁体扫描 PDF 端到端（OCR→简体→全部导出）与 1 页竖排繁体扫描 PDF 端到端。

集成测试需要系统有 Noto Serif CJK 字体；PDF 书签断言在缺少 Chromium 时自动跳过。

生成的 EPUB 另外通过 **EPUBCheck 5.4.0** 校验：`0 fatals / 0 errors / 0 warnings`。PDF 通过 Chromium 生成后验证了书签、中文文本层与渲染效果。

## 已知限制

- OCR 不可能 100% 准确，尤其竖排标点、异体字、小字号、印章/手写批注；请把输出当作可编辑初稿校对。
- 版面分析针对**正文书籍**：单栏/双栏横排与竖排正文效果最好；复杂表格、公式、多栏杂志、图文混排、脚注/边注、目录页等会被当作普通文本流，结构可能不理想。
- 竖排页面如同时含大量横排元素，横排元素只做顶部/底部/其余兜底排序，不保证完美穿插。
- 不做页面 90°/270° 自动旋转矫正，也不做透视/弯曲去畸变；扫描前请摆正页面，必要时先用 PDF 工具旋转。
- 加密 PDF 不支持；请先解除密码。
- PDF 输出依赖 Chromium/Chrome；EPUB/TXT/Markdown 无此依赖。
- 未启用 HTTP 服务或图形界面；仅提供 CLI 与 Python API（`tc2sc.pipeline.analyze_pdf`、`tc2sc.exporters.export_document`）。

## 许可

MIT License，详见 [LICENSE](LICENSE)。
