# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-2.0-or-later
"""Copernicus CDS API client using Python stdlib urllib (zero external packages).

Supports ~/.cdsapirc auto-discovery, modern CDS REST v1 (OGC API Processes),
streaming downloads with cancellation, and optional fallback to an already-
installed ``cdsapi`` package without ever attempting external package installs.
"""

from __future__ import annotations

import base64
import json
import os
import socket
import threading
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable, Dict, Optional, Tuple

from ..core.catalogs import CDS_DEFAULT_ENDPOINT


class CdsApiError(RuntimeError):
    """Clean, user-facing CDS API error (never dumps raw tracebacks or keys)."""


class CdsCancelled(RuntimeError):
    """Raised cleanly when the user cancels a running QgsTask."""


def cdsapirc_path() -> Path:
    return Path.home() / ".cdsapirc"


def read_cdsapirc(path: Optional[Path] = None) -> Tuple[bool, str, str]:
    """Read url & key from ~/.cdsapirc safely. Returns (found, url, key)."""
    rc = path or cdsapirc_path()
    if not rc.is_file():
        return False, CDS_DEFAULT_ENDPOINT, ""
    url = ""
    key = ""
    try:
        with open(rc, "r", encoding="utf-8") as f:
            for raw_line in f:
                line = raw_line.strip()
                if not line or line.startswith("#") or ":" not in line:
                    continue
                k, v = line.split(":", 1)
                k = k.strip().lower()
                v = v.strip()
                if k == "url":
                    url = v
                elif k == "key":
                    key = v
    except OSError:
        return False, CDS_DEFAULT_ENDPOINT, ""
    if not url:
        url = CDS_DEFAULT_ENDPOINT
    return bool(key), url.rstrip("/"), key


def has_cdsapi_installed() -> bool:
    """Return True only if cdsapi is already importable in QGIS Python."""
    try:
        import cdsapi  # noqa: F401
        return True
    except ImportError:
        return False


def _validate_url(url: str) -> str:
    clean = (url or "").strip().rstrip("/")
    parsed = urllib.parse.urlparse(clean)
    if parsed.scheme not in ("https", "http") or not parsed.netloc:
        raise CdsApiError(f"Invalid CDS endpoint URL: {url}")
    return clean


def _format_http_error(code: int, detail: str) -> str:
    d = detail.strip()
    if len(d) > 280:
        d = d[:277] + "..."
    if code == 401:
        return "HTTP 401 Unauthorized — Check your CDS API Key in Tab 3 (Settings)."
    if code == 403:
        extra = f" ({d})" if d else ""
        return (
            "HTTP 403 Forbidden — Accept the dataset licence/Terms of Use on "
            f"cds.climate.copernicus.eu and verify your API key.{extra}"
        )
    if code == 404:
        extra = f" ({d})" if d else ""
        return f"HTTP 404 Not Found — Dataset or endpoint path unavailable.{extra}"
    if code == 429:
        return "HTTP 429 Rate Limited — CDS queue limit reached; wait and retry."
    if code == 400:
        extra = f": {d}" if d else ""
        return f"HTTP 400 Bad Request — Parameter mismatch{extra}"
    if 500 <= code < 600:
        return f"HTTP {code} Server Error — Copernicus CDS service is temporarily unavailable."
    return f"HTTP {code} Error — {d or 'Unexpected response from CDS.'}"


def _extract_error_detail(body: bytes) -> str:
    if not body:
        return ""
    try:
        obj = json.loads(body.decode("utf-8", errors="replace"))
        for k in ("detail", "message", "title", "error", "traceback"):
            if k in obj and obj[k]:
                val = obj[k]
                if isinstance(val, dict):
                    return str(val.get("message") or val.get("detail") or val)
                return str(val)
    except (ValueError, TypeError, KeyError):
        return body.decode("utf-8", errors="replace").strip()
    return body.decode("utf-8", errors="replace").strip()


