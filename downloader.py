"""Adapter: saves PDFs to disk as downloads/<search-folder>/<arxiv-id> - <title>.pdf.

Implements the Downloader port from domain.py.
"""
from __future__ import annotations

import time
import urllib.request
from pathlib import Path

from domain import ArxivPaper

USER_AGENT = "arxiv-triage-student-project/1.0"


class FileDownloader:
    def __init__(self, root: str | Path = "downloads", delay_seconds: float = 1.0) -> None:
        self.root = Path(root)
        self.delay_seconds = delay_seconds  # be polite to arxiv.org between files

    def path_for(self, folder: str, paper: ArxivPaper) -> Path:
        return self.root / folder / paper.file_name

    def exists(self, folder: str, paper: ArxivPaper) -> bool:
        return self.path_for(folder, paper).exists()

    def download(self, folder: str, paper: ArxivPaper) -> str:
        target = self.path_for(folder, paper)
        target.parent.mkdir(parents=True, exist_ok=True)
        request = urllib.request.Request(paper.pdf_url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(request, timeout=60) as response:
            data = response.read()
        if not data.startswith(b"%PDF"):
            raise RuntimeError("arXiv did not return a PDF")
        tmp = target.with_suffix(".part")
        tmp.write_bytes(data)
        tmp.rename(target)
        time.sleep(self.delay_seconds)
        return str(target)
