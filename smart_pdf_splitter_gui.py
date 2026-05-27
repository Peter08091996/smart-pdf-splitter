#!/usr/bin/env python3
from __future__ import annotations

import os
import queue
import threading
import traceback
from pathlib import Path
from tkinter import (
    BooleanVar,
    Button,
    Checkbutton,
    Entry,
    Frame,
    Label,
    LabelFrame,
    OptionMenu,
    Spinbox,
    StringVar,
    Tk,
    filedialog,
    messagebox,
)
from tkinter.scrolledtext import ScrolledText

from smart_pdf_splitter import (
    APP_DISPLAY_NAME,
    APP_VERSION,
    SmartPDFSplitter,
    api_key_env_for_provider,
    collect_runtime_checks,
    config_file_path,
    format_runtime_checks,
    load_app_config,
    save_app_config,
    summarize_manifest,
)


AI_PROVIDER_DEFAULTS = {
    "auto": "deepseek-v4-flash",
    "deepseek": "deepseek-v4-flash",
    "openai": "gpt-4o-mini",
    "openai-compatible": "",
    "off": "",
}


class SmartPDFSplitterApp:
    def __init__(self, root: Tk) -> None:
        self.root = root
        self.root.title(f"{APP_DISPLAY_NAME} {APP_VERSION}")
        self.root.minsize(820, 680)

        self.config = load_app_config()
        self.events: queue.Queue[tuple[str, str]] = queue.Queue()
        self.worker: threading.Thread | None = None

        self.input_pdf = StringVar(value=self.config.get("input_pdf", ""))
        self.output_dir = StringVar(value=self.config.get("output_dir", ""))
        self.max_pages = StringVar(value=str(self.config.get("max_pages", 20)))
        self.min_pages = StringVar(value=str(self.config.get("min_pages", 3)))
        self.ocr_mode = StringVar(value=self.config.get("ocr_mode", "auto"))
        self.ocr_language = StringVar(value=self.config.get("ocr_language", "chi_sim+eng"))
        self.ai_provider = StringVar(value=self.config.get("ai_provider", "auto"))
        self.model = StringVar(value=self.config.get("model", AI_PROVIDER_DEFAULTS["auto"]))
        self.base_url = StringVar(value=self.config.get("base_url", ""))
        self.api_key = StringVar(value=self.config.get("api_key", ""))
        self.save_key = BooleanVar(value=bool(self.config.get("save_key", False)))
        self.ai_images = BooleanVar(value=bool(self.config.get("ai_images", False)))
        self.dry_run = BooleanVar(value=bool(self.config.get("dry_run", False)))

        self.status = StringVar(value="Ready")

        self._build_ui()
        self._wire_events()
        self._log(format_runtime_checks(collect_runtime_checks()))
        self.root.after(100, self._poll_events)

    def _build_ui(self) -> None:
        pad = {"padx": 10, "pady": 6}

        title = Label(self.root, text=APP_DISPLAY_NAME, font=("TkDefaultFont", 18, "bold"))
        title.pack(anchor="w", padx=16, pady=(14, 2))
        subtitle = Label(self.root, text="自动识别目录、标题、图片页和 OCR 需求，按章节拆分长 PDF。")
        subtitle.pack(anchor="w", padx=16, pady=(0, 8))

        files = LabelFrame(self.root, text="文件")
        files.pack(fill="x", **pad)
        files.columnconfigure(1, weight=1)

        Label(files, text="PDF").grid(row=0, column=0, sticky="w", padx=8, pady=6)
        Entry(files, textvariable=self.input_pdf).grid(row=0, column=1, sticky="ew", padx=8, pady=6)
        Button(files, text="选择...", command=self._choose_pdf).grid(row=0, column=2, padx=8, pady=6)

        Label(files, text="输出目录").grid(row=1, column=0, sticky="w", padx=8, pady=6)
        Entry(files, textvariable=self.output_dir).grid(row=1, column=1, sticky="ew", padx=8, pady=6)
        Button(files, text="选择...", command=self._choose_output_dir).grid(row=1, column=2, padx=8, pady=6)

        options = LabelFrame(self.root, text="切分和 OCR")
        options.pack(fill="x", **pad)
        for col in range(6):
            options.columnconfigure(col, weight=1)

        Label(options, text="每份最多页数").grid(row=0, column=0, sticky="w", padx=8, pady=6)
        Spinbox(options, from_=1, to=200, textvariable=self.max_pages, width=8).grid(row=0, column=1, sticky="w", padx=8, pady=6)
        Label(options, text="自然断点最小页数").grid(row=0, column=2, sticky="w", padx=8, pady=6)
        Spinbox(options, from_=1, to=50, textvariable=self.min_pages, width=8).grid(row=0, column=3, sticky="w", padx=8, pady=6)
        Checkbutton(options, text="只预览", variable=self.dry_run).grid(row=0, column=4, sticky="w", padx=8, pady=6)

        Label(options, text="OCR").grid(row=1, column=0, sticky="w", padx=8, pady=6)
        OptionMenu(options, self.ocr_mode, "auto", "off", "ocrmypdf", "tesseract").grid(
            row=1, column=1, sticky="w", padx=8, pady=6
        )
        Label(options, text="OCR 语言").grid(row=1, column=2, sticky="w", padx=8, pady=6)
        Entry(options, textvariable=self.ocr_language, width=18).grid(row=1, column=3, sticky="w", padx=8, pady=6)

        ai = LabelFrame(self.root, text="AI 辅助")
        ai.pack(fill="x", **pad)
        ai.columnconfigure(1, weight=1)
        ai.columnconfigure(3, weight=1)

        Label(ai, text="提供商").grid(row=0, column=0, sticky="w", padx=8, pady=6)
        OptionMenu(ai, self.ai_provider, "auto", "off", "deepseek", "openai", "openai-compatible").grid(
            row=0, column=1, sticky="w", padx=8, pady=6
        )
        Label(ai, text="模型").grid(row=0, column=2, sticky="w", padx=8, pady=6)
        Entry(ai, textvariable=self.model).grid(row=0, column=3, sticky="ew", padx=8, pady=6)

        Label(ai, text="Base URL").grid(row=1, column=0, sticky="w", padx=8, pady=6)
        Entry(ai, textvariable=self.base_url).grid(row=1, column=1, sticky="ew", padx=8, pady=6)
        Checkbutton(ai, text="发送页面截图", variable=self.ai_images).grid(row=1, column=2, sticky="w", padx=8, pady=6)

        Label(ai, text="API Key").grid(row=2, column=0, sticky="w", padx=8, pady=6)
        Entry(ai, textvariable=self.api_key, show="*").grid(row=2, column=1, columnspan=2, sticky="ew", padx=8, pady=6)
        Checkbutton(ai, text="保存到本机配置", variable=self.save_key).grid(row=2, column=3, sticky="w", padx=8, pady=6)

        actions = Frame(self.root)
        actions.pack(fill="x", padx=10, pady=4)
        self.start_button = Button(actions, text="开始拆分", command=self._start_split, width=14)
        self.start_button.pack(side="left", padx=6)
        Button(actions, text="运行自检", command=self._run_check, width=14).pack(side="left", padx=6)
        Button(actions, text="保存配置", command=self._save_config, width=14).pack(side="left", padx=6)
        Label(actions, textvariable=self.status).pack(side="right", padx=6)

        log_frame = LabelFrame(self.root, text="日志")
        log_frame.pack(fill="both", expand=True, **pad)
        self.log = ScrolledText(log_frame, height=16, wrap="word")
        self.log.pack(fill="both", expand=True, padx=8, pady=8)

    def _wire_events(self) -> None:
        self.ai_provider.trace_add("write", self._provider_changed)

    def _provider_changed(self, *_args: object) -> None:
        provider = self.ai_provider.get()
        default = AI_PROVIDER_DEFAULTS.get(provider, "")
        if not self.model.get().strip() or self.model.get() in AI_PROVIDER_DEFAULTS.values():
            self.model.set(default)

    def _choose_pdf(self) -> None:
        path = filedialog.askopenfilename(title="选择 PDF", filetypes=[("PDF files", "*.pdf"), ("All files", "*.*")])
        if not path:
            return
        self.input_pdf.set(path)
        if not self.output_dir.get():
            self.output_dir.set(str(Path(path).with_suffix("").parent / "split_output"))

    def _choose_output_dir(self) -> None:
        path = filedialog.askdirectory(title="选择输出目录")
        if path:
            self.output_dir.set(path)

    def _run_check(self) -> None:
        self._log("")
        self._log(format_runtime_checks(collect_runtime_checks()))

    def _save_config(self) -> None:
        config = {
            "input_pdf": self.input_pdf.get(),
            "output_dir": self.output_dir.get(),
            "max_pages": self._int_value(self.max_pages, 20),
            "min_pages": self._int_value(self.min_pages, 3),
            "ocr_mode": self.ocr_mode.get(),
            "ocr_language": self.ocr_language.get(),
            "ai_provider": self.ai_provider.get(),
            "model": self.model.get(),
            "base_url": self.base_url.get(),
            "ai_images": self.ai_images.get(),
            "dry_run": self.dry_run.get(),
            "save_key": self.save_key.get(),
        }
        if self.save_key.get():
            config["api_key"] = self.api_key.get()
        path = save_app_config(config)
        self._log(f"配置已保存: {path}")

    def _start_split(self) -> None:
        if self.worker and self.worker.is_alive():
            messagebox.showinfo(APP_DISPLAY_NAME, "正在处理，请稍等。")
            return
        try:
            input_pdf = Path(self.input_pdf.get()).expanduser()
            output_text = self.output_dir.get().strip()
            if not input_pdf.exists():
                raise ValueError("请选择存在的 PDF 文件。")
            if not output_text:
                raise ValueError("请选择输出目录。")
            output_dir = Path(output_text).expanduser()
            max_pages = self._int_value(self.max_pages, 20)
            min_pages = self._int_value(self.min_pages, 3)
            if max_pages < 1 or min_pages < 1:
                raise ValueError("页数必须大于 0。")
        except Exception as exc:
            messagebox.showerror(APP_DISPLAY_NAME, str(exc))
            return

        self._apply_api_key()
        self._save_config()
        self.status.set("Running...")
        self.start_button.configure(state="disabled")
        self._log("")
        self._log(f"开始处理: {input_pdf}")

        self.worker = threading.Thread(
            target=self._split_worker,
            args=(input_pdf, output_dir, max_pages, min_pages),
            daemon=True,
        )
        self.worker.start()

    def _split_worker(self, input_pdf: Path, output_dir: Path, max_pages: int, min_pages: int) -> None:
        try:
            splitter = SmartPDFSplitter(
                max_pages=max_pages,
                min_pages=min_pages,
                ocr_mode=self.ocr_mode.get(),
                ai_mode=self.ai_provider.get(),
                ocr_language=self.ocr_language.get(),
                model=self.model.get().strip() or None,
                base_url=self.base_url.get().strip() or None,
                ai_images=self.ai_images.get(),
            )
            manifest = splitter.split(input_pdf, output_dir, dry_run=self.dry_run.get())
            self.events.put(("log", summarize_manifest(manifest)))
            self.events.put(("done", f"完成。manifest: {output_dir / 'manifest.json'}"))
        except Exception:
            self.events.put(("error", traceback.format_exc()))

    def _poll_events(self) -> None:
        try:
            while True:
                kind, message = self.events.get_nowait()
                if kind == "log":
                    self._log(message)
                elif kind == "done":
                    self._log(message)
                    self.status.set("Done")
                    self.start_button.configure(state="normal")
                    messagebox.showinfo(APP_DISPLAY_NAME, message)
                elif kind == "error":
                    self._log(message)
                    self.status.set("Error")
                    self.start_button.configure(state="normal")
                    messagebox.showerror(APP_DISPLAY_NAME, "处理失败，详情见日志。")
        except queue.Empty:
            pass
        self.root.after(100, self._poll_events)

    def _apply_api_key(self) -> None:
        provider = self.ai_provider.get()
        key = self.api_key.get().strip()
        if key:
            os.environ[api_key_env_for_provider(provider)] = key

    def _log(self, message: str) -> None:
        self.log.insert("end", message + "\n")
        self.log.see("end")

    @staticmethod
    def _int_value(variable: StringVar, default: int) -> int:
        value = variable.get().strip()
        return int(value) if value else default


def main() -> None:
    root = Tk()
    SmartPDFSplitterApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
