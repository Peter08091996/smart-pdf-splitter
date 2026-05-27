#!/usr/bin/env python3
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

try:
    import fitz  # PyMuPDF
except ImportError as exc:  # pragma: no cover - import guard
    raise SystemExit("PyMuPDF is required: python3 -m pip install pymupdf") from exc


CHAPTER_PATTERNS = [
    re.compile(r"^\s*第\s*[一二三四五六七八九十百千万零〇0-9]+\s*[章节篇部卷]\s*[:：、.\-\s]?.{0,80}$"),
    re.compile(r"^\s*(chapter|part|section)\s+[0-9ivxlcdm]+[\s:：.\-].{0,80}$", re.I),
    re.compile(r"^\s*(appendix|references|bibliography|abstract|acknowledg(e)?ments|conclusion)\b.{0,80}$", re.I),
]
DECIMAL_HEADING_RE = re.compile(r"^\s*\d{1,2}(?:\.\d{1,2}){0,3}\s+[^.。]{2,80}$")
PAGE_NUMBER_RE = re.compile(r"^\s*(?:第\s*)?\d{1,4}\s*(?:页|/\s*\d{1,4})?\s*$", re.I)
TOC_LINE_RE = re.compile(r".{2,80}(?:\.{2,}|…{1,}|\s{3,})\s*\d{1,4}\s*$")
BAD_FILENAME_CHARS_RE = re.compile(r'[\\/:*?"<>|]+')
APP_NAME = "SmartPDFSplitter"
APP_DISPLAY_NAME = "Smart PDF Splitter"
APP_VERSION = "0.2.0"


@dataclass
class LineInfo:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float
    max_font_size: float
    avg_font_size: float
    bold: bool


@dataclass
class HeadingCandidate:
    page_number: int
    text: str
    score: float
    reasons: list[str] = field(default_factory=list)
    y0: float = 0.0
    font_size: float = 0.0


@dataclass
class PageInfo:
    page_number: int
    text: str
    text_chars: int
    image_count: int
    is_image_like: bool
    is_toc_like: bool
    width: float
    height: float
    median_font_size: float
    candidates: list[HeadingCandidate] = field(default_factory=list)
    ocr_text: str = ""


@dataclass
class Boundary:
    page_number: int
    title: str
    confidence: float
    source: str
    reasons: list[str] = field(default_factory=list)


@dataclass
class SplitSegment:
    index: int
    title: str
    start_page: int
    end_page: int
    page_count: int
    confidence: float
    source: str
    output_file: str | None = None


@dataclass
class RuntimeCheck:
    name: str
    ok: bool
    required: bool
    message: str
    path: str | None = None


