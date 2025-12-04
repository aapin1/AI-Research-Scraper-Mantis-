"""HTTP and HTML helpers for the AI Safety Failure Modes Atlas pipeline.

These utilities are shared between the manifest generator and the
scraper so that behavior stays deterministic and easy to reason about.
"""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass
from typing import Optional

import pathlib
import urllib.parse
import urllib.robotparser

import requests
from bs4 import BeautifulSoup

from .config import PipelineConfig
from .logging_utils import setup_logger


@dataclass
class CachedResponse:
    """Container for HTTP responses cached on disk.

    The content is stored as bytes so that both text and binary payloads
    can be handled by higher-level components.
    """

    url: str
    status_code: int
    content: bytes
    from_cache: bool


def _cache_key(url: str) -> str:
    """Return a deterministic cache key for a URL.

    A stable SHA256 hash keeps filenames short while avoiding collisions
    for the small number of URLs used in this pipeline.
    """

    digest = hashlib.sha256(url.encode("utf-8")).hexdigest()
    return digest


def _cache_path(config: PipelineConfig, url: str) -> pathlib.Path:
    """Compute the on-disk cache path for a given URL.

    The cache directory is derived from the pipeline configuration, so
    different runs against different roots never conflict.
    """

    key = _cache_key(url)
    return config.cache_dir / f"{key}.bin"


def _ensure_dirs(config: PipelineConfig) -> None:
    """Ensure that cache and data directories exist.

    Directories are created lazily so that importing this module has no
    side effects. This function is called by public helpers before any
    file operations.
    """

    config.cache_dir.mkdir(parents=True, exist_ok=True)
    config.data_dir.mkdir(parents=True, exist_ok=True)
    config.output_dir.mkdir(parents=True, exist_ok=True)


def _robots_parser(url: str) -> Optional[urllib.robotparser.RobotFileParser]:
    """Return a robots.txt parser for the URL's origin, or None on error.

    Failures to fetch robots.txt are treated as allowing access, but
    a best-effort attempt is made to respect publisher preferences.
    """

    parsed = urllib.parse.urlparse(url)
    robots_url = urllib.parse.urlunparse(
        (parsed.scheme, parsed.netloc, "/robots.txt", "", "", "")
    )
    parser = urllib.robotparser.RobotFileParser()
    try:
        parser.set_url(robots_url)
        parser.read()
    except Exception:
        return None
    return parser


def allowed_by_robots(url: str, user_agent: str = "atlas-bot") -> bool:
    """Return True if the URL is allowed by robots.txt for the user agent.

    If robots.txt cannot be fetched or parsed, the function conservatively
    returns True rather than failing the entire pipeline.
    """

    parser = _robots_parser(url)
    if parser is None:
        return True
    try:
        return parser.can_fetch(user_agent, url)
    except Exception:
        return True


def fetch_with_cache(
    config: PipelineConfig,
    url: str,
    user_agent: str = "atlas-bot",
    timeout_seconds: int = 20,
    sleep_seconds: float = 0.5,
) -> Optional[CachedResponse]:
    """Fetch a URL with simple on-disk caching and robots.txt checks.

    The function returns a CachedResponse or None on unrecoverable error.
    This keeps callers simple and lets them skip problematic sources
    while continuing the rest of the pipeline.
    """

    logger = setup_logger()
    _ensure_dirs(config)

    if not allowed_by_robots(url, user_agent=user_agent):
        logger.info("Skipping URL disallowed by robots.txt: %s", url)
        return None

    cache_path = _cache_path(config, url)
    if cache_path.exists():
        try:
            content = cache_path.read_bytes()
        except Exception as exc:
            logger.warning("Failed to read cache for %s: %s", url, exc)
        else:
            return CachedResponse(url=url, status_code=200, content=content, from_cache=True)

    headers = {"User-Agent": user_agent}
    try:
        time.sleep(sleep_seconds)
        response = requests.get(url, headers=headers, timeout=timeout_seconds)
    except Exception as exc:
        logger.warning("HTTP error for %s: %s", url, exc)
        return None

    if response.status_code != 200:
        logger.info("Non-200 status %s for %s", response.status_code, url)
        return CachedResponse(
            url=url,
            status_code=response.status_code,
            content=response.content or b"",
            from_cache=False,
        )

    try:
        cache_path.write_bytes(response.content)
    except Exception as exc:
        logger.warning("Failed to write cache for %s: %s", url, exc)

    return CachedResponse(
        url=url,
        status_code=response.status_code,
        content=response.content,
        from_cache=False,
    )


def parse_html_links(html_bytes: bytes, base_url: str) -> list[str]:
    """Extract absolute links from an HTML document.

    Only HTTP(S) URLs are returned, and fragment identifiers are
    stripped to keep the manifest more canonical.
    """

    soup = BeautifulSoup(html_bytes, "lxml")
    links: list[str] = []
    for tag in soup.find_all("a"):
        href = tag.get("href")
        if not href:
            continue
        absolute = urllib.parse.urljoin(base_url, href)
        parsed = urllib.parse.urlparse(absolute)
        if parsed.scheme not in {"http", "https"}:
            continue
        cleaned = urllib.parse.urlunparse(
            (parsed.scheme, parsed.netloc, parsed.path, parsed.params, parsed.query, "")
        )
        links.append(cleaned)
    # Deduplicate while preserving order deterministically.
    seen: set[str] = set()
    unique_links: list[str] = []
    for link in links:
        if link in seen:
            continue
        seen.add(link)
        unique_links.append(link)
    return unique_links
