"""Pure-stdlib Zenodo REST API client (supports production and --sandbox)."""

from __future__ import annotations

import json
import ssl
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from config import ZENODO_PROD_URL, ZENODO_SANDBOX_URL

USER_AGENT = "theoretical-research-pipeline/1.0 (+https://github.com/parishwolfe/theoretical-research-pipeline)"


def _ssl_context() -> ssl.SSLContext:
    try:
        import certifi  # type: ignore

        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


class ZenodoAPIError(RuntimeError):
    """Raised on non-2xx responses from Zenodo REST API."""

    def __init__(self, status: int, message: str, body: str = "") -> None:
        self.status = status
        self.body = body
        super().__init__(f"Zenodo API HTTP {status}: {message}")


@dataclass(frozen=True)
class ReservedDeposition:
    deposition_id: str
    bucket_url: str
    doi: str
    draft_url: str


class ZenodoClient:
    def __init__(self, token: str, sandbox: bool = False, timeout: int = 120) -> None:
        if not token or not token.strip():
            raise ValueError("Zenodo API token must be non-empty.")
        self._token = token.strip()
        self.sandbox = sandbox
        self.base_url = ZENODO_SANDBOX_URL if sandbox else ZENODO_PROD_URL
        self.timeout = timeout
        self._ssl_ctx = _ssl_context()

    def _headers(self, content_type: str | None = None) -> dict[str, str]:
        headers = {
            "Authorization": f"Bearer {self._token}",
            "User-Agent": USER_AGENT,
            "Accept": "application/json",
        }
        if content_type:
            headers["Content-Type"] = content_type
        return headers

    def _request_json(
        self,
        method: str,
        url: str,
        payload: dict[str, Any] | None = None,
    ) -> Any:
        data: bytes | None = None
        content_type: str | None = None
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            content_type = "application/json"
        elif method in ("POST", "PUT"):
            data = b""

        req = urllib.request.Request(
            url,
            data=data,
            headers=self._headers(content_type=content_type),
            method=method,
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout, context=self._ssl_ctx) as resp:
                raw = resp.read().decode("utf-8")
                return json.loads(raw) if raw.strip() else {}
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            # Ensure token never leaks in error body
            safe_body = body.replace(self._token, "***REDACTED***")
            raise ZenodoAPIError(exc.code, f"{method} {url} failed: {safe_body}", body=safe_body) from exc
        except urllib.error.URLError as exc:
            raise ZenodoAPIError(0, f"Network error calling {url}: {exc.reason}") from exc

    def verify_credentials(self) -> None:
        """Confirm token is accepted by Zenodo deposit API."""
        url = f"{self.base_url}/api/deposit/depositions?size=1"
        self._request_json("GET", url)

    def prereserve_doi(self) -> ReservedDeposition:
        """Create a draft deposition and pre-reserve its Zenodo DOI."""
        url = f"{self.base_url}/api/deposit/depositions"
        resp = self._request_json("POST", url, payload={"metadata": {"prereserve_doi": True}})
        dep_id = str(resp.get("id") or "")
        bucket_url = str((resp.get("links") or {}).get("bucket") or "")
        prereserved = (resp.get("metadata") or {}).get("prereserve_doi") or {}
        doi = str(prereserved.get("doi") or "")
        draft_url = str((resp.get("links") or {}).get("html") or f"{self.base_url}/deposit/{dep_id}")
        if not dep_id or not bucket_url or not doi:
            raise ZenodoAPIError(
                500,
                f"Zenodo prereserve response missing id/bucket/doi: {json.dumps(resp)[:400]}",
            )
        return ReservedDeposition(
            deposition_id=dep_id,
            bucket_url=bucket_url,
            doi=doi,
            draft_url=draft_url,
        )

    def update_metadata(self, deposition_id: str, metadata: dict[str, Any]) -> dict[str, Any]:
        """Update draft deposition metadata while preserving pre-reserved Zenodo DOI."""
        clean_meta = dict(metadata)
        clean_meta.pop("doi", None)  # Let Zenodo mint its own pre-reserved DOI
        clean_meta["prereserve_doi"] = True
        url = f"{self.base_url}/api/deposit/depositions/{deposition_id}"
        return self._request_json("PUT", url, payload={"metadata": clean_meta})

    def upload_file(self, bucket_url: str, file_path: Path) -> dict[str, Any]:
        """Upload a binary file directly to the deposition bucket via PUT."""
        if not file_path.is_file():
            raise FileNotFoundError(f"Upload file not found: {file_path}")
        encoded_name = urllib.parse.quote(file_path.name)
        upload_url = f"{bucket_url.rstrip('/')}/{encoded_name}"
        raw_bytes = file_path.read_bytes()
        headers = self._headers(content_type="application/octet-stream")
        headers["Content-Length"] = str(len(raw_bytes))
        req = urllib.request.Request(upload_url, data=raw_bytes, headers=headers, method="PUT")
        try:
            with urllib.request.urlopen(req, timeout=max(self.timeout, 300), context=self._ssl_ctx) as resp:
                raw = resp.read().decode("utf-8")
                return json.loads(raw) if raw.strip() else {}
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace").replace(self._token, "***REDACTED***")
            raise ZenodoAPIError(exc.code, f"PUT {upload_url} failed: {body}", body=body) from exc
        except urllib.error.URLError as exc:
            raise ZenodoAPIError(0, f"Network error uploading to {upload_url}: {exc.reason}") from exc

    def publish(self, deposition_id: str) -> dict[str, Any]:
        """Publish the deposition, minting the pre-reserved Zenodo DOI permanently."""
        url = f"{self.base_url}/api/deposit/depositions/{deposition_id}/actions/publish"
        return self._request_json("POST", url)
