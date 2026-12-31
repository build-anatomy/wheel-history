"""Prepare the pinned test-only axe script; report generation never imports this."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import tarfile
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = Path(__file__).with_name("axe-core.json")
MAX_ARCHIVE = 8 * 1024**2
MAX_SCRIPT = 4 * 1024**2


def verify(data: bytes, integrity: str) -> None:
    actual = "sha512-" + base64.b64encode(hashlib.sha512(data).digest()).decode()
    if actual != integrity:
        raise ValueError(
            "axe-core integrity mismatch; remove the cached asset and rerun prepare-accessibility"
        )


def asset_path() -> Path:
    version = json.loads(MANIFEST.read_text())["version"]
    return ROOT / ".cache" / "axe-core" / version / "axe.min.js"


def checked_asset() -> Path:
    """Offline validation for tests, including when setup used an existing cache."""
    path = asset_path()
    if not path.is_file():
        raise FileNotFoundError(
            "Missing axe-core asset; run pixi run -e browser-tests prepare-accessibility"
        )
    if path.stat().st_size > MAX_SCRIPT:
        raise ValueError("Cached axe-core script exceeds size limit")
    verify(path.read_bytes(), json.loads(MANIFEST.read_text())["script_integrity"])
    return path


def prepare() -> Path:
    if asset_path().exists():
        return checked_asset()
    manifest = json.loads(MANIFEST.read_text())
    with urlopen(manifest["url"], timeout=30) as response:
        content = response.read(MAX_ARCHIVE + 1)
    if len(content) > MAX_ARCHIVE:
        raise ValueError("axe-core archive exceeds download limit")
    verify(content, manifest["integrity"])
    # Never extract archive paths. Read only the single expected regular file.
    with tarfile.open(fileobj=io.BytesIO(content), mode="r:gz") as archive:
        member = archive.getmember("package/axe.min.js")
        if not member.isfile() or not 0 < member.size <= MAX_SCRIPT:
            raise ValueError("Invalid axe-core script member")
        stream = archive.extractfile(member)
        assert stream is not None
        script = stream.read(MAX_SCRIPT + 1)
    verify(script, manifest["script_integrity"])
    path = asset_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_bytes(script)
    temporary.replace(path)
    return checked_asset()


if __name__ == "__main__":
    print(prepare())
