"""Manifest generation for the AI Safety Failure Modes Atlas.

The manifest enumerates candidate sources across research papers,
technical blog posts, evaluation reports, governance documents, and
one local XLSX file. It is built automatically from curated seed URLs
by crawling direct links to PDFs and HTML posts.
"""

from __future__ import annotations

import csv
import dataclasses
from dataclasses import dataclass
from typing import Iterable, List, Optional

import pathlib
import re
import urllib.parse

import tldextract

from .config import PipelineConfig
from .logging_utils import setup_logger
from .web_utils import CachedResponse, fetch_with_cache, parse_html_links


@dataclass
class ManifestRow:
    """Single row in the manifest describing one source.

    All fields are stored as plain strings so they can be written
    directly to CSV without additional transformation logic.
    """

    source_id: str
    source_type: str
    url_or_path: str
    org: str
    year: str
    primary_failure_modes: str
    secondary_tags: str
    source_title: str
    notes: str


@dataclasses.dataclass
class SeedConfig:
    """Configuration for a manifest seed URL used during crawling.

    Each seed is associated with an organization, a high-level type,
    and default tags capturing expected failure modes.
    """

    seed_id: str
    url: str
    org: str
    default_source_type: str
    default_primary_failure_modes: str
    default_secondary_tags: str
    notes: str
    max_links: int = 10


_MANIFEST_FIELDS = [
    "source_id",
    "source_type",
    "url_or_path",
    "org",
    "year",
    "primary_failure_modes",
    "secondary_tags",
    "source_title",
    "notes",
]


def _seed_configs() -> list[SeedConfig]:
    """Return a curated list of seed URLs for manifest construction.

    The seeds are chosen to cover major AI safety organizations and
    topics such as alignment, misgeneralization, interpretability,
    evaluations, and governance.
    """

    seeds: list[SeedConfig] = [
        SeedConfig(
            seed_id="openai_alignment_blog",
            url="https://openai.com/research",
            org="OpenAI",
            default_source_type="paper_or_blog",
            default_primary_failure_modes="reward_misspecification, misalignment, deceptive_alignment",
            default_secondary_tags="alignment, evaluations, system_behaviour",
            notes="OpenAI research index with safety-relevant posts.",
            max_links=15,
        ),
        SeedConfig(
            seed_id="anthropic_safety",
            url="https://www.anthropic.com/research",
            org="Anthropic",
            default_source_type="paper_or_blog",
            default_primary_failure_modes="deceptive_alignment, goal_misgeneralization, oversight_failures",
            default_secondary_tags="constitutional_ai, evaluations, interpretability",
            notes="Anthropic research index with alignment and interpretability work.",
            max_links=15,
        ),
        SeedConfig(
            seed_id="deepmind_safety",
            url="https://deepmind.google/discover/blog",
            org="DeepMind",
            default_source_type="paper_or_blog",
            default_primary_failure_modes="reward_misoptimization, robustness_failures",
            default_secondary_tags="safety, robustness, evaluation",
            notes="DeepMind blog including safety and evaluation posts.",
            max_links=12,
        ),
        SeedConfig(
            seed_id="redwood_research",
            url="https://www.redwoodresearch.org/publications",
            org="Redwood Research",
            default_source_type="paper_or_blog",
            default_primary_failure_modes="adversarial_examples, oversight_failures",
            default_secondary_tags="red_teaming, experiments, interpretability",
            notes="Redwood Research alignment and robustness work.",
            max_links=10,
        ),
        SeedConfig(
            seed_id="arc_evals",
            url="https://evals.alignment.org/",
            org="ARC Evals",
            default_source_type="evaluation_report",
            default_primary_failure_modes="capability_misuse, deception, tool_misuse",
            default_secondary_tags="evals, risk_assessment, benchmarks",
            notes="ARC Evals descriptions and benchmark writeups.",
            max_links=12,
        ),
        SeedConfig(
            seed_id="chai_berkeley",
            url="https://humancompatible.ai/publications",
            org="CHAI",
            default_source_type="paper",
            default_primary_failure_modes="corrigibility, specification_gaming",
            default_secondary_tags="alignment, theory, empirical",
            notes="CHAI publications related to human-compatible AI.",
            max_links=10,
        ),
        SeedConfig(
            seed_id="neel_nanda",
            url="https://www.neelnanda.io/blog",
            org="Neel Nanda",
            default_source_type="interpretability_blog",
            default_primary_failure_modes="mechanistic_failures, internal_optimization",
            default_secondary_tags="circuits, interpretability, case_studies",
            notes="Mechanistic interpretability and related safety posts.",
            max_links=12,
        ),
        SeedConfig(
            seed_id="governance_overview",
            url="https://www.hiig.de/en/the-eu-ai-act/",
            org="EU",
            default_source_type="governance",
            default_primary_failure_modes="governance_gaps, oversight_failures",
            default_secondary_tags="policy, regulation, risk_mitigation",
            notes="High-level explanations of the EU AI Act.",
            max_links=5,
        ),
        SeedConfig(
            seed_id="us_exec_order",
            url="https://www.whitehouse.gov/briefing-room/presidential-actions/2023/10/30/executive-order-on-safe-secure-and-trustworthy-artificial-intelligence/",
            org="US_Government",
            default_source_type="governance",
            default_primary_failure_modes="governance_gaps, systemic_risk",
            default_secondary_tags="policy, risk_mitigation, governance",
            notes="US Executive Order on AI safety and security.",
            max_links=5,
        ),
    ]
    return seeds