def clean_text(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def safe_filename(text: str, fallback: str = "section", limit: int = 80) -> str:
    cleaned = BAD_FILENAME_CHARS_RE.sub("_", clean_text(text))
    cleaned = cleaned.strip("._ ")
    if not cleaned:
        cleaned = fallback
    return cleaned[:limit].rstrip("._ ")


def user_config_dir() -> Path:
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME
    if os.name == "nt":
        root = os.environ.get("APPDATA")
        return Path(root) / APP_NAME if root else Path.home() / "AppData" / "Roaming" / APP_NAME
    root = os.environ.get("XDG_CONFIG_HOME")
    return Path(root) / APP_NAME if root else Path.home() / ".config" / APP_NAME


def config_file_path() -> Path:
    return user_config_dir() / "config.json"


def load_app_config() -> dict[str, Any]:
    path = config_file_path()
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def save_app_config(config: dict[str, Any]) -> Path:
    path = config_file_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def api_key_env_for_provider(provider: str) -> str:
    if provider in {"auto", "deepseek"}:
        return "DEEPSEEK_API_KEY"
    if provider == "openai":
        return "OPENAI_API_KEY"
    return "AI_API_KEY"


def command_version(executable: str, *args: str) -> str:
    result = subprocess.run(
        [executable, *args],
        check=False,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=8,
    )
    first_line = (result.stdout or "").strip().splitlines()
    return first_line[0] if first_line else "found"


def _check_command(name: str, command_names: list[str], required: bool = False) -> RuntimeCheck:
    for command_name in command_names:
        path = shutil.which(command_name)
        if not path:
            continue
        try:
            version = command_version(path, "--version")
        except Exception as exc:  # pragma: no cover - defensive system check
            version = f"found, but version check failed: {exc}"
        return RuntimeCheck(name=name, ok=True, required=required, message=version, path=path)
    return RuntimeCheck(name=name, ok=False, required=required, message="not found in PATH")


def collect_runtime_checks() -> list[RuntimeCheck]:
    checks = [
        RuntimeCheck(
            name="Python",
            ok=sys.version_info >= (3, 10),
            required=True,
            message=sys.version.split()[0],
            path=sys.executable,
        ),
        RuntimeCheck(
            name="PyMuPDF",
            ok=True,
            required=True,
            message=getattr(fitz, "version", ("installed",))[0],
        ),
    ]

    try:
        import openai  # noqa: F401

        checks.append(RuntimeCheck("OpenAI SDK", True, False, "installed; used for DeepSeek/OpenAI-compatible APIs"))
    except ImportError:
        checks.append(RuntimeCheck("OpenAI SDK", False, False, "not installed; AI advisor will be disabled"))

    checks.extend(
        [
            _check_command("Tesseract OCR", ["tesseract"]),
            _check_command("OCRmyPDF", ["ocrmypdf"]),
            _check_command("Ghostscript", ["gswin64c", "gswin32c", "gs"]),
            _check_command("PyInstaller", ["pyinstaller"]),
        ]
    )

    checks.append(
        RuntimeCheck(
            "DeepSeek API Key",
            bool(os.environ.get("DEEPSEEK_API_KEY")),
            False,
            "configured" if os.environ.get("DEEPSEEK_API_KEY") else "not set; DeepSeek advisor will be skipped",
        )
    )
    checks.append(
        RuntimeCheck(
            "OpenAI API Key",
            bool(os.environ.get("OPENAI_API_KEY")),
            False,
            "configured" if os.environ.get("OPENAI_API_KEY") else "not set; OpenAI image advisor will be skipped",
        )
    )
    return checks


def format_runtime_checks(checks: list[RuntimeCheck]) -> str:
    lines = [f"{APP_DISPLAY_NAME} {APP_VERSION} runtime check"]
    for check in checks:
        status = "OK" if check.ok else ("MISSING" if check.required else "OPTIONAL")
        path = f" ({check.path})" if check.path else ""
        lines.append(f"[{status}] {check.name}: {check.message}{path}")
    return "\n".join(lines)


def median(values: list[float], default: float = 0.0) -> float:
    if not values:
        return default
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2


def is_probable_page_number(text: str) -> bool:
    return bool(PAGE_NUMBER_RE.match(clean_text(text)))


def is_probable_toc_page(lines: list[str]) -> bool:
    meaningful = [clean_text(line) for line in lines if clean_text(line)]
    if len(meaningful) < 6:
        return False
    toc_hits = sum(1 for line in meaningful if TOC_LINE_RE.match(line))
    keywords = sum(1 for line in meaningful[:6] if line.lower() in {"contents", "table of contents"} or line in {"目录", "目次"})
    return keywords > 0 or toc_hits >= max(4, len(meaningful) // 3)


def chapter_regex_score(text: str) -> tuple[float, list[str]]:
    reasons: list[str] = []
    normalized = clean_text(text)
    for pattern in CHAPTER_PATTERNS:
        if pattern.match(normalized):
            reasons.append("chapter-pattern")
            return 0.58, reasons
    if DECIMAL_HEADING_RE.match(normalized):
        reasons.append("numbered-heading")
        return 0.42, reasons
    return 0.0, reasons


def line_text_from_spans(spans: list[dict[str, Any]]) -> str:
    parts = [span.get("text", "") for span in spans]
    return clean_text("".join(parts))


def extract_line_infos(page: fitz.Page) -> tuple[list[LineInfo], str, float]:
    text_dict = page.get_text("dict")
    lines: list[LineInfo] = []
    font_sizes: list[float] = []

    for block in text_dict.get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            spans = line.get("spans", [])
            text = line_text_from_spans(spans)
            if not text:
                continue
            bbox = line.get("bbox", (0, 0, 0, 0))
            sizes = [float(span.get("size", 0.0)) for span in spans if span.get("text", "").strip()]
            if not sizes:
                continue
            fonts = [span.get("font", "") for span in spans]
            bold = any("bold" in str(font).lower() for font in fonts)
            avg_size = sum(sizes) / len(sizes)
            max_size = max(sizes)
            font_sizes.extend(sizes)
            lines.append(
                LineInfo(
                    text=text,
                    x0=float(bbox[0]),
                    y0=float(bbox[1]),
                    x1=float(bbox[2]),
                    y1=float(bbox[3]),
                    max_font_size=max_size,
                    avg_font_size=avg_size,
                    bold=bold,
                )
            )

    raw_text = page.get_text("text") or ""
    return lines, raw_text, median(font_sizes, default=10.0)


def score_heading_candidate(
    line: LineInfo,
    page_number: int,
    page_width: float,
    page_height: float,
    median_font_size: float,
    first_line_text: str | None,
) -> HeadingCandidate | None:
    text = clean_text(line.text)
    if not text or is_probable_page_number(text):
        return None
    if len(text) > 120:
        return None

    score, reasons = chapter_regex_score(text)
    if line.max_font_size >= max(13.5, median_font_size * 1.25):
        score += 0.25
        reasons.append("large-font")
    elif line.max_font_size >= median_font_size * 1.12 and len(text) <= 70:
        score += 0.12
        reasons.append("slightly-large-font")

    if line.bold:
        score += 0.08
        reasons.append("bold")

    if line.y0 <= page_height * 0.30:
        score += 0.12
        reasons.append("upper-page")
    elif line.y0 <= page_height * 0.45:
        score += 0.05
        reasons.append("upper-half")

    line_center = (line.x0 + line.x1) / 2
    if abs(line_center - page_width / 2) <= page_width * 0.18:
        score += 0.05
        reasons.append("centered")

    if first_line_text and text == first_line_text:
        score += 0.08
        reasons.append("first-line")

    if len(text) <= 40:
        score += 0.04
        reasons.append("short")
    if text.endswith(("。", ".", "，", ",", ";", "；")) and not any("pattern" in r for r in reasons):
        score -= 0.08

    if score < 0.42:
        return None
    return HeadingCandidate(
        page_number=page_number,
        text=text,
        score=round(min(score, 0.99), 3),
        reasons=reasons,
        y0=line.y0,
        font_size=line.max_font_size,
    )


def detect_page_candidates(
    page_number: int,
    lines: list[LineInfo],
    page_width: float,
    page_height: float,
    median_font_size: float,
    is_toc_like: bool,
) -> list[HeadingCandidate]:
    first_line = next((line.text for line in lines if clean_text(line.text) and not is_probable_page_number(line.text)), None)
    candidates: list[HeadingCandidate] = []
    for line in lines:
        candidate = score_heading_candidate(line, page_number, page_width, page_height, median_font_size, first_line)
        if not candidate:
            continue
        if is_toc_like and page_number <= 10 and candidate.text not in {"目录", "目次", "Contents", "Table of Contents"}:
            candidate.score -= 0.25
            candidate.reasons.append("toc-page-penalty")
        if candidate.score >= 0.42:
            candidates.append(candidate)
    candidates.sort(key=lambda item: (-item.score, item.y0))
    return candidates[:5]


def render_page_png(page: fitz.Page, max_side: int = 1400) -> bytes:
    zoom = min(max_side / max(page.rect.width, page.rect.height), 2.0)
    matrix = fitz.Matrix(zoom, zoom)
    pix = page.get_pixmap(matrix=matrix, alpha=False)
    return pix.tobytes("png")


def tesseract_ocr_page(page: fitz.Page, language: str) -> str:
    if not shutil.which("tesseract"):
        return ""
    png_bytes = render_page_png(page)
    with tempfile.NamedTemporaryFile(suffix=".png") as image_file:
        image_file.write(png_bytes)
        image_file.flush()
        result = subprocess.run(
            ["tesseract", image_file.name, "stdout", "-l", language, "--psm", "6"],
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
    if result.returncode != 0:
        return ""
    return result.stdout.strip()


def run_ocrmypdf(input_pdf: Path, output_pdf: Path, language: str) -> None:
    executable = shutil.which("ocrmypdf")
    if not executable:
        raise RuntimeError("ocrmypdf is not installed or not found in PATH")
    cmd = [
        executable,
        "--skip-text",
        "--rotate-pages",
        "--deskew",
        "--output-type",
        "pdf",
        "-l",
        language,
        str(input_pdf),
        str(output_pdf),
    ]
    result = subprocess.run(cmd, check=False, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"ocrmypdf failed: {result.stderr.strip() or result.stdout.strip()}")


class ChatBoundaryAdvisor:
    def __init__(
        self,
        provider: str,
        model: str | None = None,
        base_url: str | None = None,
        include_images: bool = False,
        max_pages: int = 60,
    ) -> None:
        self.provider = provider
        self.base_url = base_url
        self.model = model
        self.include_images = include_images
        self.max_pages = max_pages
        self.api_key_env = self._api_key_env()
        self.default_base_url = self._default_base_url()
        self.model = self.model or self._default_model()

    def available(self) -> bool:
        return bool(os.environ.get(self.api_key_env))

    def supports_images(self) -> bool:
        return self.provider == "openai"

    def provider_label(self) -> str:
        return f"{self.provider}:{self.model}"

    def _api_key_env(self) -> str:
        if self.provider == "deepseek":
            return "DEEPSEEK_API_KEY"
        if self.provider == "openai":
            return "OPENAI_API_KEY"
        return "AI_API_KEY"

    def _default_base_url(self) -> str | None:
        if self.provider == "deepseek":
            return os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
        if self.provider == "openai":
            return os.environ.get("OPENAI_BASE_URL") or None
        return os.environ.get("AI_BASE_URL")

    def _default_model(self) -> str:
        if self.provider == "deepseek":
            return os.environ.get("DEEPSEEK_MODEL", "deepseek-v4-flash")
        if self.provider == "openai":
            return os.environ.get("OPENAI_MODEL", "gpt-4o-mini")
        return os.environ.get("AI_MODEL", "deepseek-v4-flash")

    def suggest(
        self,
        doc: fitz.Document,
        pages: list[PageInfo],
        candidates: list[HeadingCandidate],
        max_pages_per_part: int,
    ) -> list[Boundary]:
        if not self.available():
            return []
        try:
            from openai import OpenAI
        except ImportError:
            return []

        selected_pages = self._select_pages(pages, candidates)
        if not selected_pages:
            return []

        compact_pages: list[dict[str, Any]] = []
        for info in selected_pages:
            top_candidates = [
                {
                    "text": cand.text,
                    "score": cand.score,
                    "reasons": cand.reasons,
                }
                for cand in info.candidates[:3]
            ]
            compact_pages.append(
                {
                    "page": info.page_number,
                    "text_snippet": clean_text((info.ocr_text or info.text)[:900]),
                    "image_count": info.image_count,
                    "image_like": info.is_image_like,
                    "heading_candidates": top_candidates,
                }
            )

        system_prompt = (
            "You are helping split a long PDF into semantic sections. "
            "Return strict JSON only. JSON schema example: "
            "{\"boundaries\":[{\"page\":1,\"title\":\"...\",\"confidence\":0.0,\"reason\":\"...\"}]}. "
            f"Each output segment must be no more than {max_pages_per_part} pages when possible. "
            "Prefer chapter/title starts. Ignore tables of contents entries."
        )
        user_payload = json.dumps({"pages": compact_pages}, ensure_ascii=False)

        messages: list[dict[str, Any]]
        if self.include_images and self.supports_images():
            content: list[dict[str, Any]] = [
                {"type": "text", "text": "Analyze these candidate PDF pages and return JSON boundaries."},
                {"type": "text", "text": user_payload},
            ]
            for info in selected_pages:
                if not info.is_image_like and not info.candidates:
                    continue
                png = render_page_png(doc[info.page_number - 1], max_side=900)
                b64 = base64.b64encode(png).decode("ascii")
                content.append({"type": "text", "text": f"Page image for page {info.page_number}:"})
                content.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}})
            messages = [{"role": "system", "content": system_prompt}, {"role": "user", "content": content}]
        else:
            messages = [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_payload}]

        api_key = os.environ.get(self.api_key_env)
        client_kwargs: dict[str, str] = {"api_key": api_key or ""}
        base_url = self.base_url or self.default_base_url
        if base_url:
            client_kwargs["base_url"] = base_url
        client = OpenAI(**client_kwargs)
        response = client.chat.completions.create(
            model=self.model,
            messages=messages,
            response_format={"type": "json_object"},
            temperature=0,
            max_tokens=4096,
        )
        raw = response.choices[0].message.content or "{}"
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            return []

        boundaries: list[Boundary] = []
        for item in parsed.get("boundaries", []):
            try:
                page = int(item["page"])
            except (KeyError, TypeError, ValueError):
                continue
            if page < 1 or page > len(pages):
                continue
            confidence = float(item.get("confidence", 0.65))
            if confidence < 0.58:
                continue
            boundaries.append(
                Boundary(
                    page_number=page,
                    title=clean_text(str(item.get("title") or f"Page {page}")),
                    confidence=round(min(confidence, 0.95), 3),
                    source="ai",
                    reasons=[clean_text(str(item.get("reason", "ai-suggested")))],
                )
            )
        return boundaries

    def _select_pages(self, pages: list[PageInfo], candidates: list[HeadingCandidate]) -> list[PageInfo]:
        candidate_pages = {cand.page_number for cand in candidates if cand.score >= 0.45}
        image_pages = {page.page_number for page in pages if page.is_image_like}
        selected_numbers = sorted(candidate_pages | image_pages)
        if len(selected_numbers) > self.max_pages:
            selected_numbers = selected_numbers[: self.max_pages]
        by_number = {page.page_number: page for page in pages}
        return [by_number[number] for number in selected_numbers if number in by_number]


