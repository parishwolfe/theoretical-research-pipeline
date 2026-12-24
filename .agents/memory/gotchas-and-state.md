# Gotchas, Environment Notes & Repository State

_Last verified: 2026-12-19_

## Current Repository State

- **Remote:** `origin` → `https://github.com/parishwolfe/theoretical-research-pipeline.git` (`main`).
- **Git history:** The full implementation is committed and pushed: `main` = `origin/main` = `6aff65b init` (on top of `f204d42 Create .gitignore`, `eae815c Initial commit`). An unmerged remote branch `origin/feat/auto-github-repo-metadata` (`dfe4851`, populates GitHub repo description/homepage/topics) also touches `scripts/publish_paper.py`, `config.py`, `validate_bundle.py`, the agent spec and skill.
- **Secrets:** A local `.env` exists at repo root (gitignored; never inspect or commit).
- **Live publications:** One so far (2026-12-19): "Recursive Agency: Human Behavior as a Recursive, State-Dependent Process", `v1.0.0`, repo `parishwolfe/recursive-agency-paper`, DOI `10.5281/zenodo.25422369`. Its local checkout (with `.git` and `origin`) is `build/recursive-agency-paper/`. Any run with `--repo recursive-agency-paper` (including `--dry-run`) deletes that folder in Step 3, so move it **outside `build/`** first (see gotcha 11). The published version has a known notation error (gap below).
- **Dry-run artifact:** `build/information-theoretic-bounds-on-recursive-self-modeling-systems-paper/` contains a complete dry-run bundle (`doi: 10.5281/zenodo.0000000`) that passes `scripts/validate_bundle.py` with 0 errors.
- **Verification baseline:** `python3 -m py_compile scripts/*.py` exits `0` with both `/usr/bin/python3` (3.9.6) and `/opt/homebrew/bin/python3` (3.15.2); `validate_bundle.py` on the sample bundle exits `0`; `--dry-run` on the Recursive Agency PDF completes all 9 steps.

## Environment & Toolchain Notes

- **Dual Python interpreters on macOS:**
  - `/usr/bin/python3` is Apple Python 3.9.6.
  - `/opt/homebrew/bin/python3` is Homebrew Python 3.15.2 and is preferred by `bin/publish-paper`.
  - Keep `from __future__ import annotations` in all modules and avoid runtime-evaluated PEP 604 unions (`isinstance(x, A | B)`) so invoking `python3 scripts/<tool>.py` with system Python 3.9 continues to work.
- **Non-login shell `PATH`:** Homebrew binaries (`tectonic`, `gh`, `opencode`) may not be in minimal non-login `PATH`. `config.EXTRA_BIN_DIRS` (`/opt/homebrew/bin`, `/opt/homebrew/sbin`, `/usr/local/bin`, `~/.opencode/bin`, `~/.local/bin`) handles discovery at runtime.
- **Shell alias setup:** `README.md` expects `~/.zshrc` to alias `publish-paper` to `/Users/parishwolfe/Documents/GitHub/theoretical-research-pipeline/bin/publish-paper`.
- **OpenCode:** `opencode v2.4.3` (Homebrew `opencode-v2`, `/opt/homebrew/bin/opencode`; `~/.opencode/bin/opencode` is an older v2.3.2, shadowed because `EXTRA_BIN_DIRS` lists `/opt/homebrew/bin` first). With `--model` omitted, the 2026-12-19 runs used OpenCode's default model `deepseek-v4.1-flash-free`. `opencode run` without `--standalone` attaches to the background service; `--standalone` forces a private server.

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
9. **`opencode service status` exits 0 even when stopped:** v2.4.3 prints the server URL (e.g. `http://127.0.0.1:49374`) when running and the literal `stopped` otherwise; `service start` prints the URL (about 5 s). `preflight_checks()` therefore treats only an http(s) URL on stdout as "running" (`_opencode_service_url()`); before that fix it logged "running at stopped" and never started the service. Note that the pipeline now leaves the background service running after a run.
10. **`verify-fidelity` is blind to math:** PDFKit drops glyphs with no Unicode mapping (eq. 1 of the Recursive Agency PDF extracts as `Bt = (N, Lt, t, t, t, t, Vt, t, t, t)`: `\mathcal{F}`, `\mathcal{M}` and the Greek letters are gone), and the tokenizer keeps only `[a-z0-9]+`. Neither it nor `validate_bundle.py` can detect wrong math notation, and its coverage figure is advisory only (the gate never checks it).
11. **The headless agent reads sibling bundles in `build/`:** In a 2026-12-19 dry run, `paper-publisher` found a same-title bundle in `build/`, copied its `.md` and figure SVG, and `sed`-swapped its DOI into the new `.tex` instead of converting the PDF. Keep backups and old bundles of the paper being processed outside `build/`, or a run can silently reuse them. (It also reads unrelated bundles in `build/` as templates.)
13. **Math notation varies run to run:** Three runs on the same Recursive Agency PDF on 2026-12-19 rendered `\mathcal{F}`/`\mathcal{M}` three different ways (all correct, 0/5 correct, 1/5 correct). Because of gotcha 10 the gate passes every time, so review display math by eye against the source pages.
12. **Gate checks the DOI in the `.tex` source only:** `validate_bundle.py` does not check that the compiled `<Title_Slug>.pdf` contains the reserved DOI, nor (outside `--dry-run`) that the placeholder `10.5281/zenodo.0000000` is absent everywhere.

## Known Gaps / Potential Future Work

- **Automated tests:** No `tests/` suite exists yet (unit tests for `derive_repo_slug`, `derive_title_slug`, `markdown_to_html`, `validate_staging`, `_opencode_service_url`, and mocked `ZenodoClient` would harden refactors).
- **Reviewed dry run does not carry over to the live run:** A live run regenerates everything through the LLM, so notation that was right in a reviewed `--dry-run` can come out wrong live (gotcha 10). Proposed fix, not built: a flag to publish a reviewed dry-run bundle as-is, swapping the placeholder DOI for the reserved one, recompiling the `.tex` with `tectonic`, re-rendering via `render_all()`, and checking that only DOI lines changed.
- **Published notation error:** `parishwolfe/recursive-agency-paper` `v1.0.0` (DOI `10.5281/zenodo.25422369`) shows `f` and `M_t` where the source has `\mathcal{F}` and `\mathcal{M}_t` (5 places, eqs 1, 3, 6) in the `.md`, `.tex`, compiled PDF and Pages HTML. Not corrected; a fix needs a new release and a new Zenodo version.
- **Zenodo draft cleanup:** No `--cleanup-draft` or automatic `DELETE` on pre-publish abort (intentional safety vs. draft clutter trade-off).
