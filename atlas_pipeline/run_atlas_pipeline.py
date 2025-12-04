"""End-to-end runner for the AI Safety Failure Modes Atlas pipeline.

This script orchestrates manifest construction, scraping, text
processing, and final CSV/report generation.
"""

from __future__ import annotations

import csv
from dataclasses import asdict
from typing import Dict, List

import pathlib

from .config import PipelineConfig, default_config
from .logging_utils import setup_logger
from .manifest import ManifestRow, build_manifest
from .scraper import ScrapedSource, scrape_manifest
from .text_processing import TextChunk, chunk_document


def _infer_evidence_type(source_type: str) -> str:
    """Map a source type to a coarse evidence type label."""

    st = source_type.lower()
    if "paper" in st or "evaluation_report" in st:
        return "empirical"
    if "interpretability" in st:
        return "mechanistic_case_study"
    if "governance" in st:
        return "governance_argument"
    if "survey" in st:
        return "human_feedback"
    return "narrative_case_study"


def _infer_evidence_strength(source_type: str) -> str:
    """Heuristic evidence strength label based on source type."""

    st = source_type.lower()
    if "paper" in st or "evaluation_report" in st:
        return "high"
    if "interpretability" in st or "technical_blog" in st:
        return "medium"
    if "governance" in st or "local_survey" in st:
        return "medium"
    return "low"


def _build_final_rows(
    manifest_rows: List[ManifestRow],
    scraped: Dict[str, ScrapedSource],
) -> List[dict]:
    """Combine manifest metadata with chunks to form final CSV rows."""

    logger = setup_logger()

    manifest_by_id: Dict[str, ManifestRow] = {row.source_id: row for row in manifest_rows}

    final_rows: List[dict] = []
    row_id = 1

    for source_id, scraped_source in scraped.items():
        meta = manifest_by_id.get(source_id)
        if meta is None:
            continue

        chunks: List[TextChunk] = chunk_document(scraped_source.text)
        for index, chunk in enumerate(chunks):
            failure_modes = meta.primary_failure_modes
            secondary_tags = meta.secondary_tags

            evidence_type = _infer_evidence_type(meta.source_type)
            evidence_strength = _infer_evidence_strength(meta.source_type)

            final_rows.append(
                {
                    "id": f"chunk_{row_id:06d}",
                    "chunk_text": chunk.text,
                    "word_count": chunk.word_count,
                    "failure_modes": failure_modes,
                    "secondary_tags": secondary_tags,
                    "source_type": meta.source_type,
                    "source_title": meta.source_title,
                    "org": meta.org,
                    "year": meta.year,
                    "url_or_path": meta.url_or_path,
                    "evidence_type": evidence_type,
                    "evidence_strength": evidence_strength,
                    "language": scraped_source.language,
                    "chunk_index": index,
                }
            )
            row_id += 1

    logger.info("Constructed %d final chunk rows", len(final_rows))
    return final_rows


def _write_final_csv(path: pathlib.Path, rows: List[dict]) -> None:
    """Write the final chunk-level CSV."""

    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        # Always write a header so downstream tooling can rely on the
        # schema even when no chunks were produced.
        fieldnames = [
            "id",
            "chunk_text",
            "word_count",
            "failure_modes",
            "secondary_tags",
            "source_type",
            "source_title",
            "org",
            "year",
            "url_or_path",
            "evidence_type",
            "evidence_strength",
            "language",
            "chunk_index",
        ]
        with path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
        return

    fieldnames = list(rows[0].keys())
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def _write_sample_chunks(path: pathlib.Path, rows: List[dict], limit: int = 50) -> None:
    """Write a small CSV with a sample of chunks for manual inspection."""

    sample = rows[:limit]
    _write_final_csv(path, sample)


def _write_summary_report(
    path: pathlib.Path,
    manifest_rows: List[ManifestRow],
    final_rows: List[dict],
) -> None:
    """Write a plain-text summary of the pipeline run.

    The report includes counts by source type and organization so that
    coverage across the AI safety landscape is easy to spot.
    """

    from collections import Counter

    path.parent.mkdir(parents=True, exist_ok=True)

    by_source_type = Counter(row.source_type for row in manifest_rows)
    by_org = Counter(row.org for row in manifest_rows)

    total_sources = len(manifest_rows)
    total_chunks = len(final_rows)

    with path.open("w", encoding="utf-8") as f:
        f.write("AI Safety Failure Modes Atlas Pipeline Summary\n")
        f.write("=" * 60 + "\n\n")
        f.write(f"Total sources in manifest: {total_sources}\n")
        f.write(f"Total chunks in final CSV: {total_chunks}\n\n")

        f.write("Sources by type:\n")
        for source_type, count in sorted(by_source_type.items()):
            f.write(f"  {source_type}: {count}\n")
        f.write("\nSources by organization:\n")
        for org, count in sorted(by_org.items()):
            f.write(f"  {org}: {count}\n")


def run_pipeline(root_dir: str | pathlib.Path) -> None:
    """Run the end-to-end pipeline starting from the given root dir."""

    logger = setup_logger()

    config: PipelineConfig = default_config(root_dir)
    logger.info("Using root directory: %s", config.root_dir)

    # Step 1: build the manifest and write it to disk.
    manifest_rows: List[ManifestRow] = build_manifest(config)

    # Step 2: scrape all manifest entries into raw text.
    scraped: Dict[str, ScrapedSource] = scrape_manifest(config, manifest_rows)

    # Step 3: chunk scraped documents and build final rows.
    final_rows: List[dict] = _build_final_rows(manifest_rows, scraped)

    # Step 4: write final outputs.
    _write_final_csv(config.chunks_csv_path, final_rows)
    _write_sample_chunks(config.sample_chunks_path, final_rows)
    _write_summary_report(config.summary_report_path, manifest_rows, final_rows)

    logger.info("Pipeline completed. Manifest, chunks CSV, summary report, and sample chunks written to %s", config.output_dir)


if __name__ == "__main__":
    # When invoked as a script, assume the project root is the parent
    # directory of this file.
    here = pathlib.Path(__file__).resolve()
    root = here.parent.parent
    run_pipeline(root)
