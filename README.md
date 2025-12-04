# AI Safety Failure Modes Atlas Pipeline

This repository contains an end-to-end, automated data pipeline for building an **AI Safety Failure Modes Atlas** from public web sources.

The pipeline:

- Crawls safety-relevant research pages from major AI labs and organizations.
- Builds a curated manifest of sources (papers, blog posts, evaluation reports, governance docs).
- Scrapes and normalizes the **main content** of each source (no navbars/footers/code blocks).
- Chunks content into 80–150 word semantic units.
- Emits a **manifest CSV** and a **final chunk-level CSV** ready for analysis.

## Project Structure

- `atlas_pipeline/`
  - `config.py` – central configuration (paths, defaults).
  - `logging_utils.py` – shared logger setup.
  - `web_utils.py` – HTTP + robots.txt + caching + HTML link parsing.
  - `manifest.py` – manifest generation from curated seeds.
  - `scraper.py` – content extraction for HTML/PDF/Markdown sources.
  - `text_processing.py` – normalization, paragraphing, and semantic chunking.
  - `run_atlas_pipeline.py` – end-to-end orchestration entry point.
- `requirements.txt` – Python dependencies.
- `outputs/` – generated artifacts (CSV files, summary report). Ignored by Git.
- `data/cache/` – on-disk HTTP cache. Ignored by Git.

## Data Model

### Manifest CSV

The manifest is written to `outputs/manifest.csv` with one row per source and the following columns:

- `source_id` – stable identifier, e.g. `src_0001`.
- `source_type` – `paper_or_blog`, `evaluation_report`, `interpretability_blog`, `governance`, etc.
- `url_or_path` – canonical URL of the source.
- `org` – organization (e.g. `OpenAI`, `Anthropic`, `DeepMind`, `ARC Evals`, `CHAI`, `Neel Nanda`, `EU`, `US_Government`).
- `year` – inferred publication year where available.
- `primary_failure_modes` – coarse-grained failure modes expected for this source (e.g. `deceptive_alignment`, `reward_misspecification`).
- `secondary_tags` – additional tags (e.g. `interpretability`, `evals`, `policy`).
- `source_title` – human-readable title derived from the URL or page.
- `notes` – short description of why the source is included.

### Final Chunks CSV

The final dataset is written to `outputs/atlas_chunks.csv`, with **one row per semantic chunk**. Columns:

- `id` – chunk identifier, e.g. `chunk_000123`.
- `chunk_text` – normalized text for this chunk.
- `word_count` – number of words in the chunk.
- `failure_modes` – failure-mode labels inherited from the source.
- `secondary_tags` – secondary tags inherited from the source.
- `source_type` – source type (paper, blog, eval, governance, etc.).
- `source_title` – title of the originating source.
- `org` – originating organization.
- `year` – publication year where available.
- `url_or_path` – URL of the source.
- `evidence_type` – heuristic evidence category (`empirical`, `mechanistic_case_study`, `governance_argument`, `human_feedback`, etc.).
- `evidence_strength` – heuristic strength label (`high`, `medium`, `low`) based on source type.
- `language` – coarse language code (currently `en` for English in most cases).
- `chunk_index` – 0-based index of the chunk within its source.

## What the Pipeline Targets

The scraper and chunker are configured to focus on content about AI safety failure modes, including:

- Instruction-breaking behaviors and prompt violations.
- Reward hacking and specification gaming.
- Deceptive alignment and models hiding objectives.
- Emergent internal optimizers and mesa-optimization.
- Shutdown resistance and corrigibility issues.
- Goal misgeneralization examples.
- Security vulnerabilities and adversarial exploits.
- Interpretability results related to failures and internal circuitry.
- Empirical safety evaluations and benchmark reports.
- Governance and policy arguments about risk mitigation.

## How to Run

### 1. Install dependencies

Use the same Python version that was used to develop this project (3.12 is known to work):

```bash
pip install -r requirements.txt
```

If your system Python is managed by your OS, prefer a virtual environment:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Run the pipeline

From the project root:

```bash
python -m atlas_pipeline.run_atlas_pipeline
```

If the `python` alias does not point to the right interpreter, you can instead use an explicit path (as on the original development machine):

```bash
/Library/Frameworks/Python.framework/Versions/3.12/bin/python3 -m atlas_pipeline.run_atlas_pipeline
```

This will:

1. Build the manifest from curated seed URLs (OpenAI, Anthropic, DeepMind, Redwood, ARC Evals, CHAI, Neel Nanda, EU AI Act explainer, US AI Executive Order, etc.).
2. Fetch and cache each source, respecting `robots.txt`.
3. Extract the main article-like content from each page (HTML/PDF/Markdown).
4. Normalize and split documents into coherent 80–150 word chunks.
5. Write:
   - `outputs/manifest.csv`
   - `outputs/atlas_chunks.csv`
   - `outputs/sample_chunks.csv` (first N chunks for quick review)
   - `outputs/summary_report.txt` (counts by source type and organization).

## Determinism and Caching

The pipeline is designed to be as deterministic as possible given the external websites:

- Seed URLs, per-seed link caps, and ID formats are fixed in code.
- Links from each seed are processed in encounter order and truncated deterministically.
- IDs (`src_XXXX`, `chunk_XXXXXX`) are assigned sequentially.
- HTTP responses are cached under `data/cache/` so repeated runs do not re-download content unnecessarily.

## Safety and Compliance

- The scraper respects `robots.txt` for each domain and will skip URLs that are disallowed for the user agent.
- Only public research / policy content is targeted; no authenticated or user-specific data is accessed.

## License

TBD – add an explicit license here if and when you decide how you want the code and generated datasets to be shared.
