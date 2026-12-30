# theoretical-research-pipeline

Zero-manual-step academic publishing pipeline that converts a source PDF into a complete, published research repository on GitHub (`https://github.com/parishwolfe/<slug>`), enables GitHub Pages with Google Scholar & Schema.org metadata, cuts a versioned GitHub Release, mints/publishes a Zenodo DOI via the Zenodo REST API, and updates the local research hub corpus & bibliography (`parishwolfe/parishwolfe.github.io`).

## Quick Start

### 1. Add the Shell Alias

Add the following line to your `~/.zshrc` and reload your shell (`source ~/.zshrc`):

```zsh
alias publish-paper="/Users/parishwolfe/Documents/GitHub/theoretical-research-pipeline/bin/publish-paper"
```

### 2. Configure Secrets (`.env`)

`.env` in the repository root is excluded by `.gitignore` and must never be committed. See [`.env.example`](./.env.example):

```dotenv
ZENODO_TOKEN=your_zenodo_personal_access_token
# Optional — required only when using --sandbox:
ZENODO_SANDBOX_TOKEN=your_zenodo_sandbox_token
```

### 3. Prerequisites

- `gh` (authenticated as `parishwolfe` via `gh auth status`)
- `tectonic` (Homebrew)
- `opencode` (v2.x)
- Python 3 (zero external pip dependencies required; uses stdlib + macOS native PDFKit/WebKit)

## Usage

```bash
publish-paper <path/to/source.pdf> [options]
```

### CLI Flags

| Flag | Default | Description |
| --- | --- | --- |
| `--repo <custom-slug>` | Auto-derived `<kebab-case-title>-paper` | Override the GitHub repository slug (and GitHub Pages path). |
| `--version <tag>` | `v1.0.0` | Version tag for the GitHub Release, `CITATION.cff`, and `.zenodo.json`. |
| `--dry-run` | `false` | Run the full OpenCode document-engineering phase and validation gate locally without calling GitHub or Zenodo. Uses placeholder DOI `10.5281/zenodo.0000000`. |
| `--sandbox` | `false` | Target Zenodo Sandbox (`https://sandbox.zenodo.org`) using `ZENODO_SANDBOX_TOKEN`. |
| `--model <provider/model>` | OpenCode default | Override the model passed to `opencode run --model`. |
| `--skip-hub` | `false` | Skip updating the `parishwolfe/parishwolfe.github.io` research hub corpus & bibliography (automatically skipped in `--dry-run` and `--sandbox`). |
| `--hub-dir <path>` | `../parishwolfe.github.io` | Override the local checkout path of `parishwolfe/parishwolfe.github.io`. |

### Examples

```bash
# Test end-to-end locally (zero GitHub or Zenodo API calls)
publish-paper ~/Papers/my-draft.pdf --dry-run

# Test against Zenodo Sandbox
publish-paper ~/Papers/my-draft.pdf --sandbox --repo my-draft-test-paper

# Full production publication
publish-paper ~/Papers/my-paper.pdf
```

## Pipeline Architecture

```text
theoretical-research-pipeline/
├── bin/
│   └── publish-paper                     # Executable CLI wrapper
├── .opencode/
│   ├── agents/paper-publisher.md         # Headless OpenCode v2 document-engineering agent
│   └── skills/publish-paper/SKILL.md     # Reusable publishing skill specification
├── templates/
│   └── LICENSE-CC-BY-4.0.txt             # Official CC BY 4.0 legal text
└── scripts/
    ├── config.py                         # Author identity defaults, slug helpers, .env & YAML loaders
    ├── pdf_tools.py                      # PDF text extraction, page rendering, fidelity verification, metadata updates, SVG->PDF
    ├── render_repo_files.py              # Deterministic generator for repo & GitHub Pages files
    ├── validate_bundle.py                # Pre-publish validation gate (formats, DOI, CFF, JSON-LD, Highwire tags, hygiene)
    ├── zenodo_client.py                  # Zenodo REST API client (prereserve DOI, metadata PUT, bucket upload, publish)
    └── publish_paper.py                  # Main 10-step zero-manual-step orchestrator
```

### Execution Flow

1. **Preflight:** Loads `.env`, verifies `ZENODO_TOKEN` (or `ZENODO_SANDBOX_TOKEN`), `gh auth status`, `tectonic`, `git`, and `opencode` (starts background service or uses `--standalone`).
2. **Pre-reserve Zenodo DOI:** Calls `POST /api/deposit/depositions` with `{"metadata": {"prereserve_doi": true}}` to reserve `10.5281/zenodo.<id>` before generating any files (eliminating post-release backfill commits).
3. **OpenCode Document Engineering (`paper-publisher`):**
   - Extracts metadata into `paper.yaml`
   - Converts the PDF to Markdown (`<Title_Slug>.md`) and verifies word-for-word fidelity
   - Redraws diagrams/figures as standalone `.svg` files under `figures/` (with companion vector PDFs for Tectonic)
   - Generates Tectonic-configured LaTeX (`<Title_Slug>.tex`) with byline, CC BY 4.0 notice, pre-reserved DOI, and `\hypersetup` PDF metadata
   - Compiles `<Title_Slug>.pdf` via `tectonic` (max 1 self-repair attempt; falls back cleanly to metadata-updated source PDF with warning if compilation still fails)
   - Generates `LICENSE`, `CITATION.cff`, `README.md`, `.zenodo.json`, `index.html`, `sitemap.xml`, and `.nojekyll`
4. **Validation Gate:** Verifies all required formats and repository files, exact reserved DOI consistency, Highwire Press Google Scholar `<meta name="citation_*">` tags, OpenGraph/Twitter tags, valid Schema.org `ScholarlyArticle` JSON-LD, interactive BibTeX cite box, valid XML sitemap, and zero leaked secrets or TeX build artifacts.
5. **GitHub Repository & Push:** Initializes `main`, commits staged files, creates `parishwolfe/<slug>` publicly via `gh repo create` with a paper-derived description and GitHub Pages homepage URL, and applies paper-derived GitHub topics via `gh repo edit`.
6. **GitHub Pages:** Enables Pages on `main` at `/` via `gh api`.
7. **GitHub Release:** Cuts release `<version>` with `<Title_Slug>.pdf` attached.
8. **Zenodo Upload & Publish:** Updates deposition metadata from `.zenodo.json`, uploads `<Title_Slug>.pdf` to the bucket URL, and publishes the reserved DOI (capturing both version DOI and concept DOI).
9. **Update Research Hub Corpus & Bibliography:** Pulls the local `parishwolfe/parishwolfe.github.io` checkout (cloning it if absent), merges the new paper into `data/papers.json` via `scripts/upsert.py`, rebuilds `index.html`, `sitemap.xml`, and `papers.bib` via `scripts/build.py`, and commits + pushes directly to `main` (skipped in `--dry-run`, `--sandbox`, or `--skip-hub`; no GitHub Actions required).
10. **Summary:** Prints live URLs for the GitHub Repo, GitHub Pages reading page, GitHub Release, Zenodo DOI/Concept DOI, and Research Hub status.

## Author Identity Defaults

Configured in [`scripts/config.py`](./scripts/config.py):

- **Author:** Parish Wolfe (`Wolfe, Parish`)
- **ORCID:** [`0009-0001-6178-0720`](https://orcid.org/0009-0001-6178-0720)
- **GitHub:** [`https://github.com/parishwolfe`](https://github.com/parishwolfe)
- **License:** [CC-BY-4.0](https://creativecommons.org/licenses/by/4.0/)