def _infer_year_from_url_or_title(url: str, title: str) -> str:
    """Attempt to infer a four-digit year from a URL or title.

    If no plausible year is found, an empty string is returned so that
    the CSV schema remains consistent without guessing.
    """

    candidates: list[str] = []
    for text in (url, title):
        matches = re.findall(r"(20[0-9]{2}|19[0-9]{2})", text)
        candidates.extend(matches)
    if not candidates:
        return ""
    # Deterministic choice: use the earliest year found.
    candidates_sorted = sorted(set(candidates))
    return candidates_sorted[0]


def _extract_title_from_url(url: str) -> str:
    """Derive a human-readable title fallback from a URL path.

    If no better metadata is available during manifest generation, this
    function converts the URL slug into a simple space-separated title.
    """

    parsed = urllib.parse.urlparse(url)
    slug = pathlib.Path(parsed.path).stem
    if not slug:
        return url
    slug = slug.replace("-", " ").replace("_", " ")
    return slug.strip().title()


def _classify_source_type(seed: SeedConfig, url: str) -> str:
    """Classify a source type based on the seed and file extension.

    This keeps types reasonably stable so that downstream analysis can
    filter by papers, blogs, evaluations, and governance documents.
    """

    lower = url.lower()
    if lower.endswith(".pdf"):
        if "eval" in lower or "benchmark" in lower:
            return "evaluation_report"
        if "policy" in lower or "regulation" in lower or "act" in lower:
            return "governance"
        return "paper"
    if any(lower.endswith(ext) for ext in (".md", ".markdown")):
        if "interpret" in lower or "circuit" in lower:
            return "interpretability_blog"
        return "technical_blog"
    if any(lower.endswith(ext) for ext in (".html", ".htm", "/")):
        if "eval" in lower or "benchmark" in lower:
            return "evaluation_report"
        if "policy" in lower or "govern" in lower or "act" in lower:
            return "governance"
        if "blog" in lower or "post" in lower:
            return "technical_blog"
    return seed.default_source_type


def _normalize_org_from_url(url: str, fallback: str) -> str:
    """Infer an organization name from the URL's registered domain.

    The seed's organization string is used as a fallback when the
    domain-based heuristic does not add useful information.
    """

    extracted = tldextract.extract(url)
    if not extracted.registered_domain:
        return fallback
    domain = extracted.registered_domain
    if "openai" in domain:
        return "OpenAI"
    if "anthropic" in domain:
        return "Anthropic"
    if "deepmind" in domain or "google" in domain:
        return "DeepMind"
    if "alignment" in domain and "arc" in domain:
        return "ARC Evals"
    if "humancompatible" in domain:
        return "CHAI"
    if "neelnanda" in domain or "neel-nanda" in domain:
        return "Neel Nanda"
    if "whitehouse" in domain or "white-house" in domain:
        return "US_Government"
    if "eu" == extracted.suffix or "europa" in domain:
        return "EU"
    return fallback


