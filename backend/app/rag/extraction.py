"""Text extraction (PyMuPDF), cleaning and chunking."""
from __future__ import annotations

import re
from dataclasses import dataclass

from langchain_text_splitters import RecursiveCharacterTextSplitter


@dataclass
class Page:
    number: int  # 1-based page number (1 for plain-text documents)
    text: str


@dataclass
class Chunk:
    index: int
    page: int
    text: str


def extract_pdf_pages(data: bytes) -> list[Page]:
    """Text extraction with pypdf (pure Python, no native ML/layout dependencies -> small RAM footprint).
    Pages are processed one at a time so memory stays proportional to a single page."""
    import io

    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        raise ValueError("Password-protected PDFs are not supported")
    pages: list[Page] = []
    for i, page in enumerate(reader.pages):
        try:
            text = page.extract_text() or ""
        except Exception:  # noqa: BLE001 - a single malformed page must not fail the whole document
            text = ""
        pages.append(Page(number=i + 1, text=text))
    return pages


def extract_text_pages(data: bytes) -> list[Page]:
    text = data.decode("utf-8", errors="replace")
    return [Page(number=1, text=text)]


_PAGE_NUM_LINE = re.compile(r"^\s*(page\s*)?\d{1,4}(\s*(of|/)\s*\d{1,4})?\s*$", re.IGNORECASE)


def clean_text(text: str) -> str:
    text = text.replace("\x00", " ").replace("­", "")
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)  # de-hyphenate line breaks
    lines = [ln.rstrip() for ln in text.splitlines()]
    lines = [ln for ln in lines if not _PAGE_NUM_LINE.match(ln)]
    text = "\n".join(lines)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"(?<![.\n:;])\n(?!\n)", " ", text)  # join wrapped lines inside paragraphs
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def chunk_pages(pages: list[Page], chunk_size: int, overlap: int) -> list[Chunk]:
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size, chunk_overlap=overlap, separators=["\n\n", "\n", ". ", " ", ""]
    )
    chunks: list[Chunk] = []
    for page in pages:
        cleaned = clean_text(page.text)
        if len(cleaned) < 30:
            continue
        for piece in splitter.split_text(cleaned):
            piece = piece.strip()
            if len(piece) >= 30:
                chunks.append(Chunk(index=len(chunks), page=page.number, text=piece))
    return chunks
