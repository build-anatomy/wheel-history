"""Bounded JSON-index requests; this module never requests distribution files."""

from __future__ import annotations

import time
from collections.abc import Callable
from email.utils import parsedate_to_datetime

import httpx

from . import __version__
from .models import parse_index
from .storage import Store, now

ACCEPT = "application/vnd.pypi.simple.v1+json"
MAX_INDEX_BYTES = 64 * 1024**2


def retry_delay(value: str | None, attempt: int) -> float:
    if value:
        try:
            seconds = float(value)
        except ValueError:
            try:
                seconds = parsedate_to_datetime(value).timestamp() - time.time()
            except (TypeError, ValueError, OverflowError):
                seconds = 2**attempt
        # Do not retry sooner than a long Retry-After: defer to a later refresh.
        if seconds > 30:
            raise ValueError("Retry-After exceeds this refresh's retry budget")
        return max(0, seconds)
    return float(2**attempt)


def sync(
    store: Store,
    *,
    client: httpx.Client | None = None,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], str] = now,
    accept_removals: bool = False,
) -> dict:
    if client is None:
        with httpx.Client(
            timeout=httpx.Timeout(30, connect=10), follow_redirects=False
        ) as owned:
            return sync(
                store,
                client=owned,
                sleep=sleep,
                clock=clock,
                accept_removals=accept_removals,
            )
    checked = clock()
    requests = 0
    transferred = 0
    try:
        old = store.load()  # A 304 is useful only when the saved state validates.
        manifest = store.manifest()
        headers = {
            "Accept": ACCEPT,
            "User-Agent": f"wheel-history/{__version__} (Build Anatomy; PyPI wheel size history)",
        }
        if old is not None:
            for key, name in (
                ("etag", "If-None-Match"),
                ("last-modified", "If-Modified-Since"),
            ):
                if value := manifest.get("validators", {}).get(key):
                    headers[name] = value
        for attempt in range(3):
            try:
                requests += 1
                with client.stream(
                    "GET", f"https://pypi.org/simple/{store.project}/", headers=headers
                ) as response:
                    if response.status_code == 304:
                        if old is None:
                            raise ValueError("304 without a validated prior catalog")
                        store.status(checked, None)
                        return dict(
                            project=store.project,
                            changed=False,
                            cached=True,
                            requests=requests,
                            bytes=transferred,
                        )
                    if (
                        response.status_code in {429, 500, 502, 503, 504}
                        and attempt < 2
                    ):
                        sleep(retry_delay(response.headers.get("retry-after"), attempt))
                        continue
                    response.raise_for_status()
                    if (
                        response.headers.get("content-type", "")
                        .split(";", 1)[0]
                        .strip()
                        .lower()
                        != ACCEPT
                    ):
                        raise ValueError(
                            "Expected the Simple JSON API content type; HTML fallback is disabled"
                        )
                    body = bytearray()
                    for chunk in response.iter_bytes():
                        transferred += len(chunk)
                        body.extend(chunk)
                        if len(body) > MAX_INDEX_BYTES:
                            raise ValueError("Index exceeds response size limit")
                    import json

                    files, versions, api = parse_index(json.loads(body), store.project)
                    validators = {
                        k: response.headers[k]
                        for k in ("etag", "last-modified")
                        if k in response.headers
                    }
                    changed = store.publish(
                        files,
                        versions,
                        api,
                        checked,
                        validators,
                        accept_removals=accept_removals,
                    )
                    return dict(
                        project=store.project,
                        changed=changed,
                        cached=False,
                        requests=requests,
                        bytes=transferred,
                    )
            except httpx.TransportError:
                if attempt == 2:
                    raise
                sleep(2**attempt)
        raise ValueError("Request retry limit exhausted")
    except (ValueError, KeyError, TypeError, OSError, httpx.HTTPError) as exc:
        try:
            store.status(checked, str(exc))
        except (ValueError, KeyError, TypeError, OSError):
            # A corrupt/unwritable manifest cannot record failure. Preserve it,
            # report through the CLI, and let other projects refresh independently.
            pass
        return dict(
            project=store.project, error=str(exc), requests=requests, bytes=transferred
        )