def _filter_links_for_seed(seed: SeedConfig, links: Iterable[str]) -> list[str]:
    """Filter and truncate a list of links for a particular seed.

    Only links on the same registered domain are kept, and query
    parameters are preserved to avoid accidentally collapsing distinct
    resources.
    """

    seed_domain = tldextract.extract(seed.url).registered_domain
    kept: list[str] = []
    for link in links:
        domain = tldextract.extract(link).registered_domain
        if not domain or domain != seed_domain:
            continue
        kept.append(link)
    # Deterministic truncation in original order.
    return kept[: seed.max_links]


def _build_rows_from_seed(
    config: PipelineConfig,
    seed: SeedConfig,
    next_id_start: int,
) -> list[ManifestRow]:
    """Crawl a seed URL and build manifest rows for its direct links.

    Errors while fetching or parsing a seed are logged and result in an
    empty list, allowing the overall manifest generation to proceed.
    """

    logger = setup_logger()
    logger.info("Processing seed %s (%s)", seed.seed_id, seed.url)

    response: Optional[CachedResponse] = fetch_with_cache(config, seed.url)
    if response is None or response.status_code != 200:
        logger.info("Skipping seed %s due to HTTP status", seed.seed_id)
        return []

    links = parse_html_links(response.content, seed.url)
    filtered_links = _filter_links_for_seed(seed, links)

    rows: list[ManifestRow] = []
    current_id = next_id_start

    for link in filtered_links:
        source_type = _classify_source_type(seed, link)
        org = _normalize_org_from_url(link, seed.org)
        title = _extract_title_from_url(link)
        year = _infer_year_from_url_or_title(link, title)

        row = ManifestRow(
            source_id=f"src_{current_id:04d}",
            source_type=source_type,
            url_or_path=link,
            org=org,
            year=year,
            primary_failure_modes=seed.default_primary_failure_modes,
            secondary_tags=seed.default_secondary_tags,
            source_title=title,
            notes=seed.notes,
        )
        rows.append(row)
        current_id += 1

    return rows


def _add_local_xlsx_row(
    config: PipelineConfig,
    next_id: int,
) -> list[ManifestRow]:
    """Add a manifest row corresponding to the local XLSX survey file.

    If the configured XLSX path is missing, a placeholder entry is
    still included so that downstream logic can be written against a
    fixed manifest schema.
    """

    logger = setup_logger()
    if config.local_xlsx_path is None:
        path_str = "<missing>"
        logger.info("Local XLSX path is not configured; using placeholder entry.")
    else:
        path = config.local_xlsx_path
        path_str = str(path)
        if not path.exists():
            logger.info("Local XLSX file not found at %s; keeping placeholder path.", path)

    row = ManifestRow(
        source_id=f"src_{next_id:04d}",
        source_type="local_survey",
        url_or_path=path_str,
        org="MantisAI",
        year="",
        primary_failure_modes="user_reports, empirical_feedback",
        secondary_tags="onboarding, human_factors",
        source_title="Mantis AI Participant Onboarding Responses",
        notes="Local XLSX file containing participant onboarding responses.",
    )
    return [row]


def build_manifest(config: PipelineConfig) -> list[ManifestRow]:
    """Construct the manifest rows from all seeds and the local XLSX.

    The function returns the in-memory rows and also writes the
    manifest CSV to the path specified in the configuration.
    """

    logger = setup_logger()
    seeds = _seed_configs()

    all_rows: list[ManifestRow] = []
    next_id = 1

    for seed in seeds:
        seed_rows = _build_rows_from_seed(config, seed, next_id_start=next_id)
        all_rows.extend(seed_rows)
        next_id += len(seed_rows)

    # Add the local XLSX entry as the final row so that its identifier
    # is stable across runs even if upstream seeds change slightly.
    local_rows = _add_local_xlsx_row(config, next_id=next_id)
    all_rows.extend(local_rows)

    # Deterministic ordering: rows are already appended in seed order,
    # and we do not shuffle them.
    _write_manifest_csv(config.manifest_path, all_rows)
    logger.info("Wrote manifest with %d rows to %s", len(all_rows), config.manifest_path)

    return all_rows


def _write_manifest_csv(path: pathlib.Path, rows: List[ManifestRow]) -> None:
    """Write manifest rows to a CSV file at the given path.

    The directory is created if necessary so that the function can be
    used directly from a fresh checkout.
    """

    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=_MANIFEST_FIELDS)
        writer.writeheader()
        for row in rows:
            writer.writerow(dataclasses.asdict(row))
