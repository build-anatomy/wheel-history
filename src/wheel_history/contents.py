"""Budgeted downloads and a versioned CLI boundary to Build Anatomy.

Only this collection step downloads wheels. Render uses saved observations;
wheel code is never installed or executed. Cache identity includes the original
filename as well as the archive hash, since filenames carry wheel identity.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
from packaging.utils import parse_wheel_filename
from packaging.version import Version

from .models import canonical_bytes, digest, load_wheel
from .registry import Project
from .series import (
    all_series,
    default_plot_series,
    default_series,
    files_from,
    members,
    release_versions,
    representative_wheel,
)
from .storage import Store, atomic_write, now, read_json

PRODUCER = "0.3.0"
MAX_DOCUMENT = 64 * 1024 * 1024


def content_key(wheel: dict[str, Any]) -> str:
    return digest(canonical_bytes([wheel["filename"], wheel["sha256"], PRODUCER]))


def safe_url(url: str) -> None:
    parsed = urlsplit(url)
    if (
        parsed.scheme != "https"
        or parsed.hostname != "files.pythonhosted.org"
        or parsed.port not in (None, 443)
        or parsed.username
        or parsed.password
    ):
        raise ValueError("Wheel URL must use HTTPS on files.pythonhosted.org")


def analyzer_limits() -> None:
    # The analyzer reads ZIP metadata, but put bounds on malformed inputs too.
    # These limits apply only to the child process, never the history renderer.
    import resource

    resource.setrlimit(resource.RLIMIT_AS, (2 * 1024**3, 2 * 1024**3))
    resource.setrlimit(resource.RLIMIT_CPU, (90, 90))
    resource.setrlimit(resource.RLIMIT_FSIZE, (MAX_DOCUMENT, MAX_DOCUMENT))


def run_analyzer(*arguments: str) -> None:
    executable = shutil.which("build-anatomy")
    if executable is None:
        raise ValueError(
            "Build Anatomy is required; run in the Pixi analysis environment"
        )
    # The released CLI owns inspection, classification and comparison. Avoid
    # importing internal APIs or loading a sibling development checkout.
    result = subprocess.run(
        [executable, "wheel", *arguments],
        capture_output=True,
        text=True,
        timeout=120,
        preexec_fn=analyzer_limits if os.name == "posix" else None,
    )
    if result.returncode:
        raise ValueError("Build Anatomy failed: " + result.stderr[-2000:])


def validate_snapshot(data: dict[str, Any], wheel: dict[str, Any]) -> None:
    if (
        data.get("kind") != "build-anatomy.wheel-snapshot"
        or data.get("schema_version") != 1
        or data.get("classification_version") != 1
        or data.get("producer_version") != PRODUCER
    ):
        raise ValueError("Unsupported Build Anatomy snapshot version")
    identity = data.get("identity") or {}
    if (
        data.get("filename") != wheel["filename"]
        or data.get("sha256") != wheel["sha256"]
        or data["totals"]["archive_bytes"] != wheel["size"]
        or identity.get("distribution")
        != str(parse_wheel_filename(wheel["filename"])[0])
        or Version(identity["version"]) != Version(wheel["version"])
        or identity.get("build_tag") != wheel["build"]
        or sorted(identity["tags"]) != sorted(wheel["tags"])
    ):
        raise ValueError("Snapshot does not match the catalog wheel")
    totals = data["totals"]
    rows = data["members"]
    if (
        totals["file_count"] != len(rows)
        or totals["overhead_bytes"] < 0
        or len({r["path"] for r in rows}) != len(rows)
    ):
        raise ValueError("Invalid snapshot member inventory")
    for metric in ("compressed_bytes", "uncompressed_bytes"):
        if any(type(r[metric]) is not int or r[metric] < 0 for r in rows):
            raise ValueError("Invalid snapshot member size")
        if sum(r[metric] for r in rows) != totals[metric]:
            raise ValueError("Snapshot member totals do not reconcile")
    if totals["compressed_bytes"] + totals["overhead_bytes"] != wheel["size"]:
        raise ValueError("Snapshot archive total does not reconcile")


class Contents:
    def __init__(self, store: Store):
        self.path = store.path / "contents"
        self.project = store.project

    def index(self) -> dict[str, Any]:
        path = self.path / "index.json"
        data = read_json(path) if path.exists() else dict(schema_version=1, entries={})
        if data.get("schema_version") != 1 or not isinstance(data.get("entries"), dict):
            raise ValueError("Unsupported contents index")
        return data

    def load(self, wheel: dict[str, Any]) -> dict[str, Any] | None:
        entry = self.index()["entries"].get(content_key(wheel), {})
        if entry.get("state") != "complete":
            return None
        key = entry["snapshot_sha256"]
        if (
            not isinstance(key, str)
            or len(key) != 64
            or set(key) - set("0123456789abcdef")
        ):
            raise ValueError("Invalid snapshot digest")
        with gzip.open(self.path / f"{key}.json.gz", "rb") as stream:
            payload = stream.read(MAX_DOCUMENT + 1)
        if len(payload) > MAX_DOCUMENT or digest(payload) != key:
            raise ValueError("Snapshot digest or size mismatch")
        data = json.loads(payload)
        validate_snapshot(data, wheel)
        return data

    def record(self, wheel: dict[str, Any], data=None, error=None) -> None:
        load_wheel(wheel, self.project)
        index = self.index()
        entry = dict(wheel=wheel, checked=now(), state="failed", error=error)
        if data is not None:
            validate_snapshot(data, wheel)
            payload = canonical_bytes(data)
            if len(payload) > MAX_DOCUMENT:
                raise ValueError("Snapshot exceeds the metadata size limit")
            key = digest(payload)
            atomic_write(self.path / f"{key}.json.gz", gzip.compress(payload, mtime=0))
            entry.update(state="complete", snapshot_sha256=key, error=None)
        index["entries"][content_key(wheel)] = entry
        atomic_write(self.path / "index.json", canonical_bytes(index))

    def publication_files(self) -> list[Path]:
        """Validate every referenced object before promoting durable state."""
        paths = []
        if (self.path / "index.json").exists():
            paths.append(self.path / "index.json")
        for key, entry in self.index()["entries"].items():
            wheel = entry["wheel"]
            load_wheel(wheel, self.project)
            if key != content_key(wheel) or entry["state"] not in {
                "complete",
                "failed",
            }:
                raise ValueError("Invalid contents entry")
            if entry["state"] == "complete":
                self.load(wheel)
                paths.append(self.path / f"{entry['snapshot_sha256']}.json.gz")
        return paths


def plan_project(
    project: Project, store: Store, max_files=6, max_bytes=500_000_000
) -> dict[str, Any]:
    catalog = store.load()
    result: dict[str, Any] = dict(
        project=project.name,
        pairs=[],
        files=[],
        download_bytes=0,
        max_files=max_files,
        max_bytes=max_bytes,
    )
    if not catalog:
        return result
    versions = release_versions(catalog)[-2:]
    if len(versions) < 2:
        return result
    wheels = files_from(catalog)
    selected, _ = default_series(catalog, project)
    current = [s for s in all_series(wheels) if members(wheels, versions[-1], s)]
    platforms = default_plot_series(current, selected)
    if project.default_tags and selected:
        platforms = [selected] + [
            s for s in platforms if s.fields["os"] != selected.fields["os"]
        ]
    cache = Contents(store)
    used: set[str] = set()
    downloads = 0
    for series in platforms:
        pair: dict[str, Any] = dict(
            series=series.id,
            label=series.label.replace(" · CPython", ""),
            baseline=versions[0],
            candidate=versions[1],
            state="unavailable",
        )
        result["pairs"].append(pair)
        # Do not silently substitute an older release or another Python variant
        # when one endpoint is missing. The plan follows the plotted policy.
        endpoints = [representative_wheel(members(wheels, v, series)) for v in versions]
        if series.fields["runtime"] != ["CPython"] or any(w is None for w in endpoints):
            pair["reason"] = "No CPython wheel pair for the two latest stable releases"
            continue
        files = [w.to_dict() for w in endpoints if w is not None]
        pair["wheels"] = files
        if any(w["size"] is None or not w["sha256"] for w in files):
            pair["reason"] = "A verified download requires a known size and SHA-256"
            continue
        new = [w for w in files if content_key(w) not in used]
        missing = [w for w in new if cache.load(w) is None]
        cost = sum(w["size"] for w in missing)
        if (
            downloads + len(missing) > max_files
            or result["download_bytes"] + cost > max_bytes
        ):
            pair.update(
                state="budget", reason="Download budget exhausted; keep complete pairs"
            )
            continue
        pair["state"] = "ready"
        for w in new:
            result["files"].append(dict(wheel=w, cached=cache.load(w) is not None))
            used.add(content_key(w))
        downloads += len(missing)
        result["download_bytes"] += cost
    return result


def download(
    client: httpx.Client,
    wheel: dict[str, Any],
    destination: Path,
    on_chunk: Callable[[int], None] | None = None,
) -> int:
    url = wheel["url"]
    for _ in range(6):
        safe_url(url)
        with client.stream("GET", url, follow_redirects=False) as response:
            if response.is_redirect:
                url = str(response.url.join(response.headers["location"]))
                continue
            response.raise_for_status()
            sha = hashlib.sha256()
            count = 0
            with destination.open("wb") as out:
                for block in response.iter_bytes(64 * 1024):
                    count += len(block)
                    if on_chunk is not None:
                        on_chunk(len(block))
                    if count > wheel["size"]:
                        raise ValueError("Wheel download exceeds catalog size")
                    sha.update(block)
                    out.write(block)
            if count != wheel["size"] or sha.hexdigest() != wheel["sha256"]:
                raise ValueError("Wheel size or SHA-256 mismatch")
            return count
    raise ValueError("Too many wheel download redirects")


def collect_project(
    project: Project, store: Store, plan: dict[str, Any], client: httpx.Client
) -> dict[str, Any]:
    # Re-plan against the current trusted catalog and cache before any network
    # operation. A stale/edited plan cannot redirect downloads or exceed budget.
    expected = plan_project(project, store, plan["max_files"], plan["max_bytes"])
    if canonical_bytes(plan["pairs"]) != canonical_bytes(expected["pairs"]):
        raise ValueError("Plan is stale or modified; generate it again")
    cache = Contents(store)
    stats: dict[str, Any] = dict(
        project=project.name, downloaded=0, attempted=0, bytes=0, cached=0, failed=[]
    )
    for item in expected["files"]:
        wheel = item["wheel"]
        if cache.load(wheel) is not None:
            stats["cached"] += 1
            continue
        try:
            with tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                name = wheel["filename"]
                if Path(name).name != name or "\\" in name:
                    raise ValueError("Unsafe wheel basename")
                stats["attempted"] += 1
                download(
                    client,
                    wheel,
                    root / name,
                    on_chunk=lambda count: stats.update(bytes=stats["bytes"] + count),
                )
                stats["downloaded"] += 1
                snapshot = root / "snapshot.json"
                run_analyzer("inspect", str(root / name), "--json", str(snapshot))
                if snapshot.stat().st_size > MAX_DOCUMENT:
                    raise ValueError("Snapshot exceeds the metadata size limit")
                cache.record(wheel, read_json(snapshot))
        except (ValueError, OSError, httpx.HTTPError, subprocess.TimeoutExpired) as exc:
            cache.record(wheel, error=str(exc))
            stats["failed"].append(dict(filename=wheel["filename"], error=str(exc)))
    return stats
