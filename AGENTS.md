# AGENTS.md — `theoretical-research-pipeline`

> **Scope:** This file provides project context for maintaining and extending `theoretical-research-pipeline`. Headless `publish-paper` runs invoked with `--agent paper-publisher` must strictly follow `.opencode/agents/paper-publisher.md` and `.opencode/skills/publish-paper/SKILL.md` (document engineering inside `build/<slug>/` only; no `git`, `gh`, Zenodo network calls, or `.env` reads).

## Project Overview

`theoretical-research-pipeline` is a zero-manual-step macOS academic publishing pipeline. Given a source PDF, `publish-paper <source.pdf>` orchestrates a 10-step workflow that:
1. Pre-reserves a Zenodo DOI via REST API before generating artifacts (avoiding post-release backfill commits).
2. Invokes the headless OpenCode `paper-publisher` agent to extract metadata (`paper.yaml`), convert the PDF to word-for-word verified Markdown, redraw vector figures as SVG + companion PDF, generate and compile Tectonic LaTeX/PDF, and render repo + web files.
3. Enforces a strict pre-publish validation gate (formats, DOI/ORCID consistency, CFF 1.2.0, `.zenodo.json`, Highwire Press Google Scholar tags, Dublin Core, OpenGraph/Twitter, Schema.org `ScholarlyArticle` JSON-LD, sitemap, and secret/hygiene checks).
4. Creates and pushes a public GitHub repository (`parishwolfe/<slug>`), enables GitHub Pages (`main` at `/`), cuts a versioned GitHub Release with the canonical PDF attached, uploads + publishes the Zenodo deposition, and updates the local research hub corpus & bibliography (`parishwolfe/parishwolfe.github.io`) directly via `upsert.py` + `build.py` + `git push`.

## Repository Map

- `bin/publish-paper` — Executable Bash wrapper (symlink-safe); prefers `/opt/homebrew/bin/python3` → `/usr/local/bin/python3` → `PATH python3` and execs `scripts/publish_paper.py`.
- `scripts/publish_paper.py` — Main 10-step CLI orchestrator (`--repo`, `--version`, `--sandbox`, `--dry-run`, `--model`, `--skip-hub`, `--hub-dir`).
- `scripts/config.py` — Hardcoded author/license defaults, URL & slug builders (`derive_repo_slug`, `derive_title_slug`), `EXTRA_BIN_DIRS` / `augmented_path`, `.env` loader, and multi-backend `load_yaml`.
- `scripts/pdf_tools.py` — PDF/SVG utility CLI (`extract-text`, `render-pages`, `verify-fidelity`, `update-metadata`, `svg-to-pdf`) backed by macOS native Swift (`PDFKit`, `AppKit`, `WebKit`) with optional CLI/Python backends.
- `scripts/render_repo_files.py` — Deterministic renderer generating `LICENSE`, `CITATION.cff`, `.zenodo.json`, `README.md`, `index.html` (with custom Markdown→HTML + KaTeX), `sitemap.xml`, and `.nojekyll`.
- `scripts/validate_bundle.py` — Strict pre-publish validation gate & secret/hygiene scanner.
- `scripts/zenodo_client.py` — Pure-stdlib `urllib` Zenodo REST client (`verify_credentials`, `prereserve_doi`, `update_metadata`, `upload_file`, `publish`) for production and sandbox.
- `.opencode/agents/paper-publisher.md` — Headless OpenCode primary agent spec & permission boundaries.
- `.opencode/skills/publish-paper/SKILL.md` — Reusable OpenCode skill matching the bundle contract.
- `templates/LICENSE-CC-BY-4.0.txt` — Full CC BY 4.0 legal text copied into every paper repo.
- `build/` *(gitignored)* — Local staging workspace (`build/<slug>/`) for generated paper repositories.

## Canonical Defaults (`scripts/config.py`)

