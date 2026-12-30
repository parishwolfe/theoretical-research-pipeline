"""Central configuration, author defaults, slug helpers, and YAML/.env loaders."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import unicodedata
from pathlib import Path
from typing import Any

# Paths
SCRIPTS_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPTS_DIR.parent
BUILD_DIR = REPO_ROOT / "build"
TEMPLATES_DIR = REPO_ROOT / "templates"
CC_BY_4_LICENSE_TEMPLATE = TEMPLATES_DIR / "LICENSE-CC-BY-4.0.txt"

# Hardcoded Author Identity Defaults
AUTHOR_NAME = "Parish Wolfe"
AUTHOR_FAMILY = "Wolfe"
AUTHOR_GIVEN = "Parish"
AUTHOR_GITHUB_USER = "parishwolfe"
AUTHOR_GITHUB_URL = "https://github.com/parishwolfe"
AUTHOR_ORCID = "0009-0001-6178-0720"
AUTHOR_ORCID_URL = "https://orcid.org/0009-0001-6178-0720"

LICENSE_SPDX = "CC-BY-4.0"
LICENSE_ZENODO = "cc-by-4.0"
LICENSE_URL = "https://creativecommons.org/licenses/by/4.0/"
LICENSE_NAME = "Creative Commons Attribution 4.0 International"

GITHUB_PAGES_BASE = f"https://{AUTHOR_GITHUB_USER}.github.io"

# Research Hub (corpus / bibliography / canon)
HUB_REPO = f"{AUTHOR_GITHUB_USER}/{AUTHOR_GITHUB_USER}.github.io"
HUB_REPO_URL = f"https://github.com/{HUB_REPO}.git"
HUB_LOCAL_DIR = REPO_ROOT.parent / f"{AUTHOR_GITHUB_USER}.github.io"
HUB_CANONICAL_DOMAIN = "https://parishwolfe.com"
HUB_URL = f"https://{AUTHOR_GITHUB_USER}.github.io/"

# GitHub repository metadata limits & defaults
GITHUB_DESCRIPTION_MAX_LEN = 350
GITHUB_TOPIC_MAX_LEN = 50
GITHUB_MAX_TOPICS = 20
DEFAULT_PAPER_GITHUB_TOPICS = ("research-paper", "preprint", "open-science")

# Zenodo endpoints
ZENODO_PROD_URL = "https://zenodo.org"
ZENODO_SANDBOX_URL = "https://sandbox.zenodo.org"
DRY_RUN_DOI = "10.5281/zenodo.0000000"

# Extra search locations for Homebrew / user tools when invoked from non-login shells
EXTRA_BIN_DIRS = [
    "/opt/homebrew/bin",
    "/opt/homebrew/sbin",
    "/usr/local/bin",
    str(Path.home() / ".opencode" / "bin"),
    str(Path.home() / ".local" / "bin"),
]


def augmented_path(base_path: str | None = None) -> str:
    """Return PATH with standard Homebrew and user bin directories prepended if missing."""
    current = (base_path if base_path is not None else os.environ.get("PATH", "")).split(":")
    parts: list[str] = []
    for entry in [*EXTRA_BIN_DIRS, *current]:
        if entry and entry not in parts:
            parts.append(entry)
    return ":".join(parts)


def find_executable(name: str) -> str | None:
    """Locate an executable on PATH or standard Homebrew/user directories."""
    return shutil.which(name, path=augmented_path())


def load_dotenv(env_path: Path | None = None) -> dict[str, str]:
    """Parse key=value pairs from .env without logging secret values."""
    path = env_path or (REPO_ROOT / ".env")
    loaded: dict[str, str] = {}
    if not path.is_file():
        return loaded
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        if key:
            loaded[key] = val
    return loaded


def get_env_config(env_path: Path | None = None) -> dict[str, str]:
    """Merge .env file with process environment (process env takes precedence)."""
    merged = load_dotenv(env_path)
    for key, val in os.environ.items():
        if val:
            merged[key] = val
    return merged


def _ascii_normalize(text: str) -> str:
    normalized = unicodedata.normalize("NFKD", text)
    return normalized.encode("ascii", "ignore").decode("ascii")


def derive_repo_slug(title: str, custom_slug: str | None = None) -> str:
    """Derive a GitHub-safe repository slug (`<kebab-case-title>-paper`) or validate override."""
    if custom_slug:
        cleaned = custom_slug.strip().strip("/")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}", cleaned):
            raise ValueError(
                f"Invalid custom repository slug '{custom_slug}'. "
                "Use alphanumeric characters, hyphens, underscores, or periods."
            )
        return cleaned

    ascii_title = _ascii_normalize(title).lower()
    ascii_title = ascii_title.replace("'", "").replace("\u2019", "")
    kebab = re.sub(r"[^a-z0-9]+", "-", ascii_title).strip("-")
    if not kebab:
        kebab = "untitled"
    # Keep repository slug concise (< 80 chars) on hyphen boundary
    if len(kebab) > 72:
        kebab = kebab[:72].rsplit("-", 1)[0].strip("-") or kebab[:72]
    if not kebab.endswith("-paper"):
        kebab = f"{kebab}-paper"
    return kebab


def derive_title_slug(title: str) -> str:
    """Derive a clean Title_Slug filename stem (e.g. 'Unified_Theory_of_Systems')."""
    ascii_title = _ascii_normalize(title)
    ascii_title = ascii_title.replace("'", "").replace("\u2019", "")
    words = re.findall(r"[A-Za-z0-9]+", ascii_title)
    if not words:
        return "Untitled_Paper"
    minor_words = {
        "a", "an", "and", "as", "at", "by", "for", "from", "in", "into",
        "of", "on", "or", "the", "to", "via", "with",
    }
    formatted: list[str] = []
    for i, word in enumerate(words):
        if word.isupper() and len(word) >= 2:
            formatted.append(word)
        elif i > 0 and word.lower() in minor_words:
            formatted.append(word.lower())
        else:
            formatted.append(word[0].upper() + word[1:])
    stem = "_".join(formatted)
    if len(stem) > 96:
        stem = stem[:96].rsplit("_", 1)[0] or stem[:96]
    return stem


def normalize_github_topic(raw: str) -> str | None:
    """Normalize arbitrary text into a valid GitHub repository topic (a-z, 0-9, hyphens, <=50 chars)."""
    ascii_text = _ascii_normalize(str(raw)).lower()
    ascii_text = ascii_text.replace("'", "").replace("\u2019", "")
    topic = re.sub(r"[^a-z0-9]+", "-", ascii_text).strip("-")
    if not topic:
        return None
    if len(topic) > GITHUB_TOPIC_MAX_LEN:
        topic = (
            topic[:GITHUB_TOPIC_MAX_LEN].rsplit("-", 1)[0].strip("-")
            or topic[:GITHUB_TOPIC_MAX_LEN].strip("-")
        )
    if not topic or not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,48}[a-z0-9])?", topic):
        return None
    return topic


def _coerce_str_list(value: Any) -> list[str]:
    if isinstance(value, str):
        return [part.strip() for part in value.split(",") if part.strip()]
    if isinstance(value, (list, tuple)):
        return [str(item).strip() for item in value if item is not None and str(item).strip()]
    return []


def derive_repo_topics(meta: dict[str, Any], *, max_topics: int = GITHUB_MAX_TOPICS) -> list[str]:
    """Derive deduplicated, GitHub-valid repository topics from paper metadata."""
    candidates: list[str] = []
    candidates.extend(_coerce_str_list(meta.get("github_topics")))
    candidates.extend(_coerce_str_list(meta.get("topics")))
    candidates.extend(_coerce_str_list(meta.get("keywords")))
    candidates.extend(DEFAULT_PAPER_GITHUB_TOPICS)

    topics: list[str] = []
    seen: set[str] = set()
    for raw in candidates:
        normalized = normalize_github_topic(raw)
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        topics.append(normalized)
        if len(topics) >= max_topics:
            break
    return topics


def derive_repo_description(meta: dict[str, Any], *, max_len: int = GITHUB_DESCRIPTION_MAX_LEN) -> str:
    """Derive a clean, single-line GitHub repository description (<=350 chars) from paper metadata."""
    title = str(meta.get("title") or "").strip()
    subtitle = str(meta.get("subtitle") or "").strip()
    full_title = f"{title}: {subtitle}" if (title and subtitle) else title
    abstract = str(meta.get("abstract") or "").strip()
    first_sentence = abstract.split(".", 1)[0].strip() if abstract else ""
    if first_sentence and first_sentence[-1] not in ".!?":
        first_sentence = f"{first_sentence}."

    raw = (
        str(meta.get("repo_description") or "").strip()
        or str(meta.get("github_description") or "").strip()
        or str(meta.get("one_sentence_thesis") or "").strip()
        or full_title
        or first_sentence
    )
    if not raw:
        return ""

    # Strip lightweight inline markdown formatting while preserving math/identifiers
    cleaned = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", raw)
    cleaned = re.sub(r"\*\*(.+?)\*\*", r"\1", cleaned)
    cleaned = re.sub(r"__(.+?)__", r"\1", cleaned)
    cleaned = re.sub(r"(?<!\*)\*([^*]+?)\*(?!\*)", r"\1", cleaned)
    cleaned = re.sub(r"(?<!\w)_([^_]+?)_(?!\w)", r"\1", cleaned)
    cleaned = re.sub(r"`([^`]+)`", r"\1", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()

    if len(cleaned) <= max_len:
        return cleaned
    cutoff = max(1, max_len - 3)
    truncated = cleaned[:cutoff].rsplit(" ", 1)[0].rstrip(" ,;:-") or cleaned[:cutoff].rstrip()
    return f"{truncated}..."


def github_repo_url(slug: str) -> str:
    return f"https://github.com/{AUTHOR_GITHUB_USER}/{slug}"


def github_pages_url(slug: str) -> str:
    return f"{GITHUB_PAGES_BASE}/{slug}/"


def pdf_pages_url(slug: str, title_slug: str) -> str:
    return f"{GITHUB_PAGES_BASE}/{slug}/{title_slug}.pdf"


def hub_page_url(slug: str) -> str:
    return f"{HUB_CANONICAL_DOMAIN}/{slug}/"


def hub_pdf_url(slug: str, title_slug: str) -> str:
    return f"{HUB_CANONICAL_DOMAIN}/{slug}/{title_slug}.pdf"


def doi_url(doi: str) -> str:
    return f"https://doi.org/{doi}"


def zenodo_badge_url(doi: str) -> str:
    return f"https://zenodo.org/badge/DOI/{doi}.svg"


def yaml_quote(value: str) -> str:
    """Safely encode a string as a YAML double-quoted scalar."""
    return json.dumps(str(value), ensure_ascii=False)


def _parse_yaml_fallback(text: str) -> dict[str, Any]:
    """Minimal pure-Python YAML parser for simple key/value/list/block-scalar mappings."""
    result: dict[str, Any] = {}
    lines = text.splitlines()
    i = 0

    def unquote(s: str) -> Any:
        s = s.strip()
        if not s:
            return ""
        if s in ("true", "True"):
            return True
        if s in ("false", "False"):
            return False
        if s in ("null", "Null", "~"):
            return None
        if len(s) >= 2 and s[0] == '"' and s[-1] == '"':
            try:
                return json.loads(s)
            except json.JSONDecodeError:
                return s[1:-1]
        if len(s) >= 2 and s[0] == "'" and s[-1] == "'":
            return s[1:-1].replace("''", "'")
        if s.startswith("[") and s.endswith("]"):
            inner = s[1:-1].strip()
            if not inner:
                return []
            return [unquote(part) for part in inner.split(",")]
        return s

    while i < len(lines):
        raw = lines[i]
        stripped = raw.strip()
        if not stripped or stripped.startswith("#") or stripped == "---":
            i += 1
            continue
        if ":" not in raw or raw.startswith(" "):
            i += 1
            continue
        key, rest = raw.split(":", 1)
        key = key.strip()
        rest = rest.strip()
        if rest in ("|", "|-", "|+", ">", ">-", ">+"):
            fold = rest.startswith(">")
            block_lines: list[str] = []
            i += 1
            indent: int | None = None
            while i < len(lines):
                ln = lines[i]
                if ln.strip() == "":
                    block_lines.append("")
                    i += 1
                    continue
                curr_indent = len(ln) - len(ln.lstrip(" "))
                if curr_indent == 0:
                    break
                if indent is None:
                    indent = curr_indent
                block_lines.append(ln[min(indent, curr_indent) :])
                i += 1
            text_val = (" ".join(b.strip() for b in block_lines) if fold else "\n".join(block_lines)).strip()
            result[key] = text_val
            continue
        if rest == "":
            i += 1
            items: list[Any] = []
            nested: dict[str, Any] = {}
            is_list = False
            while i < len(lines):
                ln = lines[i]
                if not ln.strip() or ln.strip().startswith("#"):
                    i += 1
                    continue
                if not ln.startswith(" "):
                    break
                s = ln.strip()
                if s.startswith("- "):
                    is_list = True
                    items.append(unquote(s[2:]))
                elif ":" in s and not is_list:
                    nk, nv = s.split(":", 1)
                    nested[nk.strip()] = unquote(nv)
                i += 1
            result[key] = items if is_list else (nested if nested else "")
            continue
        result[key] = unquote(rest)
        i += 1
    return result


def load_yaml(path: Path) -> Any:
    """Parse a YAML file reliably using PyYAML, yq, ruby, or pure-Python fallback."""
    try:
        import yaml  # type: ignore

        return yaml.safe_load(path.read_text(encoding="utf-8"))
    except ImportError:
        pass

    yq_bin = find_executable("yq")
    if yq_bin:
        proc = subprocess.run(
            [yq_bin, "-o=json", ".", str(path)],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return json.loads(proc.stdout)

    ruby_bin = find_executable("ruby")
    if ruby_bin:
        proc = subprocess.run(
            [
                ruby_bin,
                "-ryaml",
                "-rjson",
                "-e",
                "puts JSON.generate(YAML.safe_load(File.read(ARGV[0]), permitted_classes: [Date, Time]))",
                str(path),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return json.loads(proc.stdout)

    return _parse_yaml_fallback(path.read_text(encoding="utf-8"))
