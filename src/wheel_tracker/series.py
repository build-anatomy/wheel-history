"""Pure selection policy: a series is an exact expanded compatibility-tag set."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from typing import Any, TypedDict

from packaging.version import InvalidVersion, Version

from .models import Wheel, canonical_bytes, digest, load_wheel
from .registry import Project


@dataclass(frozen=True)
class Series:
    tags: tuple[str, ...]

    @property
    def id(self) -> str:
        return digest(canonical_bytes(self.tags))[:20]

    @property
    def fields(self) -> dict[str, list[str]]:
        interpreters, abis, platforms = (set() for _ in range(3))
        for tag in self.tags:
            interpreter, abi, platform = tag.split("-", 2)
            interpreters.add(interpreter)
            abis.add(abi)
            platforms.add(platform)
        oses, arches, libc, floors = (set() for _ in range(4))
        for platform in platforms:
            if platform == "any":
                oses.add("Any OS")
                arches.add("any")
            elif platform.startswith("win"):
                oses.add("Windows")
                arches.add(
                    {"win32": "x86", "win_amd64": "x86_64", "win_arm64": "aarch64"}.get(
                        platform, platform
                    )
                )
            elif platform.startswith("macosx_"):
                oses.add("macOS")
                match = re.fullmatch(r"macosx_(\d+)_(\d+)_(.+)", platform)
                if match:
                    floors.add(f"macOS {match[1]}.{match[2]}")
                    arches.add(match[3])
                else:
                    arches.add(platform)
            elif platform.startswith(("manylinux", "musllinux", "linux_")):
                oses.add("Linux")
                match = re.fullmatch(
                    r"(manylinux|musllinux)_(\d+)_(\d+)_(.+)", platform
                )
                legacy = re.fullmatch(r"manylinux(1|2010|2014)_(.+)", platform)
                if match:
                    family = "glibc" if match[1] == "manylinux" else "musl"
                    libc.add(family)
                    floors.add(f"{family} {match[2]}.{match[3]}")
                    arches.add(match[4])
                elif legacy:
                    libc.add("glibc")
                    floors.add(
                        "glibc "
                        + {"1": "2.5", "2010": "2.12", "2014": "2.17"}[legacy[1]]
                    )
                    arches.add(legacy[2])
                else:
                    arches.add(platform.removeprefix("linux_"))
                    libc.add("unspecified")
            else:
                oses.add("Other")
                arches.add(platform)
        return {
            key: sorted(value)
            for key, value in dict(
                interpreter=interpreters,
                abi=abis,
                platform=platforms,
                os=oses,
                arch=arches,
                libc=libc,
                floor=floors,
            ).items()
        }

    @property
    def label(self) -> str:
        f = self.fields
        return " · ".join(
            ", ".join(f[k])
            for k in ("interpreter", "abi", "os", "arch", "floor")
            if f[k]
        )

    @property
    def preferred(self) -> bool:
        return all(
            re.fullmatch(r"cp3\d+-cp3\d+-manylinux[^-]*_x86_64", t) for t in self.tags
        )


def files_from(catalog: dict[str, Any]) -> list[Wheel]:
    return [load_wheel(r, catalog["project"]) for r in catalog["files"]]


def release_versions(
    catalog: dict[str, Any], *, prereleases: bool = False, yanked: bool = False
) -> list[str]:
    wheels = files_from(catalog)
    values: dict[Version, str] = {}
    # Equal PEP 440 versions may have different spellings. Choose one stable
    # display spelling while matching files by Version equality, never strings.
    for raw in sorted(catalog["versions"], key=lambda s: (len(s), s)):
        try:
            version = Version(raw)
        except InvalidVersion:
            continue
        if (version.is_prerelease or version.is_devrelease) and not prereleases:
            continue
        values.setdefault(version, str(version))
    by_version: dict[Version, list[Wheel]] = defaultdict(list)
    for w in wheels:
        if w.version is not None:
            by_version[Version(w.version)].append(w)
    return [
        values[v]
        for v in sorted(values)
        if yanked or not by_version[v] or any(not w.yanked for w in by_version[v])
    ]


def members(
    wheels: list[Wheel],
    version: str,
    series: Series,
    *,
    yanked: bool = False,
    build: str | None = None,
) -> list[Wheel]:
    return [
        w
        for w in wheels
        if w.version is not None
        and Version(w.version) == Version(version)
        and w.tags == series.tags
        and (yanked or not w.yanked)
        and (build is None or w.build == build)
    ]


def all_series(wheels: list[Wheel]) -> list[Series]:
    return [
        Series(tags)
        for tags in sorted({w.tags for w in wheels if w.tags and not w.parse_error})
    ]


def default_series(
    catalog: dict[str, Any], project: Project
) -> tuple[Series | None, str]:
    wheels = files_from(catalog)
    available = all_series(wheels)
    if project.default_tags:
        selected = next((s for s in available if s.tags == project.default_tags), None)
        if selected is None:
            raise ValueError(f"Configured default_tags not found for {project.name}")
        return selected, "Project-configured exact series"
    releases = release_versions(catalog)
    if not available or not releases:
        return None, "No parsed stable wheel series available"
    counts_by_key: dict[tuple[Version, tuple[str, ...]], int] = defaultdict(int)
    for wheel in wheels:
        if wheel.version is not None and not wheel.yanked:
            counts_by_key[Version(wheel.version), wheel.tags] += 1
    latest = [s for s in available if counts_by_key[Version(releases[-1]), s.tags]]
    candidates = [s for s in latest if s.preferred] or latest or available

    def rank(series: Series) -> tuple:
        counts = [counts_by_key[Version(v), series.tags] for v in releases]
        tail = 0
        for count in reversed(counts):
            if count != 1:
                break
            tail += 1
        return -tail, -sum(n == 1 for n in counts), series.tags

    choice = min(candidates, key=rank)
    reason = "Longest recent continuous regular CPython manylinux x86_64 series"
    if not choice.preferred or not latest:
        reason = (
            "Available-series fallback; preferred latest-release series unavailable"
        )
    return choice, reason


class Change(TypedDict):
    bytes: int | None
    percent: float | None


def delta(old: int | None, new: int | None) -> Change:
    change = new - old if old is not None and new is not None else None
    percent = 100 * change / old if change is not None and old else None
    return {"bytes": change, "percent": percent}


def timeline(
    catalog: dict[str, Any],
    series: Series,
    *,
    prereleases: bool = False,
    yanked: bool = False,
    build: str | None = None,
) -> list[dict[str, Any]]:
    wheels = files_from(catalog)
    by_version: dict[Version, list[Wheel]] = defaultdict(list)
    for wheel in wheels:
        if (
            wheel.version is not None
            and wheel.tags == series.tags
            and (yanked or not wheel.yanked)
            and (build is None or wheel.build == build)
        ):
            by_version[Version(wheel.version)].append(wheel)
    rows = []
    for version in release_versions(catalog, prereleases=prereleases, yanked=yanked):
        selected = by_version[Version(version)]
        wheel = selected[0] if len(selected) == 1 else None
        previous = rows[-1] if rows else None
        comparable = bool(
            wheel
            and previous
            and previous["wheel"]
            and wheel.build == previous["wheel"]["build"]
        )
        rows.append(
            dict(
                version=version,
                state="present" if wheel else "ambiguous" if selected else "missing",
                wheel=wheel.to_dict() if wheel else None,
                choices=[w.to_dict() for w in selected],
                previous_version=previous["version"]
                if comparable and previous
                else None,
                change=delta(previous["wheel"]["size"], wheel.size)
                if comparable and previous and wheel
                else delta(None, None),
            )
        )
    return rows


def compare_points(
    rows: list[dict[str, Any]], before: str, after: str
) -> dict[str, Any]:
    """Explicit across-gap comparisons remain possible, with visible qualification."""
    indices = {r["version"]: i for i, r in enumerate(rows)}
    a, b = indices[before], indices[after]
    if a >= b or not rows[a]["wheel"] or not rows[b]["wheel"]:
        raise ValueError("Choose two ordered, unambiguous wheels")
    if rows[a]["wheel"]["build"] != rows[b]["wheel"]["build"]:
        raise ValueError("Build tags differ; select a common build tag")
    return dict(
        before=before,
        after=after,
        change=delta(rows[a]["wheel"]["size"], rows[b]["wheel"]["size"]),
        warning="Comparison crosses missing or intervening releases"
        if b != a + 1
        else None,
    )
