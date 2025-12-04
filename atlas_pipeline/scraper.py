"""Scraper for the AI Safety Failure Modes Atlas.

The scraper consumes the manifest and produces normalized text bodies
for each source. It relies on `web_utils` for HTTP, robots.txt, and
caching, and focuses on extracting main content from PDFs, HTML,
Markdown, and a local XLSX file.
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from typing import Dict, List, Optional

import pathlib

from bs4 import BeautifulSoup
from pypdf import PdfReader
import pandas as pd
import trafilatura

from .config import PipelineConfig
from .logging_utils import setup_logger
from .manifest import ManifestRow
from .web_utils import CachedResponse, fetch_with_cache


@dataclass
class ScrapedSource:
    """Represents the raw text extracted for a single manifest source.

    The `text` field contains the main body content, already stripped of
    obvious boilerplate like navigation bars where possible.
    """

    source_id: str
    text: str
    language: str


def _detect_language_heuristic(text: str) -> str:
    """Very small heuristic language detector.

    The dataset is expected to be primarily English, so we return
    "en" unless the text is clearly empty. This keeps the pipeline
    deterministic while leaving room for future improvements.
    """

    if not text.strip():
        return "unknown"
    return "en"


def _extract_main_content_html(html_bytes: bytes) -> str:
    """Extract the main textual content from an HTML document.

    Trafilatura is used first because it is tuned for article-style
    content and tends to remove boilerplate like menus and footers.
    If that fails, a conservative BeautifulSoup fallback is applied.
    """

    # Attempt article-style extraction with trafilatura.
    try:
        downloaded = trafilatura.extract(html_bytes, include_comments=False)
        if downloaded:
            return downloaded
    except Exception:
        pass

    # Fallback: remove obvious structural elements and join paragraph
    # and heading tags into a plain-text representation.
    soup = BeautifulSoup(html_bytes, "lxml")

    for selector in ["nav", "header", "footer", "aside", "form", "code", "pre"]:
        for element in soup.select(selector):
            element.decompose()

    pieces: List[str] = []
    for tag in soup.find_all(["p", "li", "h1", "h2", "h3", "h4"]):
        text = tag.get_text(" ", strip=True)
        if not text:
            continue
        pieces.append(text)
    return "\n".join(pieces)


def _extract_from_pdf(content: bytes) -> str:
    """Extract text from a PDF using PyPDF.

    The function walks each page and concatenates textual content,
    skipping pages that cause extraction issues while logging errors.
    """

    logger = setup_logger()
    reader = PdfReader(io.BytesIO(content))
    pieces: List[str] = []
    for index, page in enumerate(reader.pages):
        try:
            text = page.extract_text() or ""
        except Exception as exc:
            logger.warning("Failed to extract text from PDF page %s: %s", index, exc)
            continue
        if text.strip():
            pieces.append(text)
    return "\n".join(pieces)


def _extract_from_markdown(content: bytes) -> str:
    """Extract a plain-text body from a Markdown-like document.

    Code blocks and inline code markers are removed so that the
    resulting text focuses on natural-language descriptions.
    """

    raw = content.decode("utf-8", errors="ignore")

    lines: List[str] = []
    in_code_block = False
    for line in raw.splitlines():
        stripped = line.strip()
        if stripped.startswith("```"):
            in_code_block = not in_code_block
            continue
        if in_code_block:
            continue
        # Drop lines that look like code snippets with many symbols.
        if sum(c.isalpha() for c in stripped) < sum(not c.isalnum() for c in stripped):
            continue
        lines.append(stripped)

    text = "\n".join(lines)
    text = text.replace("`", "")
    return text


def _extract_from_xlsx(path: pathlib.Path) -> str:
    """Extract textual responses from the local XLSX file.

    All string-valued cells are concatenated into paragraph-like lines,
    preserving the original row order for a light notion of structure.
    """

    logger = setup_logger()
    if not path.exists():
        logger.info("XLSX path does not exist: %s", path)
        return ""

    try:
        df = pd.read_excel(path)
    except Exception as exc:
        logger.warning("Failed to read XLSX file %s: %s", path, exc)
        return ""

    pieces: List[str] = []
    for _, row in df.iterrows():
        cells: List[str] = []
        for value in row.tolist():
            if isinstance(value, str) and value.strip():
                cells.append(value.strip())
        if cells:
            pieces.append(" ".join(cells))

    return "\n".join(pieces)


def _extract_text_for_manifest_row(
    config: PipelineConfig,
    row: ManifestRow,
) -> ScrapedSource:
    """Extract text for a single manifest entry.

    The extraction strategy is determined by the source type and URL
    extension, with robust error handling to avoid failing the entire
    pipeline for individual problematic sources.
    """

    logger = setup_logger()
    url_or_path = row.url_or_path

    # Handle the special local XLSX case explicitly.
    if row.source_type == "local_survey" or not url_or_path.startswith("http"):
        text = _extract_from_xlsx(pathlib.Path(url_or_path))
        language = _detect_language_heuristic(text)
        return ScrapedSource(source_id=row.source_id, text=text, language=language)

    # Remote HTTP(S) sources.
    response: Optional[CachedResponse] = fetch_with_cache(config, url_or_path)
    if response is None or response.status_code != 200:
        logger.info("No usable HTTP response for %s", url_or_path)
        return ScrapedSource(source_id=row.source_id, text="", language="unknown")

    content = response.content
    lower = url_or_path.lower()

    if lower.endswith(".pdf"):
        text = _extract_from_pdf(content)
    elif any(lower.endswith(ext) for ext in (".md", ".markdown")):
        text = _extract_from_markdown(content)
    else:
        text = _extract_main_content_html(content)

    language = _detect_language_heuristic(text)
    return ScrapedSource(source_id=row.source_id, text=text, language=language)


def scrape_manifest(
    config: PipelineConfig,
    manifest_rows: List[ManifestRow],
) -> Dict[str, ScrapedSource]:
    """Scrape all manifest rows and return a mapping from ID to content.

    Errors are logged but do not raise, so the caller receives as much
    data as possible even when some sources fail.
    """

    logger = setup_logger()
    results: Dict[str, ScrapedSource] = {}

    for row in manifest_rows:
        logger.info("Scraping source %s (%s)", row.source_id, row.url_or_path)
        scraped = _extract_text_for_manifest_row(config, row)
        results[row.source_id] = scraped

    logger.info("Scraped %d sources", len(results))
    return results
