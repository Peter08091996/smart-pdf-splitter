# 打包说明

第一版采用“主程序内置，OCR 外部检测”的策略：

- 程序本体会打包进 Windows `.exe` 和 macOS `.app` / `.dmg`。
- `tesseract`、`ocrmypdf`、`ghostscript` 不内置，启动后通过自检提示是否已安装。
- DeepSeek API Key 不写进安装包，用户可在 GUI 中输入；勾选“保存到本机配置”后会保存到本机配置文件。

## 打包前检查

```bash
python3 smart_pdf_splitter.py --check
python3 -m unittest discover tests -v
```

## macOS 构建

必须在 macOS 上构建：

```bash
bash scripts/build_macos.sh
```

输出：

```text
dist/Smart PDF Splitter.app
dist/SmartPDFSplitter-mac.dmg
```

正式分发前建议补充：

```text
1. Developer ID 签名
2. Apple notarization 公证
3. staple 公证票据
```

## Windows 构建

必须在 Windows 上构建：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build_windows.ps1
```

输出：

```text
dist\SmartPDFSplitter\SmartPDFSplitter.exe
```

正式分发前建议补充：

```text
1. 代码签名证书
2. Inno Setup / NSIS 安装器
3. 桌面快捷方式和卸载程序
```

## OCR 安装提示

macOS:

```bash
brew install tesseract ocrmypdf
```

Windows:

```powershell
winget install -e --id UB-Mannheim.TesseractOCR
```

OCRmyPDF 在 Windows 原生环境还需要 Ghostscript，第一版建议在 GUI 自检里提示用户安装，不把这套依赖塞进安装包。

