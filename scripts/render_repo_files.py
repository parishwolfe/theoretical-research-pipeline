#!/usr/bin/env python3
"""Generate repository and GitHub Pages artifacts from paper.yaml and <Title_Slug>.md.

Produces:
  - LICENSE (official CC BY 4.0 legal text)
  - CITATION.cff (CFF 1.2.0)
  - README.md
  - .zenodo.json
  - index.html (Google Scholar Highwire Press tags, OpenGraph/Twitter, Schema.org
    ScholarlyArticle JSON-LD, interactive copyable BibTeX box, rendered paper body)
  - sitemap.xml
  - .nojekyll
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import re
import sys
from pathlib import Path
from typing import Any

from config import (
    AUTHOR_FAMILY,
    AUTHOR_GITHUB_URL,
    AUTHOR_GIVEN,
    AUTHOR_NAME,
    AUTHOR_ORCID,
    AUTHOR_ORCID_URL,
    CC_BY_4_LICENSE_TEMPLATE,
    LICENSE_NAME,
    LICENSE_SPDX,
    LICENSE_URL,
    LICENSE_ZENODO,
    derive_repo_slug,
    derive_title_slug,
    doi_url,
    github_pages_url,
    github_repo_url,
    load_yaml,
    pdf_pages_url,
    yaml_quote,
    zenodo_badge_url,
)


def _normalize_metadata(raw: dict[str, Any], repo_override: str | None = None, doi_override: str | None = None) -> dict[str, Any]:
    title = str(raw.get("title") or "").strip()
    if not title:
        raise ValueError("paper.yaml is missing a non-empty 'title'.")

    subtitle = str(raw.get("subtitle") or "").strip()
    abstract = str(raw.get("abstract") or "").strip()
    thesis = str(raw.get("one_sentence_thesis") or "").strip()
    if not abstract:
        abstract = thesis or title
    if not thesis:
        thesis = abstract.split(".", 1)[0].strip() + "."

    raw_keywords = raw.get("keywords") or []
    if isinstance(raw_keywords, str):
        keywords = [k.strip() for k in raw_keywords.split(",") if k.strip()]
    elif isinstance(raw_keywords, list):
        keywords = [str(k).strip() for k in raw_keywords if str(k).strip()]
    else:
        keywords = []

    raw_slug = repo_override or str(raw.get("slug") or "").strip() or None
    slug = derive_repo_slug(title, custom_slug=raw_slug)

    title_slug = str(raw.get("title_slug") or "").strip() or derive_title_slug(title)

    date_pub = str(raw.get("date_published") or "").strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date_pub):
        date_pub = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")

    doi = (doi_override or str(raw.get("doi") or "")).strip()
    if not doi:
        raise ValueError("paper.yaml is missing 'doi' and no --doi override was provided.")

    version = str(raw.get("version") or "v1.0.0").strip() or "v1.0.0"

    return {
        "title": title,
        "subtitle": subtitle,
        "abstract": abstract,
        "one_sentence_thesis": thesis,
        "keywords": keywords,
        "slug": slug,
        "title_slug": title_slug,
        "date_published": date_pub,
        "year": date_pub[:4],
        "doi": doi,
        "version": version,
        "author_name": AUTHOR_NAME,
        "author_family": AUTHOR_FAMILY,
        "author_given": AUTHOR_GIVEN,
        "author_orcid": AUTHOR_ORCID,
        "author_orcid_url": AUTHOR_ORCID_URL,
        "author_github_url": AUTHOR_GITHUB_URL,
        "repo_url": github_repo_url(slug),
        "pages_url": github_pages_url(slug),
        "pdf_url": pdf_pages_url(slug, title_slug),
        "doi_url": doi_url(doi),
        "badge_url": zenodo_badge_url(doi),
        "license_spdx": LICENSE_SPDX,
        "license_zenodo": LICENSE_ZENODO,
        "license_url": LICENSE_URL,
        "license_name": LICENSE_NAME,
    }


def _make_bibtex(meta: dict[str, Any]) -> str:
    first_word = re.findall(r"[A-Za-z0-9]+", meta["slug"])[0] if re.findall(r"[A-Za-z0-9]+", meta["slug"]) else "paper"
    cite_key = f"{meta['author_family'].lower()}{meta['year']}{first_word.lower()}"
    full_title = f"{meta['title']}: {meta['subtitle']}" if meta["subtitle"] else meta["title"]
    escaped_title = full_title.replace("{", "\\{").replace("}", "\\}")
    lines = [
        f"@misc{{{cite_key},",
        f"  author       = {{{meta['author_family']}, {meta['author_given']}}},",
        f"  title        = {{{{{escaped_title}}}}},",
        f"  year         = {{{meta['year']}}},",
        "  publisher    = {Zenodo},",
        f"  version      = {{{meta['version']}}},",
        f"  doi          = {{{meta['doi']}}},",
        f"  url          = {{{meta['doi_url']}}}",
        "}",
    ]
    return "\n".join(lines)


def _render_license() -> str:
    if not CC_BY_4_LICENSE_TEMPLATE.is_file():
        raise FileNotFoundError(f"Missing CC BY 4.0 template at {CC_BY_4_LICENSE_TEMPLATE}")
    return CC_BY_4_LICENSE_TEMPLATE.read_text(encoding="utf-8")


def _render_citation_cff(meta: dict[str, Any]) -> str:
    lines = [
        "cff-version: 1.2.0",
        'message: "If you use or reference this work, please cite it using the metadata below."',
        "type: article",
        f"title: {yaml_quote(meta['title'])}",
        "authors:",
        f"  - family-names: {yaml_quote(meta['author_family'])}",
        f"    given-names: {yaml_quote(meta['author_given'])}",
        f"    orcid: {yaml_quote(meta['author_orcid_url'])}",
        f"date-released: {meta['date_published']}",
        f"version: {yaml_quote(meta['version'])}",
        f"doi: {yaml_quote(meta['doi'])}",
        "identifiers:",
        "  - type: doi",
        f"    value: {yaml_quote(meta['doi'])}",
        '    description: "Zenodo archival DOI"',
        f"repository-code: {yaml_quote(meta['repo_url'])}",
        f"url: {yaml_quote(meta['pages_url'])}",
        f"abstract: {yaml_quote(meta['abstract'])}",
    ]
    if meta["keywords"]:
        lines.append("keywords:")
        for kw in meta["keywords"]:
            lines.append(f"  - {yaml_quote(kw)}")
    lines.extend(
        [
            f"license: {meta['license_spdx']}",
            f"license-url: {yaml_quote(meta['license_url'])}",
            "",
        ]
    )
    return "\n".join(lines)


def _render_zenodo_json(meta: dict[str, Any]) -> str:
    full_title = f"{meta['title']}: {meta['subtitle']}" if meta["subtitle"] else meta["title"]
    payload: dict[str, Any] = {
        "title": full_title,
        "upload_type": "publication",
        "publication_type": "preprint",
        "publication_date": meta["date_published"],
        "creators": [
            {
                "name": f"{meta['author_family']}, {meta['author_given']}",
                "orcid": meta["author_orcid"],
            }
        ],
        "description": meta["abstract"],
        "keywords": meta["keywords"],
        "license": meta["license_zenodo"],
        "access_right": "open",
        "version": meta["version"],
        "related_identifiers": [
            {
                "identifier": meta["repo_url"],
                "relation": "isSupplementTo",
                "scheme": "url",
            },
            {
                "identifier": meta["pages_url"],
                "relation": "isDocumentedBy",
                "scheme": "url",
            },
        ],
    }
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"


def _render_readme(meta: dict[str, Any]) -> str:
    ts = meta["title_slug"]
    bibtex = _make_bibtex(meta)
    full_title = f"{meta['title']}: {meta['subtitle']}" if meta["subtitle"] else meta["title"]
    subtitle_line = f"\n_{meta['subtitle']}_\n" if meta["subtitle"] else ""
    keywords_md = ", ".join(f"`{kw}`" for kw in meta["keywords"]) if meta["keywords"] else "_None specified_"

    return f"""# {meta['title']}
{subtitle_line}
[![DOI]({meta['badge_url']})]({meta['doi_url']})
[![License: CC BY 4.0](https://img.shields.io/badge/License-CC_BY_4.0-lightgrey.svg)]({meta['license_url']})
[![ORCID](https://img.shields.io/badge/ORCID-{meta['author_orcid']}-A6CE39.svg)]({meta['author_orcid_url']})

**Author:** [{meta['author_name']}]({meta['author_orcid_url']}) · **Published:** {meta['date_published']} · **Version:** `{meta['version']}`

> {meta['one_sentence_thesis']}

## Formats & Links

- **Reading Page (GitHub Pages):** [{meta['pages_url']}]({meta['pages_url']})
- **Canonical PDF:** [`{ts}.pdf`](./{ts}.pdf) ([Direct PDF URL]({meta['pdf_url']}))
- **Markdown Source:** [`{ts}.md`](./{ts}.md)
- **LaTeX Source:** [`{ts}.tex`](./{ts}.tex)
- **Zenodo Record:** [{meta['doi_url']}]({meta['doi_url']})

## Abstract

{meta['abstract']}

**Keywords:** {keywords_md}

## Suggested Citation

**Text:**

> {meta['author_family']}, {meta['author_given'][0]}. ({meta['year']}). _{full_title}_ ({meta['version']}). Zenodo. {meta['doi_url']}

**BibTeX:**

```bibtex
{bibtex}
```

## License

This work is licensed under a [{meta['license_name']} ({meta['license_spdx']})]({meta['license_url']}) license. See [`LICENSE`](./LICENSE) for the full legal text.
"""


def _render_sitemap(meta: dict[str, Any]) -> str:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url>
    <loc>{html.escape(meta['pages_url'])}</loc>
    <lastmod>{meta['date_published']}</lastmod>
    <changefreq>monthly</changefreq>
    <priority>1.0</priority>
  </url>
  <url>
    <loc>{html.escape(meta['pdf_url'])}</loc>
    <lastmod>{meta['date_published']}</lastmod>
    <changefreq>monthly</changefreq>
    <priority>0.9</priority>
  </url>
</urlset>
"""


def _slugify_heading(text: str) -> str:
    plain = re.sub(r"<[^>]+>", "", text)
    slug = re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")
    return slug or "section"


def _format_inline_markdown(text: str) -> str:
    """Convert inline markdown while preserving LaTeX math ($...$ and $$...$$)."""
    placeholders: list[str] = []

    def stash(raw_html: str) -> str:
        idx = len(placeholders)
        placeholders.append(raw_html)
        return f"\x00PH{idx}\x00"

    # Preserve inline code spans first
    def repl_code(m: re.Match[str]) -> str:
        return stash(f"<code>{html.escape(m.group(1))}</code>")

    text = re.sub(r"`([^`]+)`", repl_code, text)

    # Preserve display and inline LaTeX math for KaTeX auto-render
    def repl_math(m: re.Match[str]) -> str:
        return stash(html.escape(m.group(0)))

    text = re.sub(r"\$\$[\s\S]+?\$\$", repl_math, text)
    text = re.sub(r"(?<!\\)\$(?!\s)([^$\n]+?)(?<!\s)(?<!\\)\$", repl_math, text)

    # Escape HTML in remaining prose
    text = html.escape(text)

    # Images: ![alt](src)
    def repl_img(m: re.Match[str]) -> str:
        alt, src = m.group(1), m.group(2)
        return stash(f'<img src="{src}" alt="{alt}" loading="lazy">')

    text = re.sub(r"!\[([^\]]*)\]\(([^)]+)\)", repl_img, text)

    # Links: [label](url)
    def repl_link(m: re.Match[str]) -> str:
        label, href = m.group(1), m.group(2)
        return stash(f'<a href="{href}">{label}</a>')

    text = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", repl_link, text)

    # Bold & Italic
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"__(.+?)__", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<!\*)\*([^*]+?)\*(?!\*)", r"<em>\1</em>", text)
    text = re.sub(r"(?<!\w)_([^_]+?)_(?!\w)", r"<em>\1</em>", text)

    # Restore placeholders
    for idx, replacement in enumerate(placeholders):
        text = text.replace(f"\x00PH{idx}\x00", replacement)
    return text


def markdown_to_html(md_text: str, paper_title: str = "", abstract_text: str = "") -> str:
    """Convert paper Markdown into clean semantic HTML preserving math & figures.

    Deduplicates a leading H1 matching the title, a leading author/year byline,
    and a leading `## Abstract` block (already shown in the page header/abstract card).
    """
    # Strip optional YAML frontmatter
    md_text = re.sub(r"\A---\n.*?\n---\n", "", md_text, flags=re.DOTALL)
    lines = md_text.splitlines()
    out: list[str] = []
    i = 0
    n = len(lines)
    skipped_first_h1 = False
    in_preamble = True

    def flush_paragraph(buf: list[str]) -> None:
        nonlocal in_preamble
        if not buf:
            return
        joined = " ".join(part.strip() for part in buf if part.strip())
        buf.clear()
        if not joined:
            return
        # Skip standalone leading byline like "Parish Wolfe · 2026" (already in header)
        if in_preamble and re.fullmatch(
            r"\*{0,2}Parish Wolfe\*{0,2}(\s*[·•|—–-]\s*\d{4})?", joined.strip()
        ):
            return
        in_preamble = False
        # Standalone figure paragraph ![Caption](path)
        fig_match = re.fullmatch(r"!\[([^\]]*)\]\(([^)]+)\)", joined)
        if fig_match:
            alt = html.escape(fig_match.group(1))
            src = html.escape(fig_match.group(2))
            cap = f"<figcaption>{alt}</figcaption>" if alt else ""
            out.append(f'<figure class="paper-figure"><img src="{src}" alt="{alt}" loading="lazy">{cap}</figure>')
        else:
            out.append(f"<p>{_format_inline_markdown(joined)}</p>")

    para_buf: list[str] = []

    while i < n:
        line = lines[i]
        stripped = line.strip()

        # Blank line
        if not stripped:
            flush_paragraph(para_buf)
            i += 1
            continue

        # Display math block $$ ... $$
        if stripped.startswith("$$"):
            flush_paragraph(para_buf)
            in_preamble = False
            if stripped != "$$" and stripped.endswith("$$") and len(stripped) > 4:
                out.append(f'<div class="math-block">{html.escape(stripped)}</div>')
                i += 1
                continue
            math_lines = [line]
            i += 1
            while i < n:
                math_lines.append(lines[i])
                if lines[i].strip().endswith("$$"):
                    i += 1
                    break
                i += 1
            out.append(f'<div class="math-block">{html.escape(chr(10).join(math_lines))}</div>')
            continue

        # Fenced code block
        if stripped.startswith("```"):
            flush_paragraph(para_buf)
            in_preamble = False
            lang = stripped[3:].strip()
            code_lines: list[str] = []
            i += 1
            while i < n and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            if i < n:
                i += 1
            cls = f' class="language-{html.escape(lang)}"' if lang else ""
            out.append(f"<pre><code{cls}>{html.escape(chr(10).join(code_lines))}</code></pre>")
            continue

        # Headings
        hm = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if hm:
            flush_paragraph(para_buf)
            level = len(hm.group(1))
            heading_raw = hm.group(2).strip()
            # Avoid duplicating the paper's main H1 title (already in page header)
            if level == 1 and not skipped_first_h1 and (
                not paper_title or heading_raw.lower() == paper_title.lower()
            ):
                skipped_first_h1 = True
                i += 1
                continue
            # Avoid duplicating a leading Abstract section already shown in .abstract-card
            if in_preamble and abstract_text and heading_raw.lower() == "abstract":
                i += 1
                while i < n and not re.match(r"^#{1,6}\s+", lines[i].strip()):
                    i += 1
                in_preamble = False
                continue
            in_preamble = False
            html_level = min(6, max(2, level))
            hid = _slugify_heading(heading_raw)
            out.append(f'<h{html_level} id="{hid}">{_format_inline_markdown(heading_raw)}</h{html_level}>')
            i += 1
            continue

        # Horizontal rule
        if re.fullmatch(r"(-{3,}|\*{3,}|_{3,})", stripped):
            flush_paragraph(para_buf)
            out.append("<hr>")
            i += 1
            continue

        # Blockquote
        if stripped.startswith(">"):
            flush_paragraph(para_buf)
            bq_lines: list[str] = []
            while i < n and lines[i].strip().startswith(">"):
                bq_lines.append(re.sub(r"^>\s?", "", lines[i].strip()))
                i += 1
            inner = " ".join(bq_lines)
            out.append(f"<blockquote><p>{_format_inline_markdown(inner)}</p></blockquote>")
            continue

        # Pipe table
        if "|" in stripped and i + 1 < n and re.fullmatch(r"[\s|:-]+", lines[i + 1].strip()) and "-" in lines[i + 1]:
            flush_paragraph(para_buf)
            header_cells = [c.strip() for c in stripped.strip("|").split("|")]
            i += 2
            rows: list[list[str]] = []
            while i < n and "|" in lines[i].strip() and lines[i].strip():
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            thead = "".join(f"<th>{_format_inline_markdown(c)}</th>" for c in header_cells)
            tbody_rows = []
            for row in rows:
                tds = "".join(f"<td>{_format_inline_markdown(c)}</td>" for c in row)
                tbody_rows.append(f"<tr>{tds}</tr>")
            out.append(
                f'<div class="table-wrap"><table><thead><tr>{thead}</tr></thead>'
                f'<tbody>{"".join(tbody_rows)}</tbody></table></div>'
            )
            continue

        # Unordered list
        if re.match(r"^[-*+]\s+", stripped):
            flush_paragraph(para_buf)
            items: list[str] = []
            while i < n and re.match(r"^\s*[-*+]\s+", lines[i]):
                item_text = re.sub(r"^\s*[-*+]\s+", "", lines[i]).strip()
                items.append(f"<li>{_format_inline_markdown(item_text)}</li>")
                i += 1
            out.append(f"<ul>{''.join(items)}</ul>")
            continue

        # Ordered list
        if re.match(r"^\d+\.\s+", stripped):
            flush_paragraph(para_buf)
            items = []
            while i < n and re.match(r"^\s*\d+\.\s+", lines[i]):
                item_text = re.sub(r"^\s*\d+\.\s+", "", lines[i]).strip()
                items.append(f"<li>{_format_inline_markdown(item_text)}</li>")
                i += 1
            out.append(f"<ol>{''.join(items)}</ol>")
            continue

        para_buf.append(line)
        i += 1

    flush_paragraph(para_buf)
    return "\n".join(out)


def _render_index_html(meta: dict[str, Any], md_text: str) -> str:
    ts = meta["title_slug"]
    bibtex = _make_bibtex(meta)
    scholar_date = meta["date_published"].replace("-", "/")
    full_title = f"{meta['title']}: {meta['subtitle']}" if meta["subtitle"] else meta["title"]
    keywords_joined = "; ".join(meta["keywords"])

    json_ld_obj: dict[str, Any] = {
        "@context": "https://schema.org",
        "@type": "ScholarlyArticle",
        "headline": meta["title"],
        "name": full_title,
        "description": meta["one_sentence_thesis"],
        "abstract": meta["abstract"],
        "keywords": meta["keywords"],
        "datePublished": meta["date_published"],
        "inLanguage": "en",
        "url": meta["pages_url"],
        "identifier": {
            "@type": "PropertyValue",
            "propertyID": "DOI",
            "value": meta["doi"],
        },
        "sameAs": [
            meta["doi_url"],
            meta["repo_url"],
        ],
        "author": {
            "@type": "Person",
            "name": meta["author_name"],
            "givenName": meta["author_given"],
            "familyName": meta["author_family"],
            "identifier": meta["author_orcid_url"],
            "url": meta["author_github_url"],
            "sameAs": [
                meta["author_orcid_url"],
                meta["author_github_url"],
            ],
        },
        "publisher": {
            "@type": "Organization",
            "name": "Zenodo",
            "url": "https://zenodo.org",
        },
        "license": meta["license_url"],
        "encoding": {
            "@type": "MediaObject",
            "contentUrl": meta["pdf_url"],
            "encodingFormat": "application/pdf",
        },
        "codeRepository": meta["repo_url"],
    }
    if meta["subtitle"]:
        json_ld_obj["alternativeHeadline"] = meta["subtitle"]

    # Safely embed JSON-LD (prevent accidental </script> termination)
    json_ld_str = json.dumps(json_ld_obj, indent=2, ensure_ascii=False).replace("</", "<\\/")

    article_body_html = markdown_to_html(md_text, paper_title=meta["title"], abstract_text=meta["abstract"])
    subtitle_html = f'<p class="subtitle">{html.escape(meta["subtitle"])}</p>' if meta["subtitle"] else ""
    keywords_chips = "".join(
        f'<span class="kw-chip">{html.escape(kw)}</span>' for kw in meta["keywords"]
    )
    keywords_section = (
        f'<div class="keywords" aria-label="Keywords">{keywords_chips}</div>' if keywords_chips else ""
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{html.escape(full_title)} — {html.escape(meta['author_name'])}</title>
  <meta name="description" content="{html.escape(meta['one_sentence_thesis'])}">
  <meta name="author" content="{html.escape(meta['author_name'])}">
  <link rel="canonical" href="{html.escape(meta['pages_url'])}">

  <!-- Highwire Press / Google Scholar Metadata -->
  <meta name="citation_title" content="{html.escape(full_title)}">
  <meta name="citation_author" content="{html.escape(meta['author_family'])}, {html.escape(meta['author_given'])}">
  <meta name="citation_author_orcid" content="{html.escape(meta['author_orcid'])}">
  <meta name="citation_publication_date" content="{scholar_date}">
  <meta name="citation_online_date" content="{scholar_date}">
  <meta name="citation_doi" content="{html.escape(meta['doi'])}">
  <meta name="citation_pdf_url" content="{html.escape(meta['pdf_url'])}">
  <meta name="citation_abstract_html_url" content="{html.escape(meta['pages_url'])}">
  <meta name="citation_fulltext_html_url" content="{html.escape(meta['pages_url'])}">
  <meta name="citation_keywords" content="{html.escape(keywords_joined)}">
  <meta name="citation_language" content="en">
  <meta name="citation_publisher" content="Zenodo">

  <!-- Dublin Core Metadata -->
  <meta name="DC.title" content="{html.escape(full_title)}">
  <meta name="DC.creator" content="{html.escape(meta['author_family'])}, {html.escape(meta['author_given'])}">
  <meta name="DC.date" content="{meta['date_published']}">
  <meta name="DC.identifier" content="doi:{html.escape(meta['doi'])}">
  <meta name="DC.rights" content="{html.escape(meta['license_url'])}">

  <!-- OpenGraph Link Preview -->
  <meta property="og:type" content="article">
  <meta property="og:title" content="{html.escape(full_title)}">
  <meta property="og:description" content="{html.escape(meta['one_sentence_thesis'])}">
  <meta property="og:url" content="{html.escape(meta['pages_url'])}">
  <meta property="og:site_name" content="{html.escape(meta['author_name'])} — Theoretical Research">
  <meta property="article:author" content="{html.escape(meta['author_orcid_url'])}">
  <meta property="article:published_time" content="{meta['date_published']}">

  <!-- Twitter Card -->
  <meta name="twitter:card" content="summary">
  <meta name="twitter:title" content="{html.escape(full_title)}">
  <meta name="twitter:description" content="{html.escape(meta['one_sentence_thesis'])}">

  <!-- Schema.org ScholarlyArticle JSON-LD -->
  <script type="application/ld+json">
{json_ld_str}
  </script>

  <!-- KaTeX for crisp client-side math rendering -->
  <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/katex.min.css" crossorigin="anonymous">
  <script defer src="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/katex.min.js" crossorigin="anonymous"></script>
  <script defer src="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/contrib/auto-render.min.js" crossorigin="anonymous"
          onload="renderMathInElement(document.body, {{delimiters: [{{left: '$$', right: '$$', display: true}}, {{left: '$', right: '$', display: false}}, {{left: '\\\\(', right: '\\\\)', display: false}}, {{left: '\\\\[', right: '\\\\]', display: true}}], throwOnError: false}});"></script>

  <style>
    :root {{
      --bg: #faf9f6;
      --surface: #ffffff;
      --text: #1c1b18;
      --muted: #5a574f;
      --accent: #1d4ed8;
      --accent-soft: #eff4ff;
      --border: #e4e1d8;
      --code-bg: #f4f2ec;
      --max-w: 48rem;
    }}
    @media (prefers-color-scheme: dark) {{
      :root {{
        --bg: #121316;
        --surface: #191b20;
        --text: #e8e6df;
        --muted: #9d9a90;
        --accent: #7aa2ff;
        --accent-soft: #1e2638;
        --border: #2b2e37;
        --code-bg: #20232b;
      }}
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      background: var(--bg);
      color: var(--text);
      font-family: "Iowan Old Style", "Palatino Linotype", Palatino, Georgia, serif;
      line-height: 1.72;
      font-size: 18px;
      -webkit-font-smoothing: antialiased;
    }}
    .container {{
      max-width: var(--max-w);
      margin: 0 auto;
      padding: 3rem 1.5rem 5rem;
    }}
    header.paper-header {{
      border-bottom: 1px solid var(--border);
      padding-bottom: 2rem;
      margin-bottom: 2.25rem;
    }}
    .kicker {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      font-size: 0.78rem;
      letter-spacing: 0.08em;
      text-transform: uppercase;
      color: var(--muted);
      margin-bottom: 0.75rem;
    }}
    h1.paper-title {{
      font-size: clamp(1.85rem, 3.8vw, 2.55rem);
      line-height: 1.18;
      margin: 0 0 0.6rem;
      font-weight: 700;
      letter-spacing: -0.015em;
    }}
    p.subtitle {{
      font-size: 1.2rem;
      color: var(--muted);
      margin: 0 0 1.15rem;
      font-style: italic;
    }}
    .byline {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      font-size: 0.94rem;
      color: var(--muted);
      display: flex;
      flex-wrap: wrap;
      gap: 0.5rem 1.15rem;
      align-items: center;
      margin: 1rem 0 1.4rem;
    }}
    .byline a {{ color: var(--accent); text-decoration: none; }}
    .byline a:hover {{ text-decoration: underline; }}
    .actions {{
      display: flex;
      flex-wrap: wrap;
      gap: 0.6rem;
      margin: 1.2rem 0 1.4rem;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    }}
    .btn {{
      display: inline-flex;
      align-items: center;
      gap: 0.4rem;
      padding: 0.48rem 0.92rem;
      border-radius: 6px;
      border: 1px solid var(--border);
      background: var(--surface);
      color: var(--text);
      font-size: 0.88rem;
      font-weight: 500;
      text-decoration: none;
      transition: border-color 0.15s ease, background 0.15s ease;
    }}
    .btn:hover {{ border-color: var(--accent); color: var(--accent); }}
    .btn-primary {{
      background: var(--accent);
      border-color: var(--accent);
      color: #ffffff;
    }}
    .btn-primary:hover {{ opacity: 0.92; color: #ffffff; }}
    .thesis-box {{
      background: var(--accent-soft);
      border-left: 3px solid var(--accent);
      padding: 0.9rem 1.15rem;
      border-radius: 0 6px 6px 0;
      margin: 1.25rem 0;
      font-size: 0.98rem;
    }}
    .abstract-card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 1.35rem 1.5rem;
      margin-bottom: 2.25rem;
    }}
    .abstract-card h2 {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      font-size: 0.82rem;
      text-transform: uppercase;
      letter-spacing: 0.08em;
      color: var(--muted);
      margin: 0 0 0.6rem;
    }}
    .keywords {{
      display: flex;
      flex-wrap: wrap;
      gap: 0.45rem;
      margin-top: 1rem;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    }}
    .kw-chip {{
      font-size: 0.78rem;
      padding: 0.2rem 0.6rem;
      border-radius: 999px;
      background: var(--code-bg);
      color: var(--muted);
      border: 1px solid var(--border);
    }}
    main.paper-body h2 {{
      margin-top: 2.4rem;
      font-size: 1.45rem;
      line-height: 1.3;
      border-bottom: 1px solid var(--border);
      padding-bottom: 0.3rem;
    }}
    main.paper-body h3 {{ margin-top: 1.8rem; font-size: 1.18rem; }}
    main.paper-body p {{ margin: 0 0 1.15rem; text-align: left; }}
    main.paper-body a {{ color: var(--accent); }}
    main.paper-body blockquote {{
      margin: 1.4rem 0;
      padding: 0.5rem 1.2rem;
      border-left: 3px solid var(--border);
      color: var(--muted);
    }}
    main.paper-body pre {{
      background: var(--code-bg);
      padding: 1rem 1.15rem;
      border-radius: 6px;
      overflow-x: auto;
      font-size: 0.86rem;
      line-height: 1.5;
    }}
    main.paper-body code {{
      font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
      font-size: 0.88em;
      background: var(--code-bg);
      padding: 0.12em 0.32em;
      border-radius: 4px;
    }}
    main.paper-body pre code {{ background: transparent; padding: 0; }}
    .math-block {{ overflow-x: auto; margin: 1.25rem 0; text-align: center; }}
    figure.paper-figure {{
      margin: 2rem 0;
      text-align: center;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 1rem;
    }}
    figure.paper-figure img {{ max-width: 100%; height: auto; }}
    figure.paper-figure figcaption {{
      margin-top: 0.75rem;
      font-size: 0.9rem;
      color: var(--muted);
      font-style: italic;
    }}
    .table-wrap {{ overflow-x: auto; margin: 1.5rem 0; }}
    table {{ border-collapse: collapse; width: 100%; font-size: 0.92rem; }}
    th, td {{ border-bottom: 1px solid var(--border); padding: 0.55rem 0.75rem; text-align: left; }}
    th {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; font-weight: 600; }}
    section.cite-box {{
      margin-top: 3rem;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 1.35rem 1.5rem;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    }}
    .cite-header {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 1rem;
      margin-bottom: 0.75rem;
    }}
    .cite-header h2 {{
      margin: 0;
      font-size: 0.95rem;
      text-transform: uppercase;
      letter-spacing: 0.06em;
      color: var(--muted);
    }}
    .copy-btn {{
      cursor: pointer;
      padding: 0.4rem 0.85rem;
      border-radius: 6px;
      border: 1px solid var(--accent);
      background: transparent;
      color: var(--accent);
      font-size: 0.84rem;
      font-weight: 600;
    }}
    .copy-btn:hover {{ background: var(--accent); color: #ffffff; }}
    pre#bibtex-code {{
      margin: 0;
      padding: 1rem;
      background: var(--code-bg);
      border-radius: 6px;
      overflow-x: auto;
      font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
      font-size: 0.84rem;
      line-height: 1.5;
    }}
    footer.paper-footer {{
      margin-top: 3rem;
      padding-top: 1.5rem;
      border-top: 1px solid var(--border);
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      font-size: 0.85rem;
      color: var(--muted);
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      gap: 0.75rem;
    }}
    footer.paper-footer a {{ color: var(--accent); text-decoration: none; }}
    @media print {{
      .actions, .copy-btn {{ display: none; }}
      body {{ background: #fff; color: #000; font-size: 11pt; }}
    }}
  </style>
</head>
<body>
  <div class="container">
    <header class="paper-header">
      <div class="kicker">Preprint · {html.escape(meta['version'])} · {meta['date_published']}</div>
      <h1 class="paper-title">{html.escape(meta['title'])}</h1>
      {subtitle_html}
      <div class="byline">
        <span><strong>{html.escape(meta['author_name'])}</strong></span>
        <span>ORCID: <a href="{html.escape(meta['author_orcid_url'])}" rel="author">{html.escape(meta['author_orcid'])}</a></span>
        <span>DOI: <a href="{html.escape(meta['doi_url'])}">{html.escape(meta['doi'])}</a></span>
        <span>License: <a href="{html.escape(meta['license_url'])}" rel="license">{html.escape(meta['license_spdx'])}</a></span>
      </div>
      <div class="thesis-box">{html.escape(meta['one_sentence_thesis'])}</div>
      <nav class="actions" aria-label="Paper formats and links">
        <a class="btn btn-primary" href="{html.escape(ts)}.pdf">Download PDF</a>
        <a class="btn" href="{html.escape(ts)}.md">Markdown</a>
        <a class="btn" href="{html.escape(ts)}.tex">LaTeX</a>
        <a class="btn" href="{html.escape(meta['repo_url'])}">GitHub Repository</a>
        <a class="btn" href="{html.escape(meta['doi_url'])}">Zenodo DOI</a>
      </nav>
    </header>

    <section class="abstract-card" aria-labelledby="abstract-heading">
      <h2 id="abstract-heading">Abstract</h2>
      <p>{html.escape(meta['abstract'])}</p>
      {keywords_section}
    </section>

    <main class="paper-body">
{article_body_html}
    </main>

    <section class="cite-box" aria-labelledby="cite-heading">
      <div class="cite-header">
        <h2 id="cite-heading">Cite This Paper (BibTeX)</h2>
        <button type="button" class="copy-btn" id="copy-bibtex-btn" onclick="copyBibtex()">Copy BibTeX</button>
      </div>
      <pre id="bibtex-code"><code>{html.escape(bibtex)}</code></pre>
    </section>

    <footer class="paper-footer">
      <span>&copy; {meta['year']} <a href="{html.escape(meta['author_github_url'])}">{html.escape(meta['author_name'])}</a> · Licensed under <a href="{html.escape(meta['license_url'])}" rel="license">{html.escape(meta['license_name'])}</a></span>
      <span>DOI: <a href="{html.escape(meta['doi_url'])}">{html.escape(meta['doi'])}</a></span>
    </footer>
  </div>

  <script>
    function copyBibtex() {{
      const el = document.getElementById("bibtex-code");
      const btn = document.getElementById("copy-bibtex-btn");
      const text = el ? el.innerText : "";
      const done = () => {{
        if (!btn) return;
        const orig = btn.textContent;
        btn.textContent = "Copied!";
        setTimeout(() => {{ btn.textContent = orig; }}, 1800);
      }};
      if (navigator.clipboard && navigator.clipboard.writeText) {{
        navigator.clipboard.writeText(text).then(done).catch(() => fallbackCopy(text, done));
      }} else {{
        fallbackCopy(text, done);
      }}
    }}
    function fallbackCopy(text, cb) {{
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.setAttribute("readonly", "");
      ta.style.position = "absolute";
      ta.style.left = "-9999px";
      document.body.appendChild(ta);
      ta.select();
      try {{ document.execCommand("copy"); cb(); }} finally {{ document.body.removeChild(ta); }}
    }}
  </script>
</body>
</html>
"""


def render_all(staging_dir: Path, repo_override: str | None = None, doi_override: str | None = None) -> dict[str, Any]:
    """Render LICENSE, CITATION.cff, README.md, .zenodo.json, index.html, sitemap.xml, .nojekyll."""
    paper_yaml_path = staging_dir / "paper.yaml"
    if not paper_yaml_path.is_file():
        raise FileNotFoundError(f"paper.yaml not found in {staging_dir}")

    raw_meta = load_yaml(paper_yaml_path)
    if not isinstance(raw_meta, dict):
        raise ValueError("paper.yaml must parse to a YAML mapping.")

    meta = _normalize_metadata(raw_meta, repo_override=repo_override, doi_override=doi_override)
    md_path = staging_dir / f"{meta['title_slug']}.md"
    if not md_path.is_file():
        raise FileNotFoundError(f"Expected Markdown file not found: {md_path}")
    md_text = md_path.read_text(encoding="utf-8")

    (staging_dir / "LICENSE").write_text(_render_license(), encoding="utf-8")
    (staging_dir / "CITATION.cff").write_text(_render_citation_cff(meta), encoding="utf-8")
    (staging_dir / ".zenodo.json").write_text(_render_zenodo_json(meta), encoding="utf-8")
    (staging_dir / "README.md").write_text(_render_readme(meta), encoding="utf-8")
    (staging_dir / "index.html").write_text(_render_index_html(meta, md_text), encoding="utf-8")
    (staging_dir / "sitemap.xml").write_text(_render_sitemap(meta), encoding="utf-8")
    (staging_dir / ".nojekyll").write_text("", encoding="utf-8")

    return meta


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render repository and GitHub Pages files from paper.yaml.")
    parser.add_argument("--staging", required=True, type=Path, help="Staging workspace directory containing paper.yaml")
    parser.add_argument("--repo", default=None, help="Optional repository slug override")
    parser.add_argument("--doi", default=None, help="Optional DOI override")
    args = parser.parse_args(argv)

    meta = render_all(args.staging.resolve(), repo_override=args.repo, doi_override=args.doi)
    print(
        json.dumps(
            {
                "status": "ok",
                "staging": str(args.staging.resolve()),
                "slug": meta["slug"],
                "title_slug": meta["title_slug"],
                "doi": meta["doi"],
                "pages_url": meta["pages_url"],
                "pdf_url": meta["pdf_url"],
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