- **Author:** `Parish Wolfe` (`family`: `Wolfe`, `given`: `Parish`)
- **ORCID:** `0009-0001-6178-0720` (`https://orcid.org/0009-0001-6178-0720`)
- **GitHub:** `parishwolfe` (`https://github.com/parishwolfe`, Pages base `https://parishwolfe.github.io`)
- **License:** `CC-BY-4.0` (Zenodo identifier: `cc-by-4.0`, URL: `https://creativecommons.org/licenses/by/4.0/`)
- **Zenodo endpoints:** `https://zenodo.org` (prod), `https://sandbox.zenodo.org` (`--sandbox`), placeholder DOI `10.5281/zenodo.0000000` (`--dry-run`).

## Key Commands

```bash
# Syntax-check all Python modules (prefer Homebrew Python 3 if installed)
python3 -m py_compile scripts/*.py

# Full local end-to-end test (no GitHub or Zenodo API calls)
./bin/publish-paper <path/to/paper.pdf> --dry-run

# End-to-end test against Zenodo Sandbox
./bin/publish-paper <path/to/paper.pdf> --sandbox --repo <test-slug>

# Run standalone pipeline helpers directly
python3 scripts/pdf_tools.py extract-text <source.pdf> [--json]
python3 scripts/pdf_tools.py verify-fidelity <source.pdf> <staging>/<Title_Slug>.md
python3 scripts/render_repo_files.py --staging <staging_dir> --doi <doi> [--repo <slug>]
python3 scripts/validate_bundle.py --staging <staging_dir> --doi <doi> [--slug <slug>]
```

## Critical Rules & Invariants

1. **Zero mandatory pip dependencies:** Keep all Python scripts stdlib-only with macOS native Swift (`PDFKit`/`AppKit`/`WebKit`) and optional graceful fallbacks (`pypdf`, `exiftool`, `rsvg-convert`, `yq`, `ruby`, `certifi`). Maintain `from __future__ import annotations` and avoid runtime PEP 604 `isinstance(..., X | Y)` checks so system `/usr/bin/python3` (3.9) stays compatible alongside Homebrew Python.
2. **Sibling-import layout:** Modules in `scripts/` import one another as top-level modules (`from config import ...`). Run them as scripts (`python3 scripts/<file>.py`) or ensure `scripts/` is on `sys.path`.
3. **Hard boundary between OpenCode and orchestrator:** `paper-publisher` owns document engineering inside `build/<slug>/` only. `publish_paper.py` owns preflight, DOI reservation, final slug reconciliation, validation gate, Git/GitHub, and Zenodo API calls.
4. **Never read, log, or leak secrets:** `.env` holds `ZENODO_TOKEN` / `ZENODO_SANDBOX_TOKEN` and is gitignored + denied to `paper-publisher`. `zenodo_client.py` redacts tokens in HTTP errors; `validate_bundle.py` fails if `.env*` exists in staging or if token strings appear in generated text files.
5. **Keep contract files synchronized:** Any change to `paper.yaml` schema, author defaults, slug rules, or required bundle files must be kept in sync across `scripts/config.py`, `scripts/render_repo_files.py`, `scripts/validate_bundle.py`, `.opencode/agents/paper-publisher.md`, and `.opencode/skills/publish-paper/SKILL.md`.
6. **Non-login shell `PATH`:** External CLIs (`tectonic`, `opencode`, `gh`) may live in `/opt/homebrew/bin` or `~/.opencode/bin`; always resolve them via `config.find_executable()` / `config.augmented_path()`.

## Project Memory

Detailed, evolving project notes live in `.agents/memory/` (read on demand rather than duplicating into this file):
- `.agents/memory/INDEX.md` — Memory map and update conventions.
- `.agents/memory/architecture.md` — Detailed 10-step flow, module contracts, and fallback chains.
- `.agents/memory/decisions.md` — Architectural decision log (rationale behind key design choices).
- `.agents/memory/gotchas-and-state.md` — Known quirks, edge cases, environment notes, and current repository status.

When making architectural changes, adding tests, fixing subtle bugs, or resolving known gaps, update the relevant file under `.agents/memory/` and keep `AGENTS.md` concise.
