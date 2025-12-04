"""Text normalization and chunking for the AI Safety Failure Modes Atlas.

This module converts long scraped documents into smaller, coherent
chunks that can be used as rows in the final CSV dataset.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, List

import re

from .logging_utils import setup_logger


@dataclass
class TextChunk:
    """Represents a single semantic chunk derived from a source.

    Each chunk holds the cleaned text and its word count so the caller
    can easily enforce or inspect length constraints.
    """

    text: str
    word_count: int


def normalize_text(raw: str) -> str:
    """Normalize a raw document string.

    The function performs lightweight, deterministic cleaning:
    - Normalizes whitespace to single spaces.
    - Removes citation markers like "[12]" and "(Smith et al., 2023)".
    - Strips lingering control characters.
    """

    if not raw:
        return ""

    text = raw

    # Remove simple numeric citation brackets such as [1], [12], [3,4].
    text = re.sub(r"\[[0-9,\s]+\]", " ", text)

    # Remove parenthetical year citations like (Smith et al., 2023).
    text = re.sub(r"\([A-Za-z0-9.,\s]+20[0-9]{2}\)", " ", text)

    # Collapse all whitespace into single spaces while preserving
    # paragraph breaks represented by two or more newlines.
    paragraphs = re.split(r"\n{2,}", text)
    cleaned_paragraphs: List[str] = []
    for para in paragraphs:
        # Replace newlines and tabs inside the paragraph.
        compact = re.sub(r"[\n\t\r]+", " ", para)
        compact = re.sub(r"\s+", " ", compact)
        compact = compact.strip()
        if compact:
            cleaned_paragraphs.append(compact)

    return "\n\n".join(cleaned_paragraphs)


def _split_into_paragraphs(text: str) -> List[str]:
    """Split normalized text into paragraphs.

    Paragraphs are separated by blank lines. This relies on the prior
    normalization step to ensure consistent spacing.
    """

    if not text:
        return []

    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    return paragraphs


def _split_into_sentences(paragraph: str) -> List[str]:
    """Naive sentence splitter for a single paragraph.

    This avoids heavy dependencies while giving a reasonable basis for
    cutting long paragraphs into smaller semantic units.
    """

    if not paragraph:
        return []

    # Use a regular expression that looks for sentence-ending
    # punctuation followed by whitespace and a capital letter.
    sentence_end_re = re.compile(r"(?<=[.!?])\s+(?=[A-Z])")
    sentences = sentence_end_re.split(paragraph)
    sentences = [s.strip() for s in sentences if s.strip()]
    return sentences


def _word_count(text: str) -> int:
    """Compute a simple word count for a text string."""

    if not text:
        return 0
    return len([w for w in re.split(r"\s+", text) if w])


def chunk_document(
    text: str,
    min_words: int = 80,
    max_words: int = 150,
) -> List[TextChunk]:
    """Chunk a normalized document into 80–150 word semantic units.

    Short paragraphs are merged together, and long paragraphs are
    split along sentence boundaries. The goal is to keep each chunk
    focused on a single coherent idea while satisfying the word
    constraints as closely as possible.
    """

    logger = setup_logger()

    normalized = normalize_text(text)
    paragraphs = _split_into_paragraphs(normalized)

    chunks: List[TextChunk] = []
    buffer_sentences: List[str] = []
    buffer_word_count = 0

    def flush_buffer() -> None:
        nonlocal buffer_sentences, buffer_word_count
        if not buffer_sentences:
            return
        combined = " ".join(buffer_sentences).strip()
        if not combined:
            buffer_sentences = []
            buffer_word_count = 0
            return
        wc = _word_count(combined)
        chunks.append(TextChunk(text=combined, word_count=wc))
        buffer_sentences = []
        buffer_word_count = 0

    for para in paragraphs:
        sentences = _split_into_sentences(para)
        if not sentences:
            continue

        for sentence in sentences:
            sentence_wc = _word_count(sentence)

            # If adding this sentence keeps the buffer within the
            # desired range, accumulate it.
            if buffer_word_count + sentence_wc <= max_words:
                buffer_sentences.append(sentence)
                buffer_word_count += sentence_wc
                continue

            # If the buffer is too small and the sentence itself is
            # long, flush the buffer and then split the sentence
            # directly into its own chunk.
            if buffer_word_count < min_words and sentence_wc >= min_words:
                flush_buffer()
                chunks.append(TextChunk(text=sentence, word_count=sentence_wc))
                continue

            # Otherwise we flush the buffer as a completed chunk and
            # start a new one with the current sentence.
            flush_buffer()
            buffer_sentences.append(sentence)
            buffer_word_count = sentence_wc

    # Emit any trailing buffer as its own chunk.
    flush_buffer()

    # If we produced at least two chunks and the final chunk ended up
    # smaller than the desired minimum, merge it back into the
    # previous chunk. This keeps all content while enforcing the
    # 80-word minimum more strictly.
    if len(chunks) >= 2 and chunks[-1].word_count < min_words:
        last = chunks.pop()
        merged_text = f"{chunks[-1].text} {last.text}".strip()
        merged_wc = _word_count(merged_text)
        chunks[-1] = TextChunk(text=merged_text, word_count=merged_wc)

    if not chunks and paragraphs:
        # Fallback: treat the entire document as a single chunk.
        whole = " ".join(paragraphs)
        wc = _word_count(whole)
        chunks.append(TextChunk(text=whole, word_count=wc))

    logger.info("Chunked document into %d chunks", len(chunks))
    return chunks
