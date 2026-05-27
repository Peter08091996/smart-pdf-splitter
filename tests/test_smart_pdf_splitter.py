import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import fitz
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from smart_pdf_splitter import (  # noqa: E402
    SmartPDFSplitter,
    collect_runtime_checks,
    format_runtime_checks,
    load_app_config,
    save_app_config,
)


def make_text_pdf(path: Path, page_count: int, headings: dict[int, str], toc: bool = False) -> None:
    doc = fitz.open()
    for page_number in range(1, page_count + 1):
        page = doc.new_page(width=595, height=842)
        heading = headings.get(page_number)
        y = 76
        if heading:
            page.insert_text((72, y), heading, fontsize=24, fontname="helv")
            y += 52
        body = (
            f"This is body text for page {page_number}. "
            "It contains enough words for the splitter to see a normal text layer. "
            "The quick brown fox jumps over the lazy dog. "
        ) * 4
        page.insert_textbox(fitz.Rect(72, y, 523, 760), body, fontsize=11, fontname="helv")
        page.insert_text((292, 805), str(page_number), fontsize=9, fontname="helv")
    if toc:
        doc.set_toc([[1, title, page_number] for page_number, title in headings.items()])
    doc.save(path)
    doc.close()


def make_image_pdf(path: Path) -> None:
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    image = Image.new("RGB", (800, 500), "white")
    draw = ImageDraw.Draw(image)
    draw.text((80, 100), "Chapter 1 Image Page", fill="black")
    image_path = path.with_suffix(".png")
    image.save(image_path)
    page.insert_image(fitz.Rect(60, 100, 535, 397), filename=str(image_path))
    doc.save(path)
    doc.close()


class SmartPDFSplitterTests(unittest.TestCase):
    def test_toc_boundaries_create_expected_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            pdf = tmp_path / "toc.pdf"
            out = tmp_path / "out"
            make_text_pdf(
                pdf,
                45,
                {
                    1: "Chapter 1 Introduction",
                    10: "Chapter 2 Methods",
                    30: "Chapter 3 Results",
                },
                toc=True,
            )

            manifest = SmartPDFSplitter(max_pages=20, ai_mode="off", ocr_mode="off").split(pdf, out)

            ranges = [(item["start_page"], item["end_page"]) for item in manifest["segments"]]
            self.assertEqual(ranges, [(1, 9), (10, 29), (30, 45)])
            self.assertTrue((out / "manifest.json").exists())
            for item in manifest["segments"]:
                self.assertLessEqual(item["page_count"], 20)
                self.assertTrue(Path(item["output_file"]).exists())

    def test_layout_headings_work_without_toc(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            pdf = tmp_path / "layout.pdf"
            out = tmp_path / "out"
            make_text_pdf(
                pdf,
                40,
                {
                    1: "Chapter 1 Introduction",
                    18: "Chapter 2 Methods",
                    34: "Chapter 3 Results",
                },
                toc=False,
            )

            manifest = SmartPDFSplitter(max_pages=20, ai_mode="off", ocr_mode="off").split(pdf, out)

            boundary_pages = [item["page_number"] for item in manifest["boundaries"]]
            self.assertEqual(boundary_pages, [1, 18, 34])
            ranges = [(item["start_page"], item["end_page"]) for item in manifest["segments"]]
            self.assertEqual(ranges, [(1, 17), (18, 33), (34, 40)])

    def test_long_document_falls_back_to_hard_twenty_page_chunks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            pdf = tmp_path / "long.pdf"
            out = tmp_path / "out"
            make_text_pdf(pdf, 43, {1: "Chapter 1 Everything"}, toc=False)

            manifest = SmartPDFSplitter(max_pages=20, ai_mode="off", ocr_mode="off").split(pdf, out)

            ranges = [(item["start_page"], item["end_page"]) for item in manifest["segments"]]
            self.assertEqual(ranges, [(1, 20), (21, 40), (41, 43)])
            self.assertTrue(all(item["page_count"] <= 20 for item in manifest["segments"]))

    def test_image_only_page_is_reported_for_ocr_or_review(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            pdf = tmp_path / "image.pdf"
            out = tmp_path / "out"
            make_image_pdf(pdf)

            manifest = SmartPDFSplitter(max_pages=20, ai_mode="off", ocr_mode="off").split(pdf, out)

            self.assertEqual(manifest["image_like_pages"], [1])
            self.assertEqual([(item["start_page"], item["end_page"]) for item in manifest["segments"]], [(1, 1)])

    def test_default_ai_provider_is_deepseek_and_skips_without_key(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            pdf = tmp_path / "default_ai.pdf"
            out = tmp_path / "out"
            make_text_pdf(pdf, 3, {1: "Chapter 1 Intro"}, toc=False)

            with patch.dict("os.environ", {"DEEPSEEK_API_KEY": "", "OPENAI_API_KEY": ""}, clear=False):
                manifest = SmartPDFSplitter(max_pages=20, ocr_mode="off").split(pdf, out)

            self.assertEqual(manifest["ai_provider"], "deepseek")
            self.assertEqual(manifest["ai_model"], "deepseek-v4-flash")
            self.assertIn("DEEPSEEK_API_KEY", "; ".join(manifest["notes"]))

    def test_runtime_check_report_includes_core_dependencies(self) -> None:
        checks = collect_runtime_checks()
        report = format_runtime_checks(checks)

        names = {check.name for check in checks}
        self.assertIn("Python", names)
        self.assertIn("PyMuPDF", names)
        self.assertIn("DeepSeek API Key", names)
        self.assertIn("Smart PDF Splitter", report)

    def test_app_config_round_trips_through_config_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            config_dir = Path(tmp) / "config"

            with patch("smart_pdf_splitter.user_config_dir", return_value=config_dir):
                path = save_app_config({"max_pages": 20, "ai_provider": "deepseek"})
                loaded = load_app_config()

            self.assertEqual(path, config_dir / "config.json")
            self.assertEqual(loaded["max_pages"], 20)
            self.assertEqual(loaded["ai_provider"], "deepseek")


if __name__ == "__main__":
    unittest.main()
