# Gotchas, Environment Notes & Repository State

_Last verified: 2026-12-12_

## Current Repository State

- **Remote:** `origin` → `https://github.com/parishwolfe/theoretical-research-pipeline.git` (`main`).
- **Git history:** Only 2 bootstrap commits exist on `main` (`eae815c Initial commit`, `f204d42 Create .gitignore`). The full pipeline implementation (`bin/`, `scripts/`, `.opencode/`, `templates/`, `.env.example`, updated `README.md` and `.gitignore`) plus these context/memory files are uncommitted in the working tree.
- **Secrets:** A local `.env` exists at repo root (gitignored; never inspect or commit).
- **Dry-run artifact:** `build/information-theoretic-bounds-on-recursive-self-modeling-systems-paper/` contains a complete dry-run bundle (`doi: 10.5281/zenodo.0000000`) that passes `scripts/validate_bundle.py` with 0 errors.
- **Verification baseline:** `python3 -m py_compile scripts/*.py` and `validate_bundle.py` on the sample bundle both exit `0`.

## Environment & Toolchain Notes

- **Dual Python interpreters on macOS:**
  - `/usr/bin/python3` is Apple Python 3.9.6.
  - `/opt/homebrew/bin/python3` is Homebrew Python 3.15 (evidenced by `scripts/__pycache__/*.cpython-315.pyc`) and is preferred by `bin/publish-paper`.
  - Keep `from __future__ import annotations` in all modules and avoid runtime-evaluated PEP 604 unions (`isinstance(x, A | B)`) so invoking `python3 scripts/<tool>.py` with system Python 3.9 continues to work.
- **Non-login shell `PATH`:** Homebrew binaries (`tectonic`, `gh`, `opencode`) may not be in minimal non-login `PATH`. `config.EXTRA_BIN_DIRS` (`/opt/homebrew/bin`, `/opt/homebrew/sbin`, `/usr/local/bin`, `~/.opencode/bin`, `~/.local/bin`) handles discovery at runtime.
- **Shell alias setup:** `README.md` expects `~/.zshrc` to alias `publish-paper` to `/Users/parishwolfe/Documents/GitHub/theoretical-research-pipeline/bin/publish-paper`.

## Known Gotchas & Edge Cases

1. **`AGENTS.md` is loaded by headless `paper-publisher`:** Because `publish_paper.py` invokes `opencode run --agent paper-publisher` with `cwd=REPO_ROOT`, OpenCode loads root `AGENTS.md` on every run. Keep `AGENTS.md` concise and keep its top-of-file scope disclaimer intact so it never conflicts with `.opencode/agents/paper-publisher.md`.
2. **Bare sibling imports in `scripts/`:** `publish_paper.py`, `render_repo_files.py`, `validate_bundle.py`, `pdf_tools.py`, and `zenodo_client.py` use `from config import ...` (not package imports). When writing tests or external scripts, add `scripts/` to `sys.path` or run scripts directly.
3. **`_parse_yaml_fallback` limitations (`scripts/config.py`):** The pure-Python fallback YAML parser handles flat keys, block scalars (`|`, `>`), flat lists, and 1-level nested maps, but does **not** parse lists of mappings (such as `authors:` in `CITATION.cff`). On macOS this is masked because `/usr/bin/ruby` is always present and handles YAML parsing ahead of the fallback.
4. **Orphaned Zenodo drafts on failure:** In live or `--sandbox` mode, a failure in Steps 3–7 leaves an unpublished draft deposition on Zenodo. It is reported via warning (`draft_url`) and must be discarded manually if unwanted.
5. **Destructive staging overwrite:** Both Step 3 (`build/<initial_slug>`) and `finalize_staging_location()` (`build/<final_slug>`) run `shutil.rmtree()` on existing target directories without confirmation.
6. **Markdown preamble deduplication (`render_repo_files.py`):** `markdown_to_html()` strips a leading H1 matching `paper_title`, a leading `Parish Wolfe · YYYY` byline, and a leading `## Abstract` section (when `abstract_text` is non-empty). If a paper puts non-abstract content before the next heading under `## Abstract`, it would also be skipped.
7. **Coupled validation checks (`validate_bundle.py`):**
   - `index.html` must contain both `"bibtex"` and `"copybibtex"` (case-insensitive) to pass the interactive cite-box check.
   - Secret leak scan checks any `forbidden_secrets` string of length >= 8 across `.md`, `.tex`, `.html`, `.json`, `.yaml`, `.yml`, `.cff`, `.xml`, `.txt`, `.svg`, `LICENSE`, and `.zenodo.json`.
   - Stray TeX artifact check flags `.aux`, `.log`, `.out`, `.toc`, `.fls`, `.fdb_latexmk`, and `.synctex.gz`.
8. **Swift `svg-to-pdf` timeout & fallback dimensions:** `pdf_tools.py` defaults to `800×500` if an SVG lacks `viewBox` and numeric `width`/`height`, and times out WebKit rendering after 15 seconds.

## Known Gaps / Potential Future Work

- **Automated tests:** No `tests/` suite exists yet (unit tests for `derive_repo_slug`, `derive_title_slug`, `markdown_to_html`, `validate_staging`, and mocked `ZenodoClient` would harden refactors).
- **Initial git commit:** The working tree implementation has not yet been committed/pushed to `origin/main`.
- **Zenodo draft cleanup:** No `--cleanup-draft` or automatic `DELETE` on pre-publish abort (intentional safety vs. draft clutter trade-off).
