"""Print the book to PDF with a Chromium-based browser that is already installed.

Chrome, Edge and Chromium can print a page to PDF without a window
(`--headless --print-to-pdf`), so no PDF library or extra download is needed.
The page is first rendered in its print layout (light colors, A4, a title page,
each chapter on a new page, page numbers, chart tables shown in full).
Citations stay clickable links to the sources at the back.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

BROWSER_ENV = "CHRONICLE_BROWSER"

KNOWN_PATHS = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
]
COMMANDS = ["chrome", "google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "msedge",
            "microsoft-edge"]  # fmt: skip


class PdfError(RuntimeError):
    """No browser could be found, or printing failed."""


def find_browser(explicit: str | Path | None = None) -> Path:
    """The browser given, else $CHRONICLE_BROWSER, else the first Chrome, Edge or Chromium found."""
    for candidate in (explicit, os.environ.get(BROWSER_ENV)):
        if candidate:
            path = Path(candidate)
            if path.is_file():
                return path
            raise PdfError(f"browser not found: {path}")
    for name in COMMANDS:
        found = shutil.which(name)
        if found:
            return Path(found)
    for known in KNOWN_PATHS:
        if Path(known).is_file():
            return Path(known)
    raise PdfError(
        "making a PDF needs Chrome, Edge or Chromium. Install one, or point to it with --browser "
        f"or the {BROWSER_ENV} environment variable."
    )


def html_to_pdf(html: str, out: Path, browser: Path, timeout: int = 180) -> None:
    out = out.resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="chronicle-pdf-") as tmp:
        page = Path(tmp) / "book.html"
        page.write_text(html, encoding="utf-8")
        target = Path(tmp) / "book.pdf"
        command = [
            str(browser),
            "--headless=new",
            "--disable-gpu",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-extensions",
            f"--user-data-dir={Path(tmp) / 'profile'}",  # never touches the user's own browser profile
            "--no-pdf-header-footer",
            f"--print-to-pdf={target}",
            page.as_uri(),
        ]
        try:
            subprocess.run(command, check=False, capture_output=True, timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            raise PdfError(f"the browser did not finish printing within {timeout} seconds") from exc
        if not target.is_file() or target.read_bytes()[:5] != b"%PDF-":
            raise PdfError(f"the browser did not produce a PDF ({browser.name})")
        shutil.move(str(target), out)
