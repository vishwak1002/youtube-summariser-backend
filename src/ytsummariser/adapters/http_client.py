from __future__ import annotations

import logging
import os
from pathlib import Path

import httpx

logger = logging.getLogger(__name__)


def resolve_ssl_verify(*, ssl_verify: bool, ca_bundle_path: Path | None) -> bool | str:
    if ca_bundle_path is not None:
        return str(ca_bundle_path)
    if not ssl_verify:
        logger.warning(
            "TLS certificate verification is disabled (YTS_SSL_VERIFY=false). "
            "Use only on trusted corporate networks."
        )
        return False
    if ca_bundle := os.environ.get("SSL_CERT_FILE") or os.environ.get("REQUESTS_CA_BUNDLE"):
        return ca_bundle
    return True


def make_async_http_client(
    *,
    timeout_sec: float,
    ssl_verify: bool = True,
    ca_bundle_path: Path | None = None,
) -> httpx.AsyncClient:
    timeout = httpx.Timeout(timeout_sec, connect=30.0)
    verify = resolve_ssl_verify(ssl_verify=ssl_verify, ca_bundle_path=ca_bundle_path)
    return httpx.AsyncClient(timeout=timeout, verify=verify)
