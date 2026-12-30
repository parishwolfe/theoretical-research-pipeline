#!/usr/bin/env python3
"""Zero-manual-step academic publishing pipeline orchestrator.

Usage:
    publish-paper <path/to/source.pdf> [--repo <custom-slug>] [--version v1.0.0]
                  [--sandbox] [--dry-run] [--model <provider/model>]
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from config import (
    AUTHOR_GITHUB_USER,
    AUTHOR_NAME,
    AUTHOR_ORCID,
    AUTHOR_ORCID_URL,
    BUILD_DIR,
    DRY_RUN_DOI,
    HUB_LOCAL_DIR,
    HUB_REPO,
    HUB_REPO_URL,
    HUB_URL,
    LICENSE_SPDX,
    LICENSE_URL,
    REPO_ROOT,
    augmented_path,
    derive_repo_description,
    derive_repo_slug,
    derive_repo_topics,
    doi_url,
    find_executable,
    get_env_config,
    github_pages_url,
    github_repo_url,
    hub_page_url,
    hub_pdf_url,
    load_yaml,
)
from render_repo_files import render_all
from validate_bundle import validate_staging
from zenodo_client import ReservedDeposition, ZenodoAPIError, ZenodoClient

TOTAL_STEPS = 10


@dataclass(frozen=True)
class PublishedZenodoRecord:
    version_doi: str
    concept_doi: str | None
    record_url: str


def _step(num: int, title: str) -> None:
    print(f"\n[{num}/{TOTAL_STEPS}] {title}", flush=True)


def _info(msg: str) -> None:
    print(f"  • {msg}", flush=True)


def _warn(msg: str) -> None:
    print(f"  ! WARNING: {msg}", file=sys.stderr, flush=True)


def _fail(msg: str, code: int = 1) -> None:
    print(f"\nERROR: {msg}", file=sys.stderr, flush=True)
    raise SystemExit(code)


def _subproc_env() -> dict[str, str]:
    env = dict(os.environ)
    env["PATH"] = augmented_path(env.get("PATH", ""))
    return env


def _run_cmd(
    cmd: list[str],
    *,
    cwd: Path | None = None,
    capture: bool = True,
    check: bool = True,
    env: dict[str, str] | None = None,
    input_text: str | None = None,
) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        env=env or _subproc_env(),
        input=input_text,
        capture_output=capture,
        text=True,
        check=False,
    )
    if check and proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise RuntimeError(f"Command failed (exit {proc.returncode}): {' '.join(cmd)}\n{detail}")
    return proc


def _opencode_service_url(stdout: str | None) -> str | None:
    """Return the background server URL printed by `opencode service status|start`, else None.

    opencode v2 prints the server URL (e.g. `http://127.0.0.1:49374`) when the service is
    running and the literal `stopped` when it is not, exiting 0 in both cases, so only an
    http(s) URL on stdout means the service is up.
    """
    for line in reversed((stdout or "").strip().splitlines()):
        parsed = urlparse(line.strip())
        if parsed.scheme in ("http", "https") and parsed.netloc:
            return line.strip()
    return None


def preflight_checks(
    pdf_path: Path,
    *,
    sandbox: bool,
    dry_run: bool,
) -> tuple[dict[str, str], str | None, bool]:
    """Run all preflight verifications.

    Returns:
        (tools_map, zenodo_token, use_opencode_standalone)
    """
    _step(1, "Preflight checks")

    if not pdf_path.is_file():
        _fail(f"Source PDF does not exist: {pdf_path}")
    header = pdf_path.read_bytes()[:5]
    if header != b"%PDF-":
        _fail(f"Input file does not appear to be a valid PDF (%PDF- header missing): {pdf_path}")
    _info(f"Source PDF verified: {pdf_path}")

    env_cfg = get_env_config()
    token_var = "ZENODO_SANDBOX_TOKEN" if sandbox else "ZENODO_TOKEN"
    token = env_cfg.get(token_var, "").strip() or None

    if dry_run:
        if token:
            _info(f"Loaded {token_var} from environment/.env (unused in --dry-run)")
        else:
            _info(f"{token_var} not set (not required in --dry-run)")
    else:
        if not token:
            if sandbox:
                _fail(
                    "ZENODO_SANDBOX_TOKEN is required when using --sandbox without --dry-run. "
                    f"Add ZENODO_SANDBOX_TOKEN=... to {REPO_ROOT / '.env'}."
                )
            _fail(
                "ZENODO_TOKEN is required for Zenodo publishing. "
                f"Ensure ZENODO_TOKEN=... is present in {REPO_ROOT / '.env'}."
            )
        _info(f"Loaded {token_var} (value redacted)")

    required_tools = ["tectonic", "opencode", "gh", "git"]
    tools: dict[str, str] = {}
    for name in required_tools:
        resolved = find_executable(name)
        if not resolved:
            _fail(f"Required executable '{name}' not found on PATH or standard Homebrew directories.")
        tools[name] = resolved
    _info(f"Tools located: tectonic, opencode, gh, git")

    # Verify gh authentication
    gh_auth = _run_cmd([tools["gh"], "auth", "status"], check=False)
    if gh_auth.returncode != 0:
        if dry_run:
            _warn("gh auth status returned non-zero (continuing because --dry-run is active).")
        else:
            _fail(f"GitHub CLI is not authenticated:\n{(gh_auth.stderr or gh_auth.stdout).strip()}")
    else:
        _info(f"GitHub CLI authenticated (target account: {AUTHOR_GITHUB_USER})")

    # Verify opencode background service or fallback to --standalone
    use_standalone = False
    svc_status = _run_cmd([tools["opencode"], "service", "status"], check=False)
    svc_url = _opencode_service_url(svc_status.stdout) if svc_status.returncode == 0 else None
    if svc_url:
        _info(f"OpenCode background service running at {svc_url}")
    else:
        status_text = (svc_status.stdout or svc_status.stderr or "").strip().splitlines()
        reported = status_text[-1][:80] if status_text else f"exit {svc_status.returncode}"
        _info(f"OpenCode background service not running (status: {reported}); attempting to start...")
        svc_start = _run_cmd([tools["opencode"], "service", "start"], check=False)
        start_url = _opencode_service_url(svc_start.stdout) if svc_start.returncode == 0 else None
        if start_url:
            _info(f"OpenCode background service started at {start_url}")
        else:
            _warn("Could not start OpenCode background service; will invoke opencode run with --standalone.")
            use_standalone = True

    # Verify Zenodo token early in live/sandbox mode
    if not dry_run and token:
        client = ZenodoClient(token=token, sandbox=sandbox)
        try:
            client.verify_credentials()
            target_label = "Zenodo Sandbox (sandbox.zenodo.org)" if sandbox else "Zenodo (zenodo.org)"
            _info(f"Verified credentials against {target_label}")
        except ZenodoAPIError as exc:
            _fail(f"Zenodo credential check failed: {exc}")

    return tools, token, use_standalone


def build_opencode_prompt(
    *,
    source_pdf: Path,
    staging_dir: Path,
    reserved_doi: str,
    version: str,
    date_utc: str,
    custom_slug: str | None,
) -> str:
    slug_directive = (
        f"Use this exact repository slug verbatim: `{custom_slug}`"
        if custom_slug
        else "Auto-derive `slug` as lowercase ASCII kebab-case `<kebab-case-title>-paper` (never double `-paper-paper`)."
    )
    repo_flag = f' --repo "{custom_slug}"' if custom_slug else ""
    slug_flag = f' --slug "{custom_slug}"' if custom_slug else ""

    return f"""Execute the complete `paper-publisher` document-engineering workflow headlessly for the paper below.

