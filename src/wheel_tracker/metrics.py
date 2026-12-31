"""Release-level file accounting, separate from a user's selected wheel."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from typing import Any

from packaging.version import Version

from .models import Wheel, canonical_bytes, digest
from .series import delta, family_key


def total(wheels: list[Wheel]) -> int | None:
    return (
        sum(w.size for w in wheels if w.size is not None)
        if all(w.size is not None for w in wheels)
        else None
    )


def release_files(wheels: list[Wheel], version: str) -> list[Wheel]:
    # Unparseable/mismatched filenames have no trustworthy release identity.
    return [
        w
        for w in wheels
        if w.version is not None and Version(w.version) == Version(version)
    ]


def release_summary(wheels: list[Wheel], version: str) -> dict[str, Any]:
    files = release_files(wheels, version)
    dates = [w.uploaded for w in files if w.uploaded]
    return dict(
        version=version,
        count=len(files),
        bytes=total(files),
        first_wheel_upload=min(dates, key=datetime.fromisoformat) if dates else None,
        dated_files=len(dates),
        yanked=sum(w.yanked for w in files),
    )


def file_match_key(wheel: Wheel) -> str:
    """Inventory matching retains Python builds within the broader size series.

    Adding another Python wheel increases release volume even though it doesn't
    add a platform series. Ignore platform-policy versions when matching files,
    but do not attribute an additional Python build to growth of existing files.
    """
    runtimes = sorted({tuple(tag.split("-", 2)[:2]) for tag in wheel.tags})
    return digest(canonical_bytes([family_key(wheel.tags), runtimes]))[:20]


def release_delta(before: list[Wheel], after: list[Wheel]) -> dict[str, Any]:
    groups = []
    for wheels in (before, after):
        side: dict[str, list[Wheel]] = defaultdict(list)
        for wheel in wheels:
            side[file_match_key(wheel)].append(wheel)
        groups.append(side)
    old, new = groups
    contributions: dict[str, list[int | None]] = {
        k: [] for k in ("matched", "added", "removed", "unresolved")
    }
    counts = dict.fromkeys(contributions, 0)
    for key in sorted(old.keys() | new.keys()):
        a, b = old[key], new[key]
        change = delta(total(a), total(b))["bytes"]
        kind = (
            "added"
            if not a
            else "removed"
            if not b
            else "matched"
            if (len(a) == len(b) == 1 and a[0].build == b[0].build and key)
            else "unresolved"
        )
        # Preserve the exact subtotal for ambiguous/build-tag replacement groups
        # without guessing file matches or calling a build replacement a platform.
        contributions[kind].append(change)
        counts[kind] += max(len(a), len(b))
    parts = {
        k: sum(x for x in values if x is not None)
        if all(x is not None for x in values)
        else None
        for k, values in contributions.items()
    }
    exact = delta(total(before), total(after))["bytes"]
    if exact is not None:
        assert all(v is not None for v in parts.values())
        assert sum(v for v in parts.values() if v is not None) == exact
    return dict(change=exact, contributions=parts, groups=counts)
