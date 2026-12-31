"""Validated file facts. Expanded tags never duplicate a distribution file."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urljoin, urlsplit

from packaging.utils import (
    InvalidWheelFilename,
    canonicalize_name,
    parse_wheel_filename,
)

SCHEMA_VERSION = 1
POLICY_VERSION = 1


def canonical_bytes(value: Any) -> bytes:
    return (
        json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
        + "\n"
    ).encode()


def digest(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def utc(value: str) -> str:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() != UTC.utcoffset(parsed):
        raise ValueError("Upload/observation time must be UTC")
    return parsed.astimezone(UTC).isoformat().replace("+00:00", "Z")


@dataclass(frozen=True)
class Wheel:
    filename: str
    sha256: str | None
    size: int | None
    uploaded: str | None
    requires_python: str | None
    url: str
    yanked: bool
    yank_reason: str | None
    version: str | None
    build: str
    tags: tuple[str, ...]
    parse_error: str | None

    def key(self, project: str) -> str:
        return digest(canonical_bytes([project, self.filename, self.sha256]))

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def parse_file(row: dict[str, Any], project: str, api: tuple[int, int]) -> Wheel:
    filename = row.get("filename")
    if (
        not isinstance(filename, str)
        or not filename
        or "/" in filename
        or "\\" in filename
    ):
        raise ValueError("Invalid file basename")
    size = row.get("size")
    if size is None and api >= (1, 1):
        raise ValueError(f"Missing size: {filename}")
    if size is not None and (type(size) is not int or size < 0):
        raise ValueError(f"Invalid file size: {filename}")
    hashes = row.get("hashes")
    if not isinstance(hashes, dict):
        raise ValueError(f"Missing hashes object: {filename}")
    sha = hashes.get("sha256")
    if sha is not None and (
        not isinstance(sha, str) or not re.fullmatch(r"[a-fA-F0-9]{64}", sha)
    ):
        raise ValueError(f"Invalid SHA-256: {filename}")
    uploaded = row.get("upload-time")
    if uploaded is not None:
        if not isinstance(uploaded, str):
            raise ValueError("Invalid upload time")
        uploaded = utc(uploaded)
    requires = row.get("requires-python")
    if requires is not None and not isinstance(requires, str):
        raise ValueError("Invalid requires-python")
    yank = row.get("yanked", False)
    if not isinstance(yank, (bool, str)):
        raise ValueError("Invalid yanked field")
    # Even an empty reason represents an observed yank, not an available file.
    yanked = isinstance(yank, str) or yank is True
    url = row.get("url")
    if not isinstance(url, str):
        raise ValueError("Missing file URL")
    url = urljoin(f"https://pypi.org/simple/{project}/", url)
    parsed_url = urlsplit(url)
    if (
        parsed_url.scheme != "https"
        or not parsed_url.hostname
        or parsed_url.username
        or parsed_url.password
    ):
        raise ValueError("File URLs must be HTTPS without credentials")
    version, build, tags, error = None, "", (), None
    try:
        name, ver, build_tag, expanded = parse_wheel_filename(filename)
        if name != project:
            raise InvalidWheelFilename("Distribution name does not match project")
        version = str(ver)
        build = "".join(str(part) for part in build_tag)
        tags = tuple(sorted(str(tag) for tag in expanded))
    except InvalidWheelFilename as exc:
        error = str(exc)
    return Wheel(
        filename,
        sha.lower() if sha else None,
        size,
        uploaded,
        requires,
        url,
        yanked,
        yank if isinstance(yank, str) else None,
        version,
        build,
        tags,
        error,
    )


def parse_index(data: Any, project: str) -> tuple[list[Wheel], list[str], str]:
    if not isinstance(data, dict):
        raise ValueError("Index must be a JSON object")
    meta = data.get("meta", {})
    version = meta.get("api-version", "") if isinstance(meta, dict) else ""
    if not isinstance(version, str) or not re.fullmatch(r"1\.\d+", version):
        raise ValueError(f"Unsupported Simple API version: {version!r}")
    api = tuple(int(p) for p in version.split("."))
    name = data.get("name")
    if not isinstance(name, str) or canonicalize_name(name, validate=True) != project:
        raise ValueError("Index project identity does not match the request")
    rows = data.get("files")
    if not isinstance(rows, list) or not rows:
        raise ValueError("Empty or missing file listing; retaining previous catalog")
    versions = data.get("versions", [])
    if not isinstance(versions, list) or not all(isinstance(v, str) for v in versions):
        raise ValueError("Invalid versions list")
    if api >= (1, 1) and "versions" not in data:
        raise ValueError("Missing versions list")
    wheels: dict[str, Wheel] = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("filename"), str):
            raise ValueError("Invalid file record")
        if not row["filename"].lower().endswith(".whl"):
            continue
        wheel = parse_file(row, project, (api[0], api[1]))
        if wheel.filename in wheels and wheels[wheel.filename] != wheel:
            raise ValueError(f"Conflicting records for {wheel.filename}")
        wheels[wheel.filename] = wheel
    if not wheels:
        raise ValueError("No wheels listed; retaining previous catalog for review")
    # Preserve the release universe, including versions with no wheel in a series.
    versions = sorted(set(versions) | {w.version for w in wheels.values() if w.version})
    return (
        sorted(wheels.values(), key=lambda w: (w.filename, w.sha256 or "")),
        versions,
        version,
    )


def load_wheel(row: dict[str, Any], project: str) -> Wheel:
    """Revalidate saved rows, including parsed identity, instead of trusting caches."""
    wheel = parse_file(
        dict(
            filename=row["filename"],
            hashes={"sha256": row["sha256"]},
            size=row["size"],
            url=row["url"],
            yanked=row["yank_reason"]
            if row["yank_reason"] is not None
            else row["yanked"],
            **{
                "upload-time": row["uploaded"],
                "requires-python": row["requires_python"],
            },
        ),
        project,
        (1, 0),
    )
    if canonical_bytes(wheel.to_dict()) != canonical_bytes(row):
        raise ValueError("Saved wheel facts disagree with parsed identity")
    return wheel