class CdsRestClient:
    """Stdlib urllib client for the Copernicus CDS API v1 (OGC API Processes)."""

    USER_AGENT = "ERA5Studio-QGIS/1"

    def __init__(
        self,
        endpoint: str,
        api_key: str,
        timeout: int = 45,
        poll_interval: float = 2.0,
        use_cdsapi_fallback: bool = False,
    ):
        self.endpoint = _validate_url(endpoint)
        self.api_key = (api_key or "").strip()
        self.timeout = max(10, int(timeout))
        self.poll_interval = max(1.0, float(poll_interval))
        self.use_cdsapi_fallback = bool(use_cdsapi_fallback)
        self._wait_event = threading.Event()

    def _headers(self, extra: Optional[Dict[str, str]] = None) -> Dict[str, str]:
        hdrs: Dict[str, str] = {
            "User-Agent": self.USER_AGENT,
            "Accept": "application/json",
        }
        if self.api_key:
            # New CDS API expects PRIVATE-TOKEN; legacy uid:key gets Basic fallback header if /v2 endpoint
            if self.endpoint.endswith("/v2") and ":" in self.api_key:
                tok = base64.b64encode(self.api_key.encode("utf-8")).decode("ascii")
                hdrs["Authorization"] = f"Basic {tok}"
            else:
                hdrs["PRIVATE-TOKEN"] = self.api_key
        if extra:
            hdrs.update(extra)
        return hdrs

    def _request_json(
        self,
        method: str,
        url: str,
        payload: Optional[dict] = None,
    ) -> dict:
        data = None
        extra_hdrs: Dict[str, str] = {}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            extra_hdrs["Content-Type"] = "application/json"

        req = urllib.request.Request(
            url=url,
            data=data,
            headers=self._headers(extra_hdrs),
            method=method,
        )
        if not req.full_url.startswith(("https://", "http://")):
            raise ValueError(f"Unsupported URL scheme: {req.full_url}")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:  # nosec B310
                raw = resp.read()
                if not raw:
                    return {}
                return json.loads(raw.decode("utf-8", errors="replace"))
        except urllib.error.HTTPError as exc:
            body = exc.read() if hasattr(exc, "read") else b""
            detail = _extract_error_detail(body)
            raise CdsApiError(_format_http_error(exc.code, detail)) from None
        except urllib.error.URLError as exc:
            reason = str(exc.reason) if hasattr(exc, "reason") else str(exc)
            raise CdsApiError(f"Network error contacting CDS: {reason}") from None
        except socket.timeout:
            raise CdsApiError("Connection to Copernicus CDS timed out.") from None
        except json.JSONDecodeError:
            raise CdsApiError("CDS returned non-JSON response. Check Endpoint URL.") from None
        except OSError as exc:
            raise CdsApiError(f"Connection failed: {exc}") from None

    def _sleep_interruptible(self, seconds: float, is_canceled: Optional[Callable[[], bool]]):
        remaining = max(0.0, seconds)
        while remaining > 0.0:
            if is_canceled and is_canceled():
                raise CdsCancelled("Cancelled by user.")
            step = min(0.5, remaining)
            self._wait_event.wait(step)
            remaining -= step

    def test_connection(self) -> Tuple[bool, str]:
        """Verify network reachability and API token validity."""
        if not self.api_key:
            return False, "API key is empty."

        # Authenticated endpoint on CDS REST v1
        test_url = f"{self.endpoint}/retrieve/v1/jobs?limit=1"
        try:
            self._request_json("GET", test_url)
            return True, f"Connected OK ({self.endpoint}). Token accepted."
        except CdsApiError as exc:
            msg = str(exc)
            # If /retrieve/v1/jobs returned 404 on a custom mirror, probe catalogue endpoint
            if "HTTP 404" in msg:
                try:
                    cat_url = f"{self.endpoint}/catalogue/v1/collections?limit=1"
                    self._request_json("GET", cat_url)
                    return True, f"Catalogue reachable ({self.endpoint}); verify key on first request."
                except CdsApiError as exc2:
                    return False, str(exc2)
            return False, msg

    def _download_stream(
        self,
        href: str,
        target_path: str,
        is_canceled: Optional[Callable[[], bool]] = None,
        log_cb: Optional[Callable[[str, str], None]] = None,
    ) -> str:
        parsed = urllib.parse.urlparse(href)
        if parsed.scheme not in ("https", "http"):
            raise CdsApiError("CDS returned an unsupported download URL scheme.")

        req = urllib.request.Request(href, headers={"User-Agent": self.USER_AGENT}, method="GET")
        os.makedirs(os.path.dirname(os.path.abspath(target_path)), exist_ok=True)
        part_path = target_path + ".part"

        if not req.full_url.startswith(("https://", "http://")):
            raise ValueError(f"Unsupported URL scheme: {req.full_url}")
        try:
            with urllib.request.urlopen(req, timeout=max(60, self.timeout)) as resp:  # nosec B310
                total_hdr = resp.headers.get("Content-Length")
                total_bytes = int(total_hdr) if total_hdr and total_hdr.isdigit() else 0
                received = 0
                with open(part_path, "wb") as out:
                    while True:
                        if is_canceled and is_canceled():
                            raise CdsCancelled("Download cancelled by user.")
                        chunk = resp.read(65536)
                        if not chunk:
                            break
                        out.write(chunk)
                        received += len(chunk)
                if log_cb:
                    mb = received / (1024.0 * 1024.0)
                    if total_bytes > 0:
                        log_cb("info", f"Downloaded {mb:.2f} MB")
                    else:
                        log_cb("info", f"Downloaded {mb:.2f} MB")
            os.replace(part_path, target_path)
            return target_path
        except CdsCancelled:
            if os.path.exists(part_path):
                try:
                    os.remove(part_path)
                except OSError:
                    pass
            raise
        except urllib.error.HTTPError as exc:
            if os.path.exists(part_path):
                try:
                    os.remove(part_path)
                except OSError:
                    pass
            raise CdsApiError(_format_http_error(exc.code, "Download stream error")) from None
        except (urllib.error.URLError, socket.timeout, OSError) as exc:
            if os.path.exists(part_path):
                try:
                    os.remove(part_path)
                except OSError:
                    pass
            raise CdsApiError(f"Download failed: {exc}") from None

    def _try_dismiss_job(self, job_id: str):
        if not job_id:
            return
        try:
            url = f"{self.endpoint}/retrieve/v1/jobs/{urllib.parse.quote(job_id)}"
            self._request_json("DELETE", url)
        except Exception as exc:  # best-effort job cancellation
            _ = exc

    def retrieve(
        self,
        dataset_id: str,
        request_payload: dict,
        target_path: str,
        is_canceled: Optional[Callable[[], bool]] = None,
        log_cb: Optional[Callable[[str, str], None]] = None,
        max_wait_seconds: int = 1800,
    ) -> str:
        """Submit, poll, and download one CDS dataset request."""
        if not self.api_key:
            raise CdsApiError("CDS API key is empty. Configure credentials in Tab 3 (Settings).")

        if self.use_cdsapi_fallback and has_cdsapi_installed():
            return self._retrieve_via_cdsapi(dataset_id, request_payload, target_path, log_cb)

        return self._retrieve_via_urllib(
            dataset_id, request_payload, target_path, is_canceled, log_cb, max_wait_seconds
        )

    def _retrieve_via_cdsapi(
        self,
        dataset_id: str,
        request_payload: dict,
        target_path: str,
        log_cb: Optional[Callable[[str, str], None]],
    ) -> str:
        if log_cb:
            log_cb("info", f"Using installed cdsapi fallback for {dataset_id}...")
        try:
            import cdsapi  # Optional runtime import only; never installed automatically
            client = cdsapi.Client(url=self.endpoint, key=self.api_key, quiet=True, progress=False)
            os.makedirs(os.path.dirname(os.path.abspath(target_path)), exist_ok=True)
            client.retrieve(dataset_id, request_payload, target_path)
            return target_path
        except Exception as exc:
            raise CdsApiError(f"cdsapi error: {exc}") from None

    def _retrieve_via_urllib(
        self,
        dataset_id: str,
        request_payload: dict,
        target_path: str,
        is_canceled: Optional[Callable[[], bool]],
        log_cb: Optional[Callable[[str, str], None]],
        max_wait_seconds: int,
    ) -> str:
        ds_safe = urllib.parse.quote(dataset_id.strip(), safe="-_")
        submit_url = f"{self.endpoint}/retrieve/v1/processes/{ds_safe}/execution"
        if log_cb:
            log_cb("info", f"Submitting CDS job: {dataset_id} ...")

        submit_resp = self._request_json("POST", submit_url, payload={"inputs": request_payload})
        job_id = str(submit_resp.get("jobID") or submit_resp.get("id") or "")
        if not job_id:
            raise CdsApiError("CDS accepted request but did not return a jobID.")

        status_url = f"{self.endpoint}/retrieve/v1/jobs/{urllib.parse.quote(job_id)}"
        results_url = f"{status_url}/results"

        elapsed = 0.0
        last_status = ""
        poll_wait = self.poll_interval

        while elapsed < max_wait_seconds:
            if is_canceled and is_canceled():
                self._try_dismiss_job(job_id)
                raise CdsCancelled("Job cancelled by user.")

            status_resp = self._request_json("GET", status_url)
            status = str(status_resp.get("status") or "").lower()
            if status != last_status:
                if log_cb:
                    log_cb("info", f"CDS job {job_id[:8]}… status: {status or 'queued'}")
                last_status = status

            if status == "successful":
                res_resp = self._request_json("GET", results_url)
                href = ""
                asset = res_resp.get("asset")
                if isinstance(asset, dict):
                    val = asset.get("value")
                    if isinstance(val, dict):
                        href = str(val.get("href") or "")
                if not href and isinstance(res_resp.get("links"), list):
                    for lk in res_resp["links"]:
                        if isinstance(lk, dict) and lk.get("href"):
                            href = str(lk["href"])
                            break
                if not href:
                    raise CdsApiError("CDS job completed but returned no download URL.")
                return self._download_stream(href, target_path, is_canceled, log_cb)

            if status in ("failed", "dismissed"):
                err_msg = _extract_error_detail(json.dumps(status_resp).encode("utf-8"))
                raise CdsApiError(f"CDS job {status}: {err_msg or 'No details provided.'}")

            self._sleep_interruptible(poll_wait, is_canceled)
            elapsed += poll_wait
            poll_wait = min(8.0, poll_wait * 1.25)

        self._try_dismiss_job(job_id)
        raise CdsApiError(f"CDS job timed out after {int(max_wait_seconds)} seconds.")
