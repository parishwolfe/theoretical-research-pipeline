# Architecture & Execution Flow

## 10-Step Pipeline (`scripts/publish_paper.py`)

| Step | Owner | Key Operations & Contracts |
| --- | --- | --- |
| 1. Preflight | `preflight_checks()` | Validates source PDF (`%PDF-` header), loads `ZENODO_TOKEN` / `ZENODO_SANDBOX_TOKEN` via `get_env_config()` (process env overrides `.env`), locates `tectonic`, `opencode`, `gh`, `git` via `find_executable()`, verifies `gh auth status`, checks/starts `opencode service` (falls back to `--standalone`), and verifies Zenodo token via `GET /api/deposit/depositions?size=1` (skipped in `--dry-run`). |
| 2. Pre-reserve DOI | `ZenodoClient.prereserve_doi()` | `POST /api/deposit/depositions` with `{"metadata": {"prereserve_doi": true}}` → returns `ReservedDeposition(deposition_id, bucket_url, doi, draft_url)`. In `--dry-run`, uses `10.5281/zenodo.0000000`. |
| 3. Document Engineering | `run_opencode_stage()` + `finalize_staging_location()` | Creates fresh `build/<initial_slug>/` (wiping prior dir), invokes `opencode run --agent paper-publisher --auto --archived --title "publish-paper: <stem>" [--standalone] [--model <m>] <prompt>` with `cwd=REPO_ROOT`. After exit, reconciles `paper.yaml`'s `slug`, patches & re-renders via `render_all()` if normalization changed the slug, and moves staging to `build/<final_slug>/`. |
| 4. Validation Gate | `validate_bundle.validate_staging()` | Enforces full file, schema, metadata, DOI/ORCID, JSON-LD, XML, TeX hygiene, and secret-leak checks (`forbidden_secrets=[zenodo_token]`). Aborts before any GitHub/Zenodo mutation on error while preserving staging dir for inspection. |
| 5. GitHub Repo & Push | `publish_to_github()` | Runs `git init -b main`, `git add -A`, `git commit`, creates `parishwolfe/<slug>` via `gh repo create --public --source=. --remote=origin --push --homepage <pages_url> --description <desc>` (derived from `paper.yaml`), and applies paper-derived GitHub topics via `gh repo edit --add-topic ...`. |
| 6. GitHub Pages | `publish_to_github()` | `gh api -X POST /repos/parishwolfe/<slug>/pages -f source[branch]=main -f source[path]=/`. Treats "already exists / already enabled / 409" as success. |
| 7. GitHub Release | `publish_to_github()` | `gh release create <version> <Title_Slug>.pdf --title <version> --notes "Initial publication. Zenodo DOI: https://doi.org/<doi>"`. |
| 8. Zenodo Publish | `publish_to_zenodo()` | Reads `.zenodo.json`, calls `update_metadata()` (strips `"doi"`, sets `prereserve_doi: true`), `PUT`s `<Title_Slug>.pdf` to `bucket_url`, and calls `POST .../actions/publish`. Returns `PublishedZenodoRecord(version_doi, concept_doi, record_url)` (deriving `concept_doi` from `conceptdoi` or production `conceptrecid`). Warns if minted DOI diverges from pre-reserved DOI. |
| 9. Research Hub Update | `register_on_research_hub()` | Production-only (skipped in `--dry-run`, `--sandbox`, or `--skip-hub`; zero GitHub Actions). Syncs local `parishwolfe.github.io` checkout (`git pull --ff-only origin main`, cloning if absent, aborting cleanly if working tree is dirty), runs `scripts/upsert.py` (via stdin) and `scripts/build.py` to update `data/papers.json`, `index.html`, `sitemap.xml`, and `papers.bib`, then commits and pushes to `main`. Fails non-fatally with warning + manual recovery command so Step 10 still prints all published URLs. |
| 10. Summary | `main()` | Prints status (`DRY RUN`, `SANDBOX`, or `PUBLISHED`), title, slug, artifact stem, staging path, GitHub Repo, GitHub Desc, GitHub Topics, GitHub Pages, GitHub Release, Zenodo DOI / Concept DOI / record URLs, and Research Hub update status. |

## Headless OpenCode Agent (`paper-publisher`)