## Inputs
- **SOURCE_PDF:** `{source_pdf}`
- **STAGING_DIR:** `{staging_dir}`
- **REPO_ROOT:** `{REPO_ROOT}`
- **PYTHON_BIN:** `{sys.executable}`
- **RESERVED_DOI:** `{reserved_doi}`
- **VERSION:** `{version}`
- **DATE_PUBLISHED_UTC:** `{date_utc}`
- **SLUG_RULE:** {slug_directive}
- **AUTHOR:** `{AUTHOR_NAME}` (ORCID `{AUTHOR_ORCID}`, `{AUTHOR_ORCID_URL}`, GitHub `https://github.com/{AUTHOR_GITHUB_USER}`)
- **LICENSE:** `{LICENSE_SPDX}` (`{LICENSE_URL}`)

## Execution Checklist (perform all steps in order, zero interactive prompts)
1. Run `"{sys.executable}" "{REPO_ROOT}/scripts/pdf_tools.py" extract-text "{source_pdf}"` to inspect the full source PDF. If the paper includes figures, diagrams, or dense equations/tables, render pages to a temporary directory outside `{staging_dir}` (and delete that temp directory before finishing).
2. Write `{staging_dir}/paper.yaml` with `title`, `subtitle`, `abstract`, `keywords`, `topics` (6–12 lowercase ASCII kebab-case GitHub discoverability topics derived from the paper's domain, methods, and core concepts), `one_sentence_thesis` (plain text, <=350 chars — also used as the GitHub repository description), `slug`, `title_slug`, `date_published` (`{date_utc}`), `version` (`{version}`), `doi` (`{reserved_doi}`), `author`, and `license: "{LICENSE_SPDX}"`.
3. Write `{staging_dir}/<Title_Slug>.md` preserving word-for-word fidelity with the source PDF. Verify via:
   `"{sys.executable}" "{REPO_ROOT}/scripts/pdf_tools.py" verify-fidelity "{source_pdf}" "{staging_dir}/<Title_Slug>.md"`
   Fix any real omissions before continuing.
4. If the paper has figures/diagrams, redraw each cleanly as standalone SVG under `{staging_dir}/figures/<name>.svg` and convert to companion PDF via `pdf_tools.py svg-to-pdf` for Tectonic inclusion.
5. Write `{staging_dir}/<Title_Slug>.tex` for `tectonic` with:
   - Byline `Parish Wolfe · {date_utc[:4]}`
   - CC BY 4.0 license notice and reserved Zenodo DOI (`{reserved_doi}`) in header/footer or title block
   - Embedded PDF metadata via `\\hypersetup{{pdftitle=..., pdfauthor={{Parish Wolfe}}, pdfsubject=..., pdfkeywords=...}}`
6. Compile `{staging_dir}/<Title_Slug>.tex` into `{staging_dir}/<Title_Slug>.pdf` via `tectonic`. If `tectonic` fails, make at most ONE targeted self-repair attempt; if it still fails, log a clear warning, copy `{source_pdf}` to `{staging_dir}/<Title_Slug>.pdf`, update its PDF metadata via `pdf_tools.py update-metadata`, and set `pdf_fallback: true` in `paper.yaml`. Remove any stray TeX intermediate files.
7. Generate all repository & web files with the pre-reserved DOI, ORCID, and final GitHub Pages URL already embedded:
   `"{sys.executable}" "{REPO_ROOT}/scripts/render_repo_files.py" --staging "{staging_dir}" --doi "{reserved_doi}"{repo_flag}`
8. Validate the complete bundle and resolve any errors until `"passed": true`:
   `"{sys.executable}" "{REPO_ROOT}/scripts/validate_bundle.py" --staging "{staging_dir}" --doi "{reserved_doi}"{slug_flag}`

Do NOT run git, gh, or Zenodo API commands. Do NOT read `.env`.
"""


def run_opencode_stage(
    *,
    opencode_bin: str,
    source_pdf: Path,
    staging_dir: Path,
    reserved_doi: str,
    version: str,
    custom_slug: str | None,
    model: str | None,
    use_standalone: bool,
) -> None:
    date_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    prompt = build_opencode_prompt(
        source_pdf=source_pdf,
        staging_dir=staging_dir,
        reserved_doi=reserved_doi,
        version=version,
        date_utc=date_utc,
        custom_slug=custom_slug,
    )

    cmd = [
        opencode_bin,
        "run",
        "--agent",
        "paper-publisher",
        "--auto",
        "--archived",
        "--title",
        f"publish-paper: {source_pdf.stem}",
    ]
    if use_standalone:
        cmd.append("--standalone")
    if model:
        cmd.extend(["--model", model])
    cmd.append(prompt)

    _info(f"Invoking OpenCode agent 'paper-publisher' headlessly (staging: {staging_dir})")
    proc = subprocess.run(
        cmd,
        cwd=str(REPO_ROOT),
        env=_subproc_env(),
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"OpenCode agent 'paper-publisher' exited with status {proc.returncode}.")


def finalize_staging_location(
    staging_dir: Path,
    *,
    custom_slug: str | None,
    reserved_doi: str,
) -> tuple[Path, str, str, dict[str, Any]]:
    """Read paper.yaml, reconcile canonical slug, re-render if needed, and move to build/<slug>."""
    paper_yaml = staging_dir / "paper.yaml"
    if not paper_yaml.is_file():
        raise RuntimeError(f"OpenCode did not create {paper_yaml}")

    meta = load_yaml(paper_yaml)
    if not isinstance(meta, dict) or not meta.get("title"):
        raise RuntimeError("paper.yaml is missing a valid title mapping.")

    if custom_slug:
        final_slug = derive_repo_slug(str(meta["title"]), custom_slug=custom_slug)
    else:
        raw_slug = str(meta.get("slug") or "").strip() or None
        if raw_slug:
            # Ensure auto-derived slug is valid kebab-case ending in -paper
            final_slug = derive_repo_slug(raw_slug[:-6] if raw_slug.endswith("-paper") else raw_slug)
        else:
            final_slug = derive_repo_slug(str(meta["title"]))

    # If paper.yaml slug differed from normalized final_slug, sync paper.yaml and re-render repo/web files
    if str(meta.get("slug") or "").strip() != final_slug:
        _info(f"Normalizing slug '{meta.get('slug')}' -> '{final_slug}' and syncing repo/web files")
        yaml_text = paper_yaml.read_text(encoding="utf-8")
        if "\nslug:" in f"\n{yaml_text}":
            import re

            yaml_text = re.sub(r"(?m)^slug:\s*.*$", f'slug: "{final_slug}"', yaml_text, count=1)
        else:
            yaml_text = yaml_text.rstrip() + f'\nslug: "{final_slug}"\n'
        paper_yaml.write_text(yaml_text, encoding="utf-8")
        render_all(staging_dir, repo_override=final_slug, doi_override=reserved_doi)
        meta = load_yaml(paper_yaml)

    final_staging_dir = BUILD_DIR / final_slug
    if staging_dir.resolve() != final_staging_dir.resolve():
        if final_staging_dir.exists():
            shutil.rmtree(final_staging_dir)
        shutil.move(str(staging_dir), str(final_staging_dir))
        _info(f"Moved staging workspace to canonical path: {final_staging_dir}")

    title_slug = str(meta.get("title_slug") or "").strip()
    return final_staging_dir, final_slug, title_slug, meta


def publish_to_github(
    *,
    tools: dict[str, str],
    staging_dir: Path,
    slug: str,
    title_slug: str,
    title: str,
    version: str,
    doi: str,
    description: str = "",
    topics: list[str] | None = None,
) -> tuple[str, str, str]:
    """Create GitHub repository with metadata/topics, enable GitHub Pages, and publish release with canonical PDF."""
    git_bin = tools["git"]
    gh_bin = tools["gh"]
    pages_url = github_pages_url(slug)

    _step(5, f"Creating GitHub repository {AUTHOR_GITHUB_USER}/{slug} and pushing")
    _run_cmd([git_bin, "init", "-b", "main"], cwd=staging_dir)
    _run_cmd([git_bin, "add", "-A"], cwd=staging_dir)
    _run_cmd([git_bin, "commit", "-m", f"Initial publication: {title} ({version})"], cwd=staging_dir)
    create_cmd = [
        gh_bin,
        "repo",
        "create",
        f"{AUTHOR_GITHUB_USER}/{slug}",
        "--public",
        "--source=.",
        "--remote=origin",
        "--push",
        "--homepage",
        pages_url,
    ]
    if description:
        create_cmd.extend(["--description", description])
    _run_cmd(create_cmd, cwd=staging_dir)
    repo_url = github_repo_url(slug)
    _info(f"Pushed repository: {repo_url}")
    if description:
        _info(f"Set repository description: {description}")
    _info(f"Set repository homepage: {pages_url}")

    if topics:
        topic_cmd = [gh_bin, "repo", "edit", f"{AUTHOR_GITHUB_USER}/{slug}"]
        for topic in topics:
            topic_cmd.extend(["--add-topic", topic])
        topic_proc = _run_cmd(topic_cmd, cwd=staging_dir, check=False)
        if topic_proc.returncode == 0:
            _info(f"Applied {len(topics)} GitHub topics: {', '.join(topics)}")
        else:
            _warn(
                f"Failed to apply GitHub topics (exit {topic_proc.returncode}): "
                f"{(topic_proc.stderr or topic_proc.stdout).strip()}"
            )

    _step(6, "Enabling GitHub Pages")
    pages_proc = _run_cmd(
        [
            gh_bin,
            "api",
            "-X",
            "POST",
            f"/repos/{AUTHOR_GITHUB_USER}/{slug}/pages",
            "-f",
            "source[branch]=main",
            "-f",
            "source[path]=/",
        ],
        cwd=staging_dir,
        check=False,
    )
    if pages_proc.returncode == 0:
        _info(f"Enabled GitHub Pages: {pages_url}")
    else:
        combined = f"{pages_proc.stdout}\n{pages_proc.stderr}".lower()
        if "already exists" in combined or "already enabled" in combined or "409" in combined:
            _info(f"GitHub Pages already enabled: {pages_url}")
        else:
            raise RuntimeError(
                f"Failed to enable GitHub Pages (exit {pages_proc.returncode}): "
                f"{(pages_proc.stderr or pages_proc.stdout).strip()}"
            )

    _step(7, f"Creating GitHub release {version}")
    pdf_filename = f"{title_slug}.pdf"
    release_notes = f"Initial publication. Zenodo DOI: {doi_url(doi)}"
    _run_cmd(
        [
            gh_bin,
            "release",
            "create",
            version,
            pdf_filename,
            "--title",
            version,
            "--notes",
            release_notes,
        ],
        cwd=staging_dir,
    )
    release_url = f"{repo_url}/releases/tag/{version}"
    _info(f"Created release: {release_url}")

    return repo_url, pages_url, release_url


def publish_to_zenodo(
    *,
    client: ZenodoClient,
    deposition: ReservedDeposition,
    staging_dir: Path,
    title_slug: str,
) -> PublishedZenodoRecord:
    """Upload metadata & canonical PDF to Zenodo and publish the pre-reserved DOI."""
    _step(8, f"Uploading metadata & PDF to Zenodo and publishing (deposition {deposition.deposition_id})")
    zenodo_json_path = staging_dir / ".zenodo.json"
    zenodo_meta = json.loads(zenodo_json_path.read_text(encoding="utf-8"))

    client.update_metadata(deposition.deposition_id, zenodo_meta)
    _info("Updated deposition metadata from .zenodo.json")

    pdf_path = staging_dir / f"{title_slug}.pdf"
    client.upload_file(deposition.bucket_url, pdf_path)
    _info(f"Uploaded canonical PDF: {pdf_path.name} ({pdf_path.stat().st_size:,} bytes)")

    published = client.publish(deposition.deposition_id)
    published_doi = str(published.get("doi") or deposition.doi).strip()
    concept_doi = str(published.get("conceptdoi") or "").strip() or None
    if not concept_doi and not client.sandbox:
        concept_recid = str(published.get("conceptrecid") or "").strip()
        if concept_recid.isdigit():
            concept_doi = f"10.5281/zenodo.{concept_recid}"
    record_url = str((published.get("links") or {}).get("record_html") or doi_url(published_doi))
    if published_doi != deposition.doi:
        _warn(f"Published DOI ({published_doi}) differs from pre-reserved DOI ({deposition.doi}).")
    _info(f"Published Zenodo record: {record_url} (DOI: {published_doi})")
    if concept_doi and concept_doi != published_doi:
        _info(f"Concept DOI: {concept_doi}")
    return PublishedZenodoRecord(
        version_doi=published_doi,
        concept_doi=concept_doi,
        record_url=record_url,
    )


def build_hub_payload(
    *,
    slug: str,
    title_slug: str,
    meta: dict[str, Any],
    version_doi: str,
    concept_doi: str | None,
) -> dict[str, Any]:
    """Build a canonical data/papers.json entry for the research hub."""
    base_title = str(meta.get("title") or slug).strip()
    subtitle = str(meta.get("subtitle") or "").strip()
    full_title = f"{base_title}: {subtitle}" if subtitle else base_title
    date_pub = str(meta.get("date_published") or "").strip() or dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    abstract = str(meta.get("abstract") or "").strip()
    primary_doi = concept_doi or version_doi
    return {
        "slug": slug,
        "title": full_title,
        "date": date_pub,
        "status": "published",
        "provenance": "pipeline",
        "concept_doi": concept_doi,
        "version_doi": version_doi,
        "doi_url": doi_url(primary_doi),
        "page_url": hub_page_url(slug),
        "pdf_url": hub_pdf_url(slug, title_slug),
        "repo_url": github_repo_url(slug),
        "abstract": abstract,
    }


def register_on_research_hub(
    *,
    tools: dict[str, str],
    hub_dir: Path,
    payload: dict[str, Any],
) -> str:
    """Update local research hub (data/papers.json, index.html, sitemap.xml, papers.bib) and push to main."""
    git_bin = tools["git"]
    slug = str(payload["slug"])

    _step(9, f"Updating research hub corpus & bibliography ({HUB_REPO})")

    if not hub_dir.exists():
        _info(f"Local hub clone not found at {hub_dir}; cloning {HUB_REPO_URL}...")
        hub_dir.parent.mkdir(parents=True, exist_ok=True)
        _run_cmd([git_bin, "clone", HUB_REPO_URL, str(hub_dir)])
    elif not (hub_dir / ".git").exists():
        raise RuntimeError(f"Hub path exists but is not a git repository: {hub_dir}")

    status_proc = _run_cmd([git_bin, "status", "--porcelain"], cwd=hub_dir)
    if status_proc.stdout.strip():
        raise RuntimeError(
            f"Local research hub has uncommitted changes at {hub_dir}; "
            "refusing to auto-commit over dirty working tree."
        )

    _run_cmd([git_bin, "pull", "--ff-only", "origin", "main"], cwd=hub_dir)
    _info(f"Synced local hub at {hub_dir} with origin/main")

    upsert_script = hub_dir / "scripts" / "upsert.py"
    build_script = hub_dir / "scripts" / "build.py"
    if not upsert_script.is_file() or not build_script.is_file():
        raise RuntimeError(f"Missing scripts/upsert.py or scripts/build.py in {hub_dir}")

    payload_json = json.dumps(payload, ensure_ascii=False)
    upsert_proc = _run_cmd(
        [sys.executable, str(upsert_script)],
        cwd=hub_dir,
        input_text=payload_json,
    )
    action_label = "upserted"
    try:
        action_label = str(json.loads(upsert_proc.stdout).get("action") or "upserted")
    except json.JSONDecodeError:
        pass
    _info(f"Merged {slug} into data/papers.json ({action_label})")

    _run_cmd([sys.executable, str(build_script)], cwd=hub_dir)
    _info("Rebuilt index.html, sitemap.xml, and papers.bib")

    tracked_files = ["data/papers.json", "index.html", "sitemap.xml", "papers.bib"]
    _run_cmd([git_bin, "add", *tracked_files], cwd=hub_dir)

    diff_check = _run_cmd([git_bin, "diff", "--cached", "--quiet"], cwd=hub_dir, check=False)
    if diff_check.returncode == 0:
        _info("Research hub already up to date (no changes to commit)")
        return f"up to date ({HUB_URL})"

    _run_cmd([git_bin, "commit", "-m", f"Register paper: {slug}"], cwd=hub_dir)
    _run_cmd([git_bin, "push", "origin", "main"], cwd=hub_dir)
    _info(f"Pushed updated corpus, bibliography, and index to {HUB_REPO} (main)")
    return f"updated & pushed ({HUB_URL})"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="publish-paper",
        description="Zero-manual-step publishing pipeline: PDF -> Markdown/LaTeX/PDF -> GitHub Pages -> Zenodo DOI -> Research Hub.",
    )
    parser.add_argument("pdf", type=Path, help="Path to source academic PDF")
    parser.add_argument(
        "--repo",
        default=None,
        help="Custom GitHub repository slug (default: auto-derived <kebab-case-title>-paper)",
    )
    parser.add_argument(
        "--version",
        default="v1.0.0",
        help="Release version tag (default: v1.0.0)",
    )
    parser.add_argument(
        "--sandbox",
        action="store_true",
        help="Target Zenodo Sandbox (https://sandbox.zenodo.org) using ZENODO_SANDBOX_TOKEN",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Build and validate all artifacts locally without calling GitHub or Zenodo",
    )
    parser.add_argument(
        "--model",
        default=None,
        help="Optional OpenCode model override (format: provider/model)",
    )
    parser.add_argument(
        "--skip-hub",
        action="store_true",
        help=f"Skip updating the {HUB_REPO} research hub corpus & bibliography",
    )
    parser.add_argument(
        "--hub-dir",
        type=Path,
        default=HUB_LOCAL_DIR,
        help=f"Local path to {HUB_REPO} checkout (default: {HUB_LOCAL_DIR})",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    source_pdf = args.pdf.expanduser().resolve()

    custom_slug: str | None = None
    if args.repo:
        try:
            custom_slug = derive_repo_slug("", custom_slug=args.repo)
        except ValueError as exc:
            _fail(str(exc))

    # 1. Preflight
    tools, zenodo_token, use_standalone = preflight_checks(
        source_pdf,
        sandbox=args.sandbox,
        dry_run=args.dry_run,
    )

    # 2. Pre-reserve Zenodo DOI
    zenodo_client: ZenodoClient | None = None
    deposition: ReservedDeposition | None = None
    if args.dry_run:
        _step(2, "Pre-reserve Zenodo DOI (skipped in --dry-run)")
        reserved_doi = DRY_RUN_DOI
        _info(f"Using dry-run placeholder DOI: {reserved_doi}")
    else:
        _step(2, "Pre-reserving Zenodo DOI")
        assert zenodo_token is not None
        zenodo_client = ZenodoClient(token=zenodo_token, sandbox=args.sandbox)
        try:
            deposition = zenodo_client.prereserve_doi()
        except ZenodoAPIError as exc:
            _fail(f"Failed to pre-reserve Zenodo DOI: {exc}")
        reserved_doi = deposition.doi
        _info(f"Reserved DOI: {reserved_doi} (deposition_id={deposition.deposition_id})")

    # 3. Staging workspace & OpenCode run
    _step(3, "Workspace setup & OpenCode document engineering")
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    initial_slug = custom_slug or derive_repo_slug(source_pdf.stem)
    staging_dir = BUILD_DIR / initial_slug
    if staging_dir.exists():
        shutil.rmtree(staging_dir)
    staging_dir.mkdir(parents=True, exist_ok=True)

    try:
        run_opencode_stage(
            opencode_bin=tools["opencode"],
            source_pdf=source_pdf,
            staging_dir=staging_dir,
            reserved_doi=reserved_doi,
            version=args.version,
            custom_slug=custom_slug,
            model=args.model,
            use_standalone=use_standalone,
        )
        final_staging_dir, final_slug, title_slug, meta = finalize_staging_location(
            staging_dir,
            custom_slug=custom_slug,
            reserved_doi=reserved_doi,
        )
    except Exception as exc:
        if deposition:
            _warn(f"An unpublished Zenodo draft remains at {deposition.draft_url} (id={deposition.deposition_id}).")
        _fail(f"OpenCode document-engineering stage failed: {exc}")

    # 4. Validation Gate
    _step(4, "Validation gate")
    passed, errors, validated_meta = validate_staging(
        final_staging_dir,
        expected_doi=reserved_doi,
        expected_slug=final_slug,
        forbidden_secrets=[zenodo_token] if zenodo_token else None,
    )
    if not passed:
        for err in errors:
            print(f"  ✗ {err}", file=sys.stderr)
        if deposition:
            _warn(f"Aborted before publishing. Unpublished Zenodo draft: {deposition.draft_url}")
        _fail(f"Validation gate failed with {len(errors)} error(s). Staging preserved at: {final_staging_dir}")

    _info(f"Validation gate PASSED for {final_slug} ({title_slug}.pdf / .md / .tex + repo & web files)")

    resolved_meta = dict(meta)
    resolved_meta.update(validated_meta)
    title = str(resolved_meta.get("title") or final_slug)
    repo_description = derive_repo_description(resolved_meta)
    repo_topics = derive_repo_topics(resolved_meta)
    hub_dir = args.hub_dir.expanduser().resolve()

    # 5-9. Publish & register on research hub (or skip in --dry-run / --sandbox)
    concept_doi: str | None = None
    if args.dry_run:
        _step(5, "GitHub Repo & Push (skipped in --dry-run)")
        _info(f"Would set description: {repo_description}")
        _info(f"Would set homepage: {github_pages_url(final_slug)}")
        _info(f"Would apply topics ({len(repo_topics)}): {', '.join(repo_topics)}")
        _step(6, "Enable GitHub Pages (skipped in --dry-run)")
        _step(7, "GitHub Release (skipped in --dry-run)")
        _step(8, "Zenodo Upload & Publish (skipped in --dry-run)")
        _step(9, "Update research hub corpus & bibliography (skipped in --dry-run)")
        repo_url = github_repo_url(final_slug)
        pages_url = github_pages_url(final_slug)
        release_url = f"{repo_url}/releases/tag/{args.version}"
        final_doi = reserved_doi
        zenodo_record_url = doi_url(final_doi)
        hub_status = "skipped (--dry-run)"
    else:
        assert zenodo_client is not None and deposition is not None
        try:
            repo_url, pages_url, release_url = publish_to_github(
                tools=tools,
                staging_dir=final_staging_dir,
                slug=final_slug,
                title_slug=title_slug,
                title=title,
                version=args.version,
                doi=reserved_doi,
                description=repo_description,
                topics=repo_topics,
            )
            published_zenodo = publish_to_zenodo(
                client=zenodo_client,
                deposition=deposition,
                staging_dir=final_staging_dir,
                title_slug=title_slug,
            )
            final_doi = published_zenodo.version_doi
            concept_doi = published_zenodo.concept_doi
            zenodo_record_url = published_zenodo.record_url
        except Exception as exc:
            _warn(f"Publishing interrupted. Zenodo draft URL: {deposition.draft_url}")
            _fail(str(exc))

        if args.sandbox:
            _step(9, "Update research hub corpus & bibliography (skipped in --sandbox)")
            hub_status = "skipped (--sandbox)"
        elif args.skip_hub:
            _step(9, "Update research hub corpus & bibliography (skipped via --skip-hub)")
            hub_status = "skipped (--skip-hub)"
        else:
            hub_payload = build_hub_payload(
                slug=final_slug,
                title_slug=title_slug,
                meta=resolved_meta,
                version_doi=final_doi,
                concept_doi=concept_doi,
            )
            try:
                hub_status = register_on_research_hub(
                    tools=tools,
                    hub_dir=hub_dir,
                    payload=hub_payload,
                )
            except Exception as exc:
                _warn(f"Research hub update failed (paper IS published on GitHub & Zenodo): {exc}")
                _warn(
                    f"Manual recovery: cd {hub_dir} && python3 scripts/bootstrap.py && python3 scripts/build.py "
                    "&& git add data/papers.json index.html sitemap.xml papers.bib && git commit -m "
                    f'"Register paper: {final_slug}" && git push origin main'
                )
                hub_status = f"FAILED ({exc})"

    # 10. Summary
    _step(10, "Publication Summary")
    mode_label = "DRY RUN (local only — nothing pushed)" if args.dry_run else ("SANDBOX" if args.sandbox else "PUBLISHED")
    print("=" * 72)
    print(f"  Status:          {mode_label}")
    print(f"  Title:           {title}")
    print(f"  Slug:            {final_slug}")
    print(f"  Artifacts Stem:  {title_slug} (.pdf, .md, .tex)")
    print(f"  Version:         {args.version}")
    print(f"  Staging Dir:     {final_staging_dir}")
    print(f"  GitHub Repo:     {repo_url}")
    print(f"  GitHub Desc:     {repo_description}")
    print(f"  GitHub Topics:   {', '.join(repo_topics)}")
    print(f"  GitHub Pages:    {pages_url}")
    print(f"  GitHub Release:  {release_url}")
    print(f"  Zenodo DOI:      {doi_url(final_doi)}")
    if concept_doi and concept_doi != final_doi:
        print(f"  Concept DOI:     {doi_url(concept_doi)}")
    if not args.dry_run and zenodo_record_url != doi_url(final_doi):
        print(f"  Zenodo Record:   {zenodo_record_url}")
    print(f"  Research Hub:    {hub_status}")
    print("=" * 72)
    return 0


if __name__ == "__main__":
    sys.exit(main())
