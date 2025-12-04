"""Logging helpers for the AI Safety Failure Modes Atlas pipeline."""

from __future__ import annotations

import logging
from logging import Logger


def setup_logger(name: str = "atlas_pipeline") -> Logger:
    """Configure and return a logger with a deterministic format.

    The logger uses INFO level by default and writes human-readable
    messages with timestamps to standard output.
    """

    logger = logging.getLogger(name)
    if logger.handlers:
        return logger

    logger.setLevel(logging.INFO)

    handler = logging.StreamHandler()
    formatter = logging.Formatter(
        fmt="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    handler.setFormatter(formatter)
    logger.addHandler(handler)

    return logger
