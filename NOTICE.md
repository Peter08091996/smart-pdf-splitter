# Notices

Smart PDF Splitter is distributed as free and open source software under the
GNU Affero General Public License version 3.

This project depends on third-party software, including:

- PyMuPDF, which is distributed under AGPL/commercial licensing by Artifex.
- OpenAI Python SDK, used as an OpenAI-compatible client for DeepSeek/OpenAI APIs.
- Pillow, used in tests and packaging workflows.
- PyInstaller, used to build distributable desktop applications.

OCR engines are not bundled in the first public release. The application detects
external installations of Tesseract, OCRmyPDF, and Ghostscript when available.