class SmartPDFSplitter:
    def __init__(
        self,
        max_pages: int = 20,
        min_pages: int = 3,
        ocr_mode: str = "auto",
        ai_mode: str = "auto",
        ocr_language: str = "chi_sim+eng",
        model: str | None = None,
        base_url: str | None = None,
        ai_images: bool = False,
    ) -> None:
        if max_pages < 1:
            raise ValueError("max_pages must be positive")
        if min_pages < 1:
            raise ValueError("min_pages must be positive")
        self.max_pages = max_pages
        self.min_pages = min(min_pages, max_pages)
        self.ocr_mode = ocr_mode
        self.ai_mode = ai_mode
        self.ocr_language = ocr_language
        self.ai_provider = "deepseek" if ai_mode == "auto" else ai_mode
        self.ai_model = model
        self.ai_base_url = base_url
        self.ai_images = ai_images
        self.notes: list[str] = []

    def split(self, input_pdf: Path, output_dir: Path, dry_run: bool = False) -> dict[str, Any]:
        input_pdf = input_pdf.expanduser().resolve()
        output_dir = output_dir.expanduser().resolve()
        if not input_pdf.exists():
            raise FileNotFoundError(input_pdf)
        output_dir.mkdir(parents=True, exist_ok=True)

        with tempfile.TemporaryDirectory(prefix="smart_pdf_splitter_") as tmp:
            working_pdf = self._prepare_pdf_with_ocr(input_pdf, Path(tmp))
            with fitz.open(working_pdf) as doc:
                pages = self.analyze_document(doc)
                boundaries = self.detect_boundaries(doc, pages)
                boundaries = self._maybe_refine_with_ai(doc, pages, boundaries)
                segments = self.build_segments(boundaries, pages, doc.page_count)
                if not dry_run:
                    self.write_segments(doc, segments, output_dir)
                manifest = self.build_manifest(input_pdf, working_pdf, pages, boundaries, segments, dry_run)
                manifest_path = output_dir / "manifest.json"
                manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        return manifest

    def _prepare_pdf_with_ocr(self, input_pdf: Path, tmp_dir: Path) -> Path:
        if self.ocr_mode == "off":
            return input_pdf

        needs_ocr = self._document_needs_ocr(input_pdf)
        if not needs_ocr and self.ocr_mode == "auto":
            return input_pdf

        if self.ocr_mode in {"auto", "ocrmypdf"}:
            if shutil.which("ocrmypdf"):
                output_pdf = tmp_dir / "ocr.pdf"
                run_ocrmypdf(input_pdf, output_pdf, self.ocr_language)
                self.notes.append("ocrmypdf applied")
                return output_pdf
            if self.ocr_mode == "ocrmypdf":
                raise RuntimeError("ocrmypdf requested but not installed")

        if self.ocr_mode == "auto" and needs_ocr:
            self.notes.append("OCR appears useful, but ocrmypdf is not installed; using text layer only")
        return input_pdf

    def _document_needs_ocr(self, input_pdf: Path, sample_pages: int = 8) -> bool:
        with fitz.open(input_pdf) as doc:
            if doc.page_count == 0:
                return False
            checked = min(sample_pages, doc.page_count)
            sparse_text_pages = 0
            image_pages = 0
            for index in range(checked):
                page = doc[index]
                text_chars = len(clean_text(page.get_text("text")))
                images = len(page.get_images(full=True))
                if images:
                    image_pages += 1
                if text_chars < 40:
                    sparse_text_pages += 1
            return image_pages > 0 and sparse_text_pages >= max(1, checked // 2)

    def analyze_document(self, doc: fitz.Document) -> list[PageInfo]:
        pages: list[PageInfo] = []
        for index in range(doc.page_count):
            page = doc[index]
            lines, raw_text, font_median = extract_line_infos(page)
            text_lines = [line.text for line in lines]
            is_toc_like = is_probable_toc_page(text_lines)
            image_count = len(page.get_images(full=True))
            text_chars = len(clean_text(raw_text))
            is_image_like = image_count > 0 and text_chars < 40
            ocr_text = ""

            if self.ocr_mode == "tesseract" or (self.ocr_mode == "auto" and is_image_like and shutil.which("tesseract")):
                ocr_text = tesseract_ocr_page(page, self.ocr_language)
                if ocr_text:
                    text_chars += len(clean_text(ocr_text))
                    is_image_like = False

            candidates = detect_page_candidates(
                page_number=index + 1,
                lines=lines,
                page_width=page.rect.width,
                page_height=page.rect.height,
                median_font_size=font_median,
                is_toc_like=is_toc_like,
            )
            if ocr_text and not candidates:
                candidates.extend(self._candidates_from_ocr_text(index + 1, ocr_text))

            pages.append(
                PageInfo(
                    page_number=index + 1,
                    text=raw_text,
                    text_chars=text_chars,
                    image_count=image_count,
                    is_image_like=is_image_like,
                    is_toc_like=is_toc_like,
                    width=page.rect.width,
                    height=page.rect.height,
                    median_font_size=font_median,
                    candidates=candidates,
                    ocr_text=ocr_text,
                )
            )
        return pages

    def _candidates_from_ocr_text(self, page_number: int, text: str) -> list[HeadingCandidate]:
        candidates: list[HeadingCandidate] = []
        for line in text.splitlines()[:8]:
            score, reasons = chapter_regex_score(line)
            if score >= 0.42:
                candidates.append(
                    HeadingCandidate(
                        page_number=page_number,
                        text=clean_text(line),
                        score=round(score, 3),
                        reasons=reasons + ["ocr"],
                    )
                )
        return candidates[:3]

    def detect_boundaries(self, doc: fitz.Document, pages: list[PageInfo]) -> list[Boundary]:
        toc_boundaries = self._toc_boundaries(doc)
        if len(toc_boundaries) >= 2:
            return self._ensure_page_one_boundary(toc_boundaries)
        layout_boundaries = self._layout_boundaries(pages)
        if len(layout_boundaries) >= 2:
            return self._ensure_page_one_boundary(layout_boundaries)
        if toc_boundaries:
            return self._ensure_page_one_boundary(toc_boundaries)
        return [Boundary(1, "Document", 0.45, "fallback", ["no reliable chapter boundary found"])]

    def _toc_boundaries(self, doc: fitz.Document) -> list[Boundary]:
        toc = doc.get_toc(simple=True)
        if not toc:
            return []
        page_count = doc.page_count
        level_one = [entry for entry in toc if entry[0] == 1 and 1 <= entry[2] <= page_count]
        selected = level_one if len({entry[2] for entry in level_one}) >= 2 else [
            entry for entry in toc if entry[0] <= 2 and 1 <= entry[2] <= page_count
        ]
        by_page: dict[int, Boundary] = {}
        for level, title, page_number in selected:
            if page_number in by_page:
                continue
            by_page[page_number] = Boundary(
                page_number=page_number,
                title=clean_text(title) or f"Page {page_number}",
                confidence=0.98 if level == 1 else 0.9,
                source="toc",
                reasons=[f"toc-level-{level}"],
            )
        return [by_page[key] for key in sorted(by_page)]

    def _layout_boundaries(self, pages: list[PageInfo]) -> list[Boundary]:
        by_page: dict[int, HeadingCandidate] = {}
        for page in pages:
            if not page.candidates:
                continue
            best = page.candidates[0]
            threshold = 0.62 if page.page_number > 10 else 0.68
            if best.score < threshold:
                continue
            by_page[page.page_number] = best

        boundaries: list[Boundary] = []
        for page_number in sorted(by_page):
            cand = by_page[page_number]
            boundaries.append(
                Boundary(
                    page_number=page_number,
                    title=cand.text,
                    confidence=round(min(0.9, cand.score), 3),
                    source="layout",
                    reasons=cand.reasons,
                )
            )
        return boundaries

    def _ensure_page_one_boundary(self, boundaries: list[Boundary]) -> list[Boundary]:
        if not boundaries or boundaries[0].page_number != 1:
            first = Boundary(1, "Front Matter", 0.5, "fallback", ["added document start"])
            return [first] + boundaries
        return boundaries

    def _maybe_refine_with_ai(
        self,
        doc: fitz.Document,
        pages: list[PageInfo],
        boundaries: list[Boundary],
    ) -> list[Boundary]:
        if self.ai_mode == "off":
            return boundaries
        advisor = ChatBoundaryAdvisor(
            provider=self.ai_provider,
            model=self.ai_model,
            base_url=self.ai_base_url,
            include_images=self.ai_images,
        )
        if self.ai_images and not advisor.supports_images():
            self.notes.append(f"AI image input skipped because {self.ai_provider} is configured as text-only")
        if self.ai_mode != "auto" and not advisor.available():
            raise RuntimeError(
                f"{self.ai_provider} AI mode requested but {advisor.api_key_env} is not set"
            )
        if not advisor.available():
            self.notes.append(f"AI advisor skipped because {advisor.api_key_env} is not set")
            return boundaries

        all_candidates = [candidate for page in pages for candidate in page.candidates]
        suggestions = advisor.suggest(doc, pages, all_candidates, self.max_pages)
        if not suggestions:
            self.notes.append(f"AI advisor returned no usable boundaries via {advisor.provider_label()}")
            return boundaries

        by_page = {boundary.page_number: boundary for boundary in boundaries}
        for suggestion in suggestions:
            current = by_page.get(suggestion.page_number)
            if current is None or suggestion.confidence > current.confidence:
                by_page[suggestion.page_number] = suggestion
        self.notes.append(f"AI advisor merged {len(suggestions)} boundary suggestion(s) via {advisor.provider_label()}")
        return self._ensure_page_one_boundary([by_page[key] for key in sorted(by_page)])

    def build_segments(self, boundaries: list[Boundary], pages: list[PageInfo], page_count: int) -> list[SplitSegment]:
        valid = [boundary for boundary in boundaries if 1 <= boundary.page_number <= page_count]
        valid = self._ensure_page_one_boundary(sorted(valid, key=lambda item: item.page_number))

        segments: list[SplitSegment] = []
        for index, boundary in enumerate(valid):
            start = boundary.page_number
            next_start = valid[index + 1].page_number if index + 1 < len(valid) else page_count + 1
            end = min(page_count, next_start - 1)
            if start > end:
                continue
            parts = self._split_range_by_max_pages(start, end, boundary, pages)
            segments.extend(parts)

        for index, segment in enumerate(segments, start=1):
            segment.index = index
        return segments

    def _split_range_by_max_pages(
        self,
        start: int,
        end: int,
        boundary: Boundary,
        pages: list[PageInfo],
    ) -> list[SplitSegment]:
        parts: list[SplitSegment] = []
        current = start
        part_number = 1
        page_by_number = {page.page_number: page for page in pages}

        while current <= end:
            remaining = end - current + 1
            if remaining <= self.max_pages:
                cut = end
            else:
                target = min(end, current + self.max_pages - 1)
                cut = self._choose_cut_page(current, target, end, page_by_number)

            title = boundary.title if part_number == 1 else f"{boundary.title} Part {part_number}"
            parts.append(
                SplitSegment(
                    index=0,
                    title=title,
                    start_page=current,
                    end_page=cut,
                    page_count=cut - current + 1,
                    confidence=boundary.confidence,
                    source=boundary.source,
                )
            )
            current = cut + 1
            part_number += 1
        return parts

    def _choose_cut_page(
        self,
        current: int,
        target: int,
        end: int,
        page_by_number: dict[int, PageInfo],
    ) -> int:
        search_start = current + self.min_pages
        search_end = min(target + 1, end)
        heading_starts: list[tuple[int, float]] = []
        for page_number in range(search_start, search_end + 1):
            page = page_by_number.get(page_number)
            if not page or not page.candidates:
                continue
            best = page.candidates[0]
            if best.score >= 0.55:
                heading_starts.append((page_number, best.score))
        if heading_starts:
            page_number, _score = sorted(heading_starts, key=lambda item: (abs(item[0] - target), -item[1]))[0]
            if page_number > current:
                return page_number - 1
        return target

    def write_segments(self, doc: fitz.Document, segments: list[SplitSegment], output_dir: Path) -> None:
        for segment in segments:
            name = safe_filename(segment.title, fallback=f"part_{segment.index:03d}")
            file_name = f"{segment.index:03d}_{name}_p{segment.start_page:03d}-p{segment.end_page:03d}.pdf"
            output_path = output_dir / file_name
            out = fitz.open()
            out.insert_pdf(doc, from_page=segment.start_page - 1, to_page=segment.end_page - 1)
            out.save(output_path)
            out.close()
            segment.output_file = str(output_path)

    def build_manifest(
        self,
        input_pdf: Path,
        working_pdf: Path,
        pages: list[PageInfo],
        boundaries: list[Boundary],
        segments: list[SplitSegment],
        dry_run: bool,
    ) -> dict[str, Any]:
        return {
            "input_pdf": str(input_pdf),
            "working_pdf": str(working_pdf) if working_pdf == input_pdf else None,
            "working_pdf_is_temporary": working_pdf != input_pdf,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "dry_run": dry_run,
            "page_count": len(pages),
            "max_pages": self.max_pages,
            "min_pages": self.min_pages,
            "ocr_mode": self.ocr_mode,
            "ai_mode": self.ai_mode,
            "ai_provider": self.ai_provider if self.ai_mode != "off" else None,
            "ai_model": ChatBoundaryAdvisor(self.ai_provider, self.ai_model, self.ai_base_url).model
            if self.ai_mode != "off"
            else None,
            "notes": self.notes,
            "image_like_pages": [page.page_number for page in pages if page.is_image_like],
            "toc_like_pages": [page.page_number for page in pages if page.is_toc_like],
            "boundaries": [asdict(boundary) for boundary in boundaries],
            "segments": [asdict(segment) for segment in segments],
        }


def summarize_manifest(manifest: dict[str, Any]) -> str:
    lines = [
        f"Pages: {manifest['page_count']}",
        f"Segments: {len(manifest['segments'])}",
        f"Max pages per segment: {manifest['max_pages']}",
    ]
    image_pages = manifest.get("image_like_pages") or []
    if image_pages:
        lines.append(f"Image-like pages needing OCR/review: {', '.join(map(str, image_pages[:20]))}")
        if len(image_pages) > 20:
            lines.append(f"... and {len(image_pages) - 20} more")
    if manifest.get("notes"):
        lines.append("Notes: " + "; ".join(manifest["notes"]))
    for segment in manifest["segments"]:
        lines.append(
            f"{segment['index']:03d}: p{segment['start_page']}-{segment['end_page']} "
            f"({segment['page_count']} pages) {segment['title']}"
        )
    return "\n".join(lines)


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Intelligently split a long PDF into chapter-like chunks with an optional OCR/AI pass."
    )
    parser.add_argument("input_pdf", type=Path, nargs="?", help="Input PDF path")
    parser.add_argument("--out", type=Path, default=Path("output"), help="Output directory")
    parser.add_argument("--max-pages", type=int, default=20, help="Maximum pages in each output PDF")
    parser.add_argument("--min-pages", type=int, default=3, help="Minimum pages before preferring a natural split")
    parser.add_argument(
        "--ocr",
        choices=["auto", "off", "ocrmypdf", "tesseract"],
        default="auto",
        help="OCR strategy. auto uses ocrmypdf/tesseract when available.",
    )
    parser.add_argument("--ocr-language", default="chi_sim+eng", help="OCR language, for example chi_sim+eng or eng")
    parser.add_argument(
        "--ai",
        choices=["auto", "off", "deepseek", "openai", "openai-compatible"],
        default="auto",
        help="AI boundary advisor. auto uses DeepSeek when DEEPSEEK_API_KEY is set.",
    )
    parser.add_argument(
        "--model",
        default=None,
        help="AI model name. DeepSeek defaults to DEEPSEEK_MODEL or deepseek-v4-flash.",
    )
    parser.add_argument(
        "--openai-model",
        dest="model",
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--base-url",
        default=None,
        help="Base URL for DeepSeek/OpenAI-compatible providers. DeepSeek defaults to https://api.deepseek.com.",
    )
    parser.add_argument("--ai-images", action="store_true", help="Send selected page images when the provider supports it.")
    parser.add_argument("--dry-run", action="store_true", help="Write manifest only; do not create split PDFs.")
    parser.add_argument("--check", action="store_true", help="Print runtime dependency and configuration checks.")
    return parser


def main(argv: Iterable[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    if args.check:
        print(format_runtime_checks(collect_runtime_checks()))
        return 0
    if args.input_pdf is None:
        build_arg_parser().error("input_pdf is required unless --check is used")
    splitter = SmartPDFSplitter(
        max_pages=args.max_pages,
        min_pages=args.min_pages,
        ocr_mode=args.ocr,
        ai_mode=args.ai,
        ocr_language=args.ocr_language,
        model=args.model,
        base_url=args.base_url,
        ai_images=args.ai_images,
    )
    manifest = splitter.split(args.input_pdf, args.out, dry_run=args.dry_run)
    print(summarize_manifest(manifest))
    print(f"Manifest: {(args.out / 'manifest.json').resolve()}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
