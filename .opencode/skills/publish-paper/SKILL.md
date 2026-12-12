---
name: publish-paper
description: Document-engineering workflow to turn an academic source PDF into a complete, verified, publication-ready GitHub Pages + Zenodo repository bundle (Markdown, Tectonic LaTeX/PDF, SVG figures, CITATION.cff, .zenodo.json, Schema.org/Google Scholar index.html, LICENSE, README.md, sitemap.xml, .nojekyll).
---

# publish-paper

Use this skill when performing the document-engineering stage of `theoretical-research-pipeline` for an input academic PDF, a staging workspace directory, and a pre-reserved Zenodo DOI.

## Author Defaults
- **Author:** Parish Wolfe (`family-names: Wolfe`, `given-names: Parish`)
- **ORCID:** `0009-0001-6178-0720` (`https://orcid.org/0009-0001-6178-0720`)
- **GitHub:** `https://github.com/parishwolfe`
- **License:** `CC-BY-4.0` (`https://creativecommons.org/licenses/by/4.0/`)

## Pipeline Helper Scripts
Located in `<REPO_ROOT>/scripts/`:
- `pdf_tools.py`:
  - `extract-text <pdf> [--json]` — page-by-page text & metadata extraction
  - `render-pages <pdf> <out_dir> [--dpi 150]` — render PDF pages as PNGs for visual inspection
  - `verify-fidelity <source_pdf> <markdown_path>` — word-for-word coverage & diff audit
  - `update-metadata <pdf> --title ... --author ... --subject ... --keywords ...` — fallback PDF metadata writer
  - `svg-to-pdf <in.svg> <out.pdf>` — convert standalone SVG figures to vector PDF for Tectonic
- `render_repo_files.py --staging <dir> [--repo <slug>] [--doi <doi>]` — renders `LICENSE`, `CITATION.cff`, `README.md`, `.zenodo.json`, `index.html`, `sitemap.xml`, `.nojekyll`
- `validate_bundle.py --staging <dir> [--doi <doi>] [--slug <slug>]` — runs the full pre-publish validation gate

## Required Output Bundle (`<STAGING_DIR>`)
1. `paper.yaml` — extracted metadata (`title`, `subtitle`, `abstract`, `keywords`, `topics`, `one_sentence_thesis`, `slug`, `title_slug`, `date_published`, `version`, `doi`, `author`, `license`)
2. `<Title_Slug>.md` — faithful word-for-word Markdown conversion
3. `<Title_Slug>.tex` — clean Tectonic-compatible LaTeX with byline (`Parish Wolfe · <YEAR>`), CC BY 4.0 notice, pre-reserved DOI, and `\hypersetup` PDF metadata
4. `<Title_Slug>.pdf` — compiled via `tectonic` (max 1 self-repair attempt; otherwise fallback copy of source PDF with updated PDF metadata and explicit warning)
5. `figures/*.svg` (+ companion `figures/*.pdf` for Tectonic) — if the paper contains diagrams or figures
6. `LICENSE` — official CC BY 4.0 legal text
7. `CITATION.cff` — valid CFF 1.2.0 with ORCID, DOI, repo URL, Pages URL, and `CC-BY-4.0`
8. `README.md` — title, Zenodo DOI badge, one-sentence thesis, format links, and suggested citation
9. `.zenodo.json` — valid Zenodo Deposit metadata (`upload_type: "publication"`, `publication_type: "preprint"`, `creators`, `license: "cc-by-4.0"`)
10. `index.html` — Highwire Press Google Scholar `<meta name="citation_*">` tags, OpenGraph/Twitter tags, Schema.org `ScholarlyArticle` JSON-LD, rendered paper body, and interactive copyable BibTeX box
11. `sitemap.xml` and `.nojekyll`

## Verification Checklist
- Word-for-word fidelity checked against source PDF via `pdf_tools.py verify-fidelity`.
- No `.env` files, secrets, temporary page renders, or `.aux`/`.log` intermediates in `<STAGING_DIR>`.
- `validate_bundle.py` exits `0` with `"passed": true`.
