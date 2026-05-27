# 智能 PDF 自动分章节工具

Smart PDF Splitter 是一个开源的本地 PDF 分章节工具，支持 GUI 和命令行两种使用方式。

这个工具会把长 PDF 自动拆成若干份，每份默认不超过 20 页。它的判断顺序是：

1. 优先读取 PDF 自带目录/书签。
2. 没有目录时，根据字号、位置、标题模式识别章节页。
3. 扫描页或图片页会被标记出来；如果本机装了 OCR 工具，可以自动补文字层。
4. 如果设置了 `DEEPSEEK_API_KEY`，可以让 DeepSeek 对低置信度边界做辅助判断。
5. 如果章节仍超过页数上限，会在自然标题附近拆分；找不到自然断点时硬切到页数上限。

## 快速使用

GUI 版：

```bash
python3 smart_pdf_splitter_gui.py
```

命令行版：

```bash
python3 smart_pdf_splitter.py input.pdf --out output --max-pages 20
```

只预览切分方案，不生成拆分 PDF：

```bash
python3 smart_pdf_splitter.py input.pdf --out output --max-pages 20 --dry-run
```

关闭 AI 和 OCR，只用 PDF 文字层测试：

```bash
python3 smart_pdf_splitter.py input.pdf --out output --max-pages 20 --ai off --ocr off
```

运行环境自检：

```bash
python3 smart_pdf_splitter.py --check
```

## OCR

如果 PDF 是扫描版或大量图片页，建议安装 OCR：

```bash
brew install tesseract ocrmypdf
```

中文 OCR 还需要安装中文语言包，命令因系统环境不同可能略有区别。运行时默认语言是：

```bash
--ocr-language chi_sim+eng
```

如果你已经安装了 `ocrmypdf`，可以强制先 OCR：

```bash
python3 smart_pdf_splitter.py input.pdf --out output --ocr ocrmypdf
```

## AI 辅助

AI 不是每页都调用，而是只辅助判断可能的章节边界。默认接入 DeepSeek，设置环境变量后自动启用：

```bash
export DEEPSEEK_API_KEY="你的 key"
python3 smart_pdf_splitter.py input.pdf --out output --ai auto
```

默认模型是 `deepseek-v4-flash`。可以通过环境变量或参数指定：

```bash
export DEEPSEEK_MODEL="deepseek-v4-pro"
python3 smart_pdf_splitter.py input.pdf --out output --ai deepseek --model deepseek-v4-pro
```

DeepSeek 这里走纯文本模式：工具会先用 PDF 文字层或 OCR 结果生成每页摘要、候选标题和置信度，再交给模型判断。`--ai-images` 不会把图片发给 DeepSeek。

如果以后要用支持图片输入的 OpenAI 视觉模型，可以这样切换：

```bash
export OPENAI_API_KEY="你的 key"
python3 smart_pdf_splitter.py input.pdf --out output --ai openai --model gpt-4o-mini --ai-images
```

## 输出

输出目录里会有：

```text
001_Chapter 1 Introduction_p001-p009.pdf
002_Chapter 2 Methods_p010-p029.pdf
manifest.json
```

`manifest.json` 记录每份 PDF 的页码范围、标题、来源、置信度、图片页、目录页和工具备注。

## 测试

```bash
python3 -m unittest discover tests -v
```

## 打包

第一版采用“程序本体打包，OCR 外部检测”的策略。打包前先安装依赖：

```bash
python3 -m pip install -r requirements.txt -r requirements-dev.txt
```

macOS：

```bash
bash scripts/build_macos.sh
```

Windows：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build_windows.ps1
```

详细说明见 `PACKAGING.md`。

## 开源许可证

本项目使用 AGPL-3.0 许可证发布，详见 `LICENSE`。

选择 AGPL 是因为核心 PDF 依赖 PyMuPDF 采用 AGPL/commercial 双许可证；如果你需要闭源商用分发，需要自行确认 PyMuPDF 的商业授权。

第三方依赖说明见 `NOTICE.md`。
