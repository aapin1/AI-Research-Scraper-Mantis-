"""Configuration values for the AI Safety Failure Modes Atlas pipeline."""

from __future__ import annotations

import pathlib
from dataclasses import dataclass


@dataclass(frozen=True)
class PipelineConfig:
    """Top-level configuration for the pipeline.

    This keeps all core paths and limits in a single place
    so the pipeline is easy to adjust and remains deterministic.
    """

    root_dir: pathlib.Path
    data_dir: pathlib.Path
    cache_dir: pathlib.Path
    output_dir: pathlib.Path
    manifest_path: pathlib.Path
    chunks_csv_path: pathlib.Path
    summary_report_path: pathlib.Path
    sample_chunks_path: pathlib.Path
    local_xlsx_path: pathlib.Path | None
    max_sources: int = 80


def default_config(root: str | pathlib.Path) -> PipelineConfig:
    """Create a default configuration rooted at the given directory.

    The root directory should be the repository root. All other
    directories are derived deterministically from this path.
    """

    root_path = pathlib.Path(root).resolve()
    data_dir = root_path / "data"
    cache_dir = data_dir / "cache"
    output_dir = root_path / "outputs"

    # The manifest and output CSVs live under the outputs directory so that
    # generated artifacts are cleanly separated from source code.
    manifest_path = output_dir / "manifest.csv"
    chunks_csv_path = output_dir / "atlas_chunks.csv"
    summary_report_path = output_dir / "summary_report.txt"
    sample_chunks_path = output_dir / "sample_chunks.csv"

    # The local XLSX path is left as None by default and can be overridden
    # by the runner if a concrete file path is available in the environment.
    local_xlsx_path = None

    return PipelineConfig(
        root_dir=root_path,
        data_dir=data_dir,
        cache_dir=cache_dir,
        output_dir=output_dir,
        manifest_path=manifest_path,
        chunks_csv_path=chunks_csv_path,
        summary_report_path=summary_report_path,
        sample_chunks_path=sample_chunks_path,
        local_xlsx_path=local_xlsx_path,
    )
