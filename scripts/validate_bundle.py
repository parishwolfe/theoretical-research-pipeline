#!/usr/bin/env python3
"""Strict validation gate for staged paper repositories before GitHub/Zenodo publication."""

from __future__ import annotations

import argparse
import json
import re
import sys
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from config import (
    AUTHOR_ORCID,
    AUTHOR_ORCID_URL,
    LICENSE_SPDX,
    LICENSE_URL,
    LICENSE_ZENODO,
    derive_repo_description,
    derive_repo_topics,
    doi_url,
    github_pages_url,
    github_repo_url,
    load_yaml,
    pdf_pages_url,
)


class _HeadMetaParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.meta_by_name: dict[str, list[str]] = {}
        self.meta_by_prop: dict[str, list[str]] = {}
        self.json_ld_blocks: list[str] = []
        self._in_json_ld = False
        self._buf: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        if tag.lower() == "meta":
            content = attr_map.get("content", "")
            if "name" in attr_map:
                self.meta_by_name.setdefault(attr_map["name"].lower(), []).append(content)
            if "property" in attr_map:
                self.meta_by_prop.setdefault(attr_map["property"].lower(), []).append(content)
        elif tag.lower() == "script" and attr_map.get("type", "").lower() == "application/ld+json":
            self._in_json_ld = True
            self._buf = []

    def handle_data(self, data: str) -> None:
        if self._in_json_ld:
            self._buf.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "script" and self._in_json_ld:
            self._in_json_ld = False
            self.json_ld_blocks.append("".join(self._buf).strip())
            self._buf = []


