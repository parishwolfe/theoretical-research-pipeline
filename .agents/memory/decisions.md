# Architectural Decisions

## ADR-001: Pre-Reserve Zenodo DOI Before Artifact Generation
- **Context:** Embedding a Zenodo DOI into PDF/LaTeX, `CITATION.cff`, `README.md`, and `index.html` after creating a GitHub release normally requires a second backfill commit and re-compiled PDF.
- **Decision:** Call `POST /api/deposit/depositions` with `{"metadata": {"prereserve_doi": true}}` in Step 2 before running OpenCode, then pass the reserved DOI through every downstream file generator. During Step 8 (`update_metadata`), strip `"doi"` and keep `prereserve_doi: true` so Zenodo mints its own reserved DOI on publish.
- **Trade-off:** If Steps 3–7 fail after reservation, an unpublished draft remains on Zenodo (logged with its `draft_url`, not auto-deleted).

## ADR-002: Zero External Python Dependencies via macOS Native Swift
- **Context:** The CLI runs as a standalone macOS workstation tool (`publish-paper` alias in `~/.zshrc`) and should work without virtualenvs or `pip install`.
- **Decision:** Keep all scripts in `scripts/` pure Python stdlib and execute inline temporary Swift scripts (`PDFKit`, `AppKit`, `WebKit`) for PDF extraction, page rendering, metadata editing, and SVG→PDF conversion, while opportunistically using `pypdf`, `exiftool`, `rsvg-convert`, `yq`, `ruby`, and `certifi` if installed.
- **Consequence:** Pipeline is macOS-first; non-macOS hosts would require installing `pypdf` and `rsvg-convert` (and `render-pages` currently has no non-Swift fallback).

## ADR-003: Deterministic Python Renderer + Custom Markdown-to-HTML (`render_repo_files.py`)
- **Context:** Leaving metadata-heavy files (`CITATION.cff`, `.zenodo.json`, `index.html`, `sitemap.xml`) to LLM generation risks subtle schema, escaping, or DOI mismatches.
- **Decision:** Separate creative document engineering (PDF→Markdown/LaTeX/SVG by `paper-publisher`) from deterministic metadata & web generation (`scripts/render_repo_files.py`). Use a custom stdlib Markdown-to-HTML parser that stashes inline code and `$...$` / `$$...$$` math untouched for client-side KaTeX rendering, and deduplicates leading H1, `Parish Wolfe · YYYY` byline, and `## Abstract` blocks already shown in the HTML header/abstract card.
- **Consequence:** High determinism and zero dependencies; complex Markdown edge cases (nested lists, footnotes) may need targeted parser extensions if encountered in future papers.

## ADR-004: Strict Isolation of Headless OpenCode Agent
- **Context:** Running an autonomous LLM agent with access to secrets, GitHub, and Zenodo risks unintended pushes, premature DOI minting, or credential leaks.
- **Decision:** Restrict `.opencode/agents/paper-publisher.md` to staging document engineering only (`--auto --archived`, deny `.env*`, `question`, and `browser`). Keep preflight, Zenodo API calls, Git/GitHub operations, and secret-leak scanning strictly inside deterministic Python code (`publish_paper.py` + `validate_bundle.py`).

## ADR-005: Tectonic XeTeX + Pre-Converted Vector PDF Figures + 1-Retry Fallback
- **Context:** LaTeX SVG packages (`\usepackage{svg}`) require Inkscape and `--shell-escape`, which are brittle and unsafe in automated pipelines; complex source PDFs may occasionally fail LaTeX compilation.
- **Decision:** Compile with `tectonic`, pre-convert `figures/*.svg` to `figures/*.pdf` via `pdf_tools.py svg-to-pdf` for `\includegraphics`, allow at most 1 self-repair attempt, and fall back to copying the source PDF with updated embedded metadata + `pdf_fallback: true` in `paper.yaml`.

## ADR-006: Deterministic Slug Normalization & Final Reconciliation
- **Context:** Auto-derived repo slugs come from the paper's true extracted title rather than the input PDF filename, which may differ.
- **Decision:** `config.derive_repo_slug()` enforces lowercase ASCII kebab-case ending in `-paper` (max 72 chars before `-paper`, never `-paper-paper`), and `config.derive_title_slug()` generates `Title_Snake_Case` (max 96 chars, preserving >=2-char ALLCAPS acronyms and lowercasing minor words after position 0). `finalize_staging_location()` reconciles `paper.yaml`'s `slug`, re-renders files if changed, and moves staging to `build/<final_slug>/`.