Defined in `.opencode/agents/paper-publisher.md` (with mirrored skill in `.opencode/skills/publish-paper/SKILL.md`):
- **Permissions:** Allows `*`, explicitly denies reading `*.env` / `*.env.*` (allows `*.env.example`), denies `question`, `browser`, and `skill: browser`.
- **5-step internal workflow inside `<STAGING_DIR>`:**
  1. Extract text/metadata via `pdf_tools.py extract-text`; if figures/tables/dense math exist, render inspection PNGs to a temp dir *outside* staging (e.g. `/tmp/paper-pages-inspect`) and delete it before finishing; write `paper.yaml`.
  2. Convert full PDF text to `<Title_Slug>.md` word-for-word and verify via `pdf_tools.py verify-fidelity`.
  3. Redraw diagrams (if any) to `figures/<name>.svg`, convert to companion vector `figures/<name>.pdf` via `pdf_tools.py svg-to-pdf`, and author Tectonic-compatible `<Title_Slug>.tex` (XeTeX, no `\usepackage{svg}` / shell-escape, includes `Parish Wolfe · <YEAR>`, CC BY 4.0, reserved DOI, and `\hypersetup` metadata).
  4. Compile with `tectonic <Title_Slug>.tex`. Allow at most **1** targeted self-repair attempt; if still failing, log warning, copy source PDF to `<Title_Slug>.pdf`, patch PDF metadata via `pdf_tools.py update-metadata`, and set `pdf_fallback: true` in `paper.yaml`. Clean up any stray TeX intermediates.
  5. Run `render_repo_files.py` and `validate_bundle.py` until `"passed": true`.

## Staged Bundle Contract (`build/<slug>/`)

Required files validated by `scripts/validate_bundle.py`:
- `paper.yaml` — `title`, `subtitle`, `abstract`, `keywords`, `topics` (optional; merged with `keywords` + academic defaults for GitHub repo topics), `one_sentence_thesis`, `slug`, `title_slug`, `date_published` (`YYYY-MM-DD`), `version`, `doi`, `author`, `license` (optional `repo_description`, `pdf_fallback: true`).
- `<Title_Slug>.pdf` — Valid `%PDF-` binary (>= 100 bytes).
- `<Title_Slug>.md` — Non-empty (>= 20 chars) faithful Markdown source.
- `<Title_Slug>.tex` — Must include `\hypersetup`, `Parish Wolfe`, reserved DOI, and CC BY 4.0 notice.
- `figures/*.svg` + `figures/*.pdf` — Optional; present when paper contains diagrams.
- `LICENSE` — Official CC BY 4.0 text from `templates/LICENSE-CC-BY-4.0.txt`.
- `CITATION.cff` — CFF `1.2.0`, matching `doi`, `license: CC-BY-4.0`, `repository-code`, `url`, and author ORCID.
- `.zenodo.json` — `upload_type: "publication"`, `publication_type: "preprint"`, `license: "cc-by-4.0"`, `access_right: "open"`, `creators` with `Wolfe, Parish` + ORCID, and `related_identifiers` (`isSupplementTo` repo URL, `isDocumentedBy` Pages URL).
- `README.md` — Badges (Zenodo DOI, CC BY 4.0, ORCID), one-sentence thesis, links to Pages + all 3 formats + Zenodo, abstract, keywords, text & BibTeX citation.
- `index.html` — Highwire Press `citation_*` tags (Google Scholar), Dublin Core `DC.*`, OpenGraph, Twitter Card, Schema.org `ScholarlyArticle` JSON-LD, KaTeX 0.16.11 auto-render, rendered Markdown body, and `copyBibtex()` box.
- `sitemap.xml` — Valid XML listing Pages URL and canonical PDF URL.
- `.nojekyll` — Empty file disabling Jekyll on GitHub Pages.

## Multi-Backend Fallback Chains

| Capability | Module | Resolution Order |
| --- | --- | --- |
| YAML parsing | `config.load_yaml()` | `PyYAML` → `yq -o=json` → `ruby -ryaml -rjson` → `_parse_yaml_fallback()` |
| PDF text extraction | `pdf_tools.extract_pdf()` | Swift `PDFKit` → `pypdf` |
| PDF page rendering | `pdf_tools.render_pdf_pages()` | Swift `PDFKit` + `AppKit` (`NSBitmapImageRep`, default 150 DPI) |
| PDF metadata write | `pdf_tools.update_pdf_metadata()` | `pypdf` → `exiftool` → Swift `PDFKit` (atomic tmp replace) |
| SVG → vector PDF | `pdf_tools.svg_to_pdf()` | `rsvg-convert` → Swift `WebKit` (`WKWebView.createPDF`, 15s timeout) |
| TLS CA bundle | `zenodo_client._ssl_context()` | `certifi` → system SSL default context |
| OpenCode runtime | `publish_paper.preflight_checks()` | Running `opencode service` → `opencode service start` → `opencode run --standalone` |