def validate_staging(
    staging_dir: Path,
    expected_doi: str | None = None,
    expected_slug: str | None = None,
    forbidden_secrets: list[str] | None = None,
) -> tuple[bool, list[str], dict[str, Any]]:
    """Validate all generated repository and web artifacts.

    Returns:
        (passed, errors, resolved_meta)
    """
    errors: list[str] = []
    meta: dict[str, Any] = {}

    if not staging_dir.is_dir():
        return False, [f"Staging directory does not exist: {staging_dir}"], meta

    # 1. paper.yaml
    paper_yaml = staging_dir / "paper.yaml"
    if not paper_yaml.is_file():
        return False, [f"Missing required metadata file: {paper_yaml}"], meta

    try:
        parsed_yaml = load_yaml(paper_yaml)
    except Exception as exc:
        return False, [f"Failed to parse paper.yaml: {exc}"], meta

    if not isinstance(parsed_yaml, dict):
        return False, ["paper.yaml did not parse to a YAML mapping."], meta

    meta = dict(parsed_yaml)
    for field in ("title", "abstract", "one_sentence_thesis", "slug", "title_slug", "date_published", "doi"):
        val = meta.get(field)
        if not val or not str(val).strip():
            errors.append(f"paper.yaml missing required field '{field}'.")

    slug = str(meta.get("slug") or "").strip()
    title_slug = str(meta.get("title_slug") or "").strip()
    doi = str(meta.get("doi") or "").strip()
    date_pub = str(meta.get("date_published") or "").strip()

    if expected_doi and doi != expected_doi:
        errors.append(f"paper.yaml doi '{doi}' does not match expected reserved DOI '{expected_doi}'.")
    if expected_slug and slug != expected_slug:
        errors.append(f"paper.yaml slug '{slug}' does not match expected slug '{expected_slug}'.")
    if date_pub and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date_pub):
        errors.append(f"paper.yaml date_published '{date_pub}' is not YYYY-MM-DD.")

    if "topics" in meta and meta["topics"] is not None:
        if not isinstance(meta["topics"], (list, str)):
            errors.append("paper.yaml 'topics' must be a YAML list of strings or comma-separated string.")
    if not derive_repo_description(meta):
        errors.append("Could not derive a non-empty GitHub repository description from paper.yaml.")
    if not derive_repo_topics(meta):
        errors.append("Could not derive valid GitHub repository topics from paper.yaml.")

    target_doi = expected_doi or doi
    target_slug = expected_slug or slug
    expected_repo_url = github_repo_url(target_slug) if target_slug else ""
    expected_pages_url = github_pages_url(target_slug) if target_slug else ""
    expected_pdf_url = pdf_pages_url(target_slug, title_slug) if (target_slug and title_slug) else ""
    expected_doi_url = doi_url(target_doi) if target_doi else ""

    # 2. Core 3 formats
    if title_slug:
        pdf_path = staging_dir / f"{title_slug}.pdf"
        md_path = staging_dir / f"{title_slug}.md"
        tex_path = staging_dir / f"{title_slug}.tex"

        if not pdf_path.is_file():
            errors.append(f"Missing canonical PDF: {pdf_path.name}")
        else:
            raw_pdf = pdf_path.read_bytes()
            if len(raw_pdf) < 100 or not raw_pdf.startswith(b"%PDF-"):
                errors.append(f"{pdf_path.name} is not a valid PDF file (size={len(raw_pdf)}).")

        if not md_path.is_file() or len(md_path.read_text(encoding="utf-8").strip()) < 20:
            errors.append(f"Missing or empty Markdown source: {md_path.name}")

        if not tex_path.is_file():
            errors.append(f"Missing LaTeX source: {tex_path.name}")
        else:
            tex_text = tex_path.read_text(encoding="utf-8")
            if r"\hypersetup" not in tex_text:
                errors.append(f"{tex_path.name} missing \\hypersetup PDF metadata block.")
            if "Parish Wolfe" not in tex_text:
                errors.append(f"{tex_path.name} missing author byline 'Parish Wolfe'.")
            if target_doi and target_doi not in tex_text:
                errors.append(f"{tex_path.name} does not embed reserved DOI '{target_doi}'.")
            if "CC BY 4.0" not in tex_text and "creativecommons.org/licenses/by/4.0" not in tex_text:
                errors.append(f"{tex_path.name} missing CC BY 4.0 license notice.")

    # 3. Required repo & web files
    license_path = staging_dir / "LICENSE"
    if not license_path.is_file():
        errors.append("Missing LICENSE file.")
    else:
        lic_text = license_path.read_text(encoding="utf-8")
        if "Attribution 4.0 International" not in lic_text or "Creative Commons" not in lic_text:
            errors.append("LICENSE does not contain Creative Commons Attribution 4.0 International text.")

    cff_path = staging_dir / "CITATION.cff"
    if not cff_path.is_file():
        errors.append("Missing CITATION.cff.")
    else:
        try:
            cff = load_yaml(cff_path)
            if not isinstance(cff, dict):
                errors.append("CITATION.cff did not parse to a YAML mapping.")
            else:
                if str(cff.get("cff-version")) != "1.2.0":
                    errors.append(f"CITATION.cff cff-version must be '1.2.0' (got {cff.get('cff-version')!r}).")
                if str(cff.get("doi")) != target_doi:
                    errors.append(f"CITATION.cff doi '{cff.get('doi')}' != '{target_doi}'.")
                if str(cff.get("license")) != LICENSE_SPDX:
                    errors.append(f"CITATION.cff license must be '{LICENSE_SPDX}'.")
                if str(cff.get("repository-code")) != expected_repo_url:
                    errors.append(f"CITATION.cff repository-code '{cff.get('repository-code')}' != '{expected_repo_url}'.")
                if str(cff.get("url")) != expected_pages_url:
                    errors.append(f"CITATION.cff url '{cff.get('url')}' != '{expected_pages_url}'.")
                authors = cff.get("authors") or []
                has_orcid = any(
                    isinstance(a, dict) and AUTHOR_ORCID in str(a.get("orcid", ""))
                    for a in authors
                )
                if not has_orcid:
                    errors.append(f"CITATION.cff authors missing ORCID {AUTHOR_ORCID_URL}.")
        except Exception as exc:
            errors.append(f"Failed to parse CITATION.cff: {exc}")

    readme_path = staging_dir / "README.md"
    if not readme_path.is_file():
        errors.append("Missing README.md.")
    else:
        readme_text = readme_path.read_text(encoding="utf-8")
        if target_doi and target_doi not in readme_text:
            errors.append("README.md missing reserved DOI.")
        if expected_pages_url and expected_pages_url not in readme_text:
            errors.append("README.md missing GitHub Pages reading URL.")
        if title_slug:
            for ext in (".pdf", ".md", ".tex"):
                if f"{title_slug}{ext}" not in readme_text:
                    errors.append(f"README.md missing link to {title_slug}{ext}.")

    zenodo_path = staging_dir / ".zenodo.json"
    if not zenodo_path.is_file():
        errors.append("Missing .zenodo.json.")
    else:
        try:
            zdata = json.loads(zenodo_path.read_text(encoding="utf-8"))
            if zdata.get("upload_type") != "publication":
                errors.append(".zenodo.json upload_type must be 'publication'.")
            if zdata.get("publication_type") != "preprint":
                errors.append(".zenodo.json publication_type must be 'preprint'.")
            if zdata.get("license") != LICENSE_ZENODO:
                errors.append(f".zenodo.json license must be '{LICENSE_ZENODO}'.")
            if not zdata.get("title") or not zdata.get("description"):
                errors.append(".zenodo.json missing title or description.")
            creators = zdata.get("creators") or []
            valid_creator = any(
                isinstance(c, dict)
                and c.get("name") == "Wolfe, Parish"
                and c.get("orcid") == AUTHOR_ORCID
                for c in creators
            )
            if not valid_creator:
                errors.append(
                    f".zenodo.json creators must include name='Wolfe, Parish' and orcid='{AUTHOR_ORCID}'."
                )
        except Exception as exc:
            errors.append(f"Failed to parse .zenodo.json: {exc}")

    index_path = staging_dir / "index.html"
    if not index_path.is_file():
        errors.append("Missing index.html.")
    else:
        html_text = index_path.read_text(encoding="utf-8")
        parser = _HeadMetaParser()
        parser.feed(html_text)

        # Highwire Press Google Scholar tags
        for req_tag in ("citation_title", "citation_author", "citation_publication_date", "citation_doi", "citation_pdf_url"):
            vals = parser.meta_by_name.get(req_tag, [])
            if not vals or not vals[0].strip():
                errors.append(f"index.html missing Highwire Press <meta name='{req_tag}'>.")

        actual_doi_meta = (parser.meta_by_name.get("citation_doi") or [""])[0]
        if target_doi and actual_doi_meta != target_doi:
            errors.append(f"index.html citation_doi '{actual_doi_meta}' != '{target_doi}'.")

        actual_pdf_meta = (parser.meta_by_name.get("citation_pdf_url") or [""])[0]
        if expected_pdf_url and actual_pdf_meta != expected_pdf_url:
            errors.append(f"index.html citation_pdf_url '{actual_pdf_meta}' != '{expected_pdf_url}'.")

        # OpenGraph & Twitter tags
        for og_tag in ("og:title", "og:description", "og:url"):
            if not (parser.meta_by_prop.get(og_tag) or [""])[0].strip():
                errors.append(f"index.html missing OpenGraph <meta property='{og_tag}'>.")
        for tw_tag in ("twitter:card", "twitter:title"):
            if not (parser.meta_by_name.get(tw_tag) or [""])[0].strip():
                errors.append(f"index.html missing Twitter <meta name='{tw_tag}'>.")

        # Schema.org ScholarlyArticle JSON-LD
        if not parser.json_ld_blocks:
            errors.append("index.html missing <script type='application/ld+json'> Schema.org block.")
        else:
            try:
                ld = json.loads(parser.json_ld_blocks[0])
                if ld.get("@type") != "ScholarlyArticle":
                    errors.append(f"index.html JSON-LD @type must be 'ScholarlyArticle' (got {ld.get('@type')!r}).")
                ident_str = json.dumps(ld.get("identifier", ""))
                if target_doi and target_doi not in ident_str:
                    errors.append("index.html JSON-LD identifier does not contain reserved DOI.")
                same_as = ld.get("sameAs") or []
                if expected_doi_url and expected_doi_url not in same_as:
                    errors.append(f"index.html JSON-LD sameAs missing Zenodo DOI URL '{expected_doi_url}'.")
                if expected_repo_url and expected_repo_url not in same_as:
                    errors.append(f"index.html JSON-LD sameAs missing GitHub repo URL '{expected_repo_url}'.")
                author_str = json.dumps(ld.get("author", ""))
                if AUTHOR_ORCID not in author_str:
                    errors.append("index.html JSON-LD author missing ORCID.")
                if ld.get("license") != LICENSE_URL:
                    errors.append(f"index.html JSON-LD license must be '{LICENSE_URL}'.")
            except Exception as exc:
                errors.append(f"index.html contains invalid JSON-LD: {exc}")

        # Interactive BibTeX cite box
        if "bibtex" not in html_text.lower() or "copybibtex" not in html_text.lower():
            errors.append("index.html missing interactive copyable BibTeX cite box.")

    sitemap_path = staging_dir / "sitemap.xml"
    if not sitemap_path.is_file():
        errors.append("Missing sitemap.xml.")
    else:
        try:
            tree = ET.parse(sitemap_path)
            root = tree.getroot()
            locs = [el.text.strip() for el in root.iter() if el.tag.endswith("loc") and el.text]
            if expected_pages_url and expected_pages_url not in locs:
                errors.append(f"sitemap.xml missing Pages URL '{expected_pages_url}'.")
            if expected_pdf_url and expected_pdf_url not in locs:
                errors.append(f"sitemap.xml missing PDF URL '{expected_pdf_url}'.")
        except Exception as exc:
            errors.append(f"sitemap.xml is not valid XML: {exc}")

    nojekyll_path = staging_dir / ".nojekyll"
    if not nojekyll_path.exists():
        errors.append("Missing .nojekyll.")

    # 4. Hygiene & security checks
    if (staging_dir / ".env").exists():
        errors.append("SECURITY: .env file must never exist inside staging directory.")

    disallowed_suffixes = {".aux", ".log", ".out", ".toc", ".fls", ".fdb_latexmk", ".gz"}
    for child in staging_dir.rglob("*"):
        if child.is_file():
            if child.name.startswith(".env"):
                errors.append(f"SECURITY: Disallowed env file in staging: {child.name}")
            if child.suffix in disallowed_suffixes and child.name.endswith((".aux", ".log", ".out", ".toc", ".fls", ".fdb_latexmk", ".synctex.gz")):
                errors.append(f"Stray LaTeX intermediate file in staging: {child.relative_to(staging_dir)}")

    if forbidden_secrets:
        text_exts = {".md", ".tex", ".html", ".json", ".yaml", ".yml", ".cff", ".xml", ".txt", ".svg"}
        for child in staging_dir.rglob("*"):
            if child.is_file() and (child.suffix.lower() in text_exts or child.name in ("LICENSE", ".zenodo.json")):
                try:
                    content = child.read_text(encoding="utf-8", errors="ignore")
                except Exception:
                    continue
                for secret in forbidden_secrets:
                    if secret and len(secret) >= 8 and secret in content:
                        errors.append(f"SECURITY: Secret value leaked into {child.relative_to(staging_dir)}!")

    return (len(errors) == 0), errors, meta


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate a staged paper publishing bundle.")
    parser.add_argument("--staging", required=True, type=Path)
    parser.add_argument("--doi", default=None)
    parser.add_argument("--slug", default=None)
    args = parser.parse_args(argv)

    passed, errors, meta = validate_staging(
        args.staging.resolve(),
        expected_doi=args.doi,
        expected_slug=args.slug,
    )
    report = {
        "passed": passed,
        "error_count": len(errors),
        "errors": errors,
        "slug": meta.get("slug"),
        "title_slug": meta.get("title_slug"),
        "doi": meta.get("doi"),
        "github_description": derive_repo_description(meta) if meta else "",
        "github_topics": derive_repo_topics(meta) if meta else [],
    }
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
