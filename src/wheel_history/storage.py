"""Atomic per-project generations; a manifest publishes only validated data."""

from __future__ import annotations

import json
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .models import (
    POLICY_VERSION,
    SCHEMA_VERSION,
    Wheel,
    canonical_bytes,
    digest,
    load_wheel,
    utc,
)


def now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        temporary = Path(out.name)
        try:
            out.write(data)
            out.flush()
            import os

            os.fsync(out.fileno())
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def read_json(path: Path) -> dict[str, Any]:
    result = json.loads(path.read_bytes())
    if not isinstance(result, dict):
        raise ValueError(f"Expected object in {path}")
    return result


class Store:
    def __init__(self, root: Path, project: str):
        self.path = root / project
        self.project = project

    def manifest(self) -> dict[str, Any]:
        path = self.path / "manifest.json"
        if not path.exists():
            return {}
        data = read_json(path)
        if (
            data.get("schema_version") != SCHEMA_VERSION
            or data.get("project") != self.project
        ):
            raise ValueError("Unsupported or mismatched project manifest")
        return data

    def load(self) -> dict[str, Any] | None:
        manifest = self.manifest()
        key = manifest.get("catalog_sha256")
        if key is None:
            return None
        if (
            not isinstance(key, str)
            or len(key) != 64
            or any(c not in "0123456789abcdef" for c in key)
        ):
            raise ValueError("Invalid catalog digest")
        payload = (self.path / "catalogs" / f"{key}.json").read_bytes()
        if digest(payload) != key:
            raise ValueError("Catalog digest mismatch")
        data = json.loads(payload)
        self.validate(data)
        return data

    def validate(self, data: dict[str, Any]) -> None:
        if (
            data.get("schema_version") != SCHEMA_VERSION
            or data.get("policy_version") != POLICY_VERSION
        ):
            raise ValueError("Unsupported catalog schema or policy")
        if data.get("project") != self.project:
            raise ValueError("Catalog project mismatch")
        files = [load_wheel(r, self.project) for r in data["files"]]
        if len({w.filename for w in files}) != len(files):
            raise ValueError("Duplicate catalog filenames")
        if not all(isinstance(v, str) for v in data["versions"]):
            raise ValueError("Invalid saved versions")
        for event in data["events"]:
            utc(event["observed_at"])
            if event["kind"] not in {"listed", "removed", "changed"}:
                raise ValueError("Unknown listing event")
            for side in ("before", "after"):
                if event[side] is not None:
                    load_wheel(event[side], self.project)

    def publish(
        self,
        files: list[Wheel],
        versions: list[str],
        api: str,
        checked: str,
        validators: dict[str, str],
        *,
        accept_removals: bool = False,
    ) -> bool:
        old = self.load()
        before = {r["filename"]: r for r in old["files"]} if old else {}
        after = {w.filename: w.to_dict() for w in files}
        removed = before.keys() - after.keys()
        # A valid JSON subset is indistinguishable from real deletions. Quarantine
        # large drops instead of interpreting them as authoritative removals.
        if (
            removed
            and (len(removed) >= 20 or len(removed) / len(before) >= 0.1)
            and not accept_removals
        ):
            raise ValueError(
                f"Suspicious removal of {len(removed)}/{len(before)} wheels; review before --accept-removals"
            )
        events = list(old["events"]) if old else []
        for filename in sorted(before.keys() | after.keys()):
            a, b = before.get(filename), after.get(filename)
            if canonical_bytes(a) == canonical_bytes(b):
                continue
            events.append(
                dict(
                    kind="listed"
                    if a is None
                    else "removed"
                    if b is None
                    else "changed",
                    observed_at=checked,
                    before=a,
                    after=b,
                )
            )
        data = dict(
            schema_version=SCHEMA_VERSION,
            policy_version=POLICY_VERSION,
            project=self.project,
            api_version=api,
            versions=versions,
            files=[w.to_dict() for w in files],
            events=events,
        )
        self.validate(data)
        payload = canonical_bytes(data)
        key = digest(payload)
        manifest = self.manifest()
        changed = key != manifest.get("catalog_sha256")
        if changed:
            atomic_write(self.path / "catalogs" / f"{key}.json", payload)
        # One atomic pointer switch commits file facts and their change history.
        manifest.update(
            schema_version=SCHEMA_VERSION,
            policy_version=POLICY_VERSION,
            project=self.project,
            catalog_sha256=key,
            validators=validators,
            last_success=checked,
            last_attempt=checked,
            error=None,
        )
        atomic_write(self.path / "manifest.json", canonical_bytes(manifest))
        return changed

    def status(self, checked: str, error: str | None) -> None:
        manifest = self.manifest()
        manifest.update(
            schema_version=SCHEMA_VERSION,
            project=self.project,
            last_attempt=checked,
            error=error,
        )
        if error is None:
            manifest["last_success"] = checked
        atomic_write(self.path / "manifest.json", canonical_bytes(manifest))
