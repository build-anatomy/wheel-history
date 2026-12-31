"""Platform/runtime families and deterministic representative wheel selection."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, TypedDict

from packaging.version import InvalidVersion, Version

from .models import Wheel, canonical_bytes, digest, load_wheel
from .registry import Project


def platform_family(platform: str) -> tuple[str, str, str]:
    """Discard policy versions, retaining OS, CPU family and Linux libc family.

    Unknown tags stay distinct. A universal2 wheel is one multi-architecture
    artifact, not two files attributed independently to Intel and ARM.
    """
    if platform == "any":
        return "Any OS", "any", ""
    if platform.startswith("win"):
        return (
            "Windows",
            {"win32": "x86", "win_amd64": "x86_64", "win_arm64": "aarch64"}.get(
                platform, platform
            ),
            "",
        )
    match = re.fullmatch(r"macosx_\d+_\d+_(.+)", platform)
    if match:
        # Legacy intel wheels support x86-64 (and i386). Group their history
        # with x86-64, retaining the original compatibility tags on each file.
        arch = {"arm64": "aarch64", "intel": "x86_64"}.get(match[1], match[1])
        return "macOS", arch, ""
    match = re.fullmatch(r"(manylinux|musllinux)_\d+_\d+_(.+)", platform)
    if match:
        return "Linux", match[2], match[1]
    match = re.fullmatch(r"manylinux(?:1|2010|2014)_(.+)", platform)
    if match:
        return "Linux", match[1], "manylinux"
    if platform.startswith("linux_"):
        return "Linux", platform.removeprefix("linux_"), "unspecified libc"
    return "Other", platform, ""


def is_free_threaded(interpreter: str, abi: str) -> bool:
    return bool(
        re.fullmatch(r"cp\d+", interpreter) and re.fullmatch(r"cp\d+t.*|abi3t", abi)
    )


def runtime_family(interpreter: str) -> str:
    if re.fullmatch(r"cp\d+", interpreter):
        return "CPython"
    if re.fullmatch(r"pp\d+", interpreter):
        return "PyPy"
    if re.fullmatch(r"py\d+", interpreter):
        return "Python"
    return interpreter  # Do not guess the meaning of an unknown interpreter tag.


def family_key(tags: tuple[str, ...]) -> tuple[tuple[str, str, str, str], ...]:
    return tuple(
        sorted(
            {
                (*platform_family(platform), runtime_family(interpreter))
                for interpreter, abi, platform in (tag.split("-", 2) for tag in tags)
            }
        )
    )


@dataclass(frozen=True)
class Series:
    # Tags are retained as evidence, but equality and IDs depend only on families.
    # Adding a CPython version or a new manylinux floor cannot change a series ID.
    tags: tuple[str, ...] = field(compare=False)
    key: tuple[tuple[str, str, str, str], ...] = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "key", family_key(self.tags))

    @property
    def id(self) -> str:
        return digest(canonical_bytes(["platform-family-v2", self.key]))[:20]

    @property
    def fields(self) -> dict[str, list[str]]:
        parsed = [tag.split("-", 2) for tag in self.tags]
        fields = {
            name: sorted({row[i] for row in self.key if row[i]})
            for i, name in enumerate(("os", "arch", "libc", "runtime"))
        }
        fields.update(
            {
                name: sorted({row[i] for row in parsed})
                for i, name in enumerate(("interpreter", "abi", "platform"))
            }
        )
        return fields

    @property
    def label(self) -> str:
        cpu_names = {
            "x86_64": "x86-64",
            "aarch64": "ARM64",
            "universal2": "universal2 (x86-64 + ARM64)",
        }
        return " / ".join(
            " · ".join(
                filter(None, (f"{os} {cpu_names.get(arch, arch)}", libc, runtime))
            )
            for os, arch, libc, runtime in self.key
        )

    @property
    def preferred(self) -> bool:
        return self.key == (("Linux", "x86_64", "manylinux", "CPython"),)


def legacy_series_aliases(wheels: list[Wheel]) -> dict[str, str]:
    """Keep saved links working after threading and macOS family merges."""
    aliases = {}
    for wheel in wheels:
        if wheel.parse_error or not wheel.tags:
            continue
        split_threading_key = set()
        merged_threading_key = set()
        for tag in wheel.tags:
            interpreter, abi, platform = tag.split("-", 2)
            family = platform_family(platform)
            # Both earlier series policies treated macOS intel as a distinct CPU.
            if family[0] == "macOS" and platform.endswith("_intel"):
                family = ("macOS", "intel", "")
            runtime = runtime_family(interpreter)
            merged_threading_key.add((*family, runtime))
            if runtime == "CPython":
                runtime = (
                    "CPython (free-threaded)"
                    if is_free_threaded(interpreter, abi)
                    else "CPython (GIL enabled)"
                )
            split_threading_key.add((*family, runtime))
        new_id = Series(wheel.tags).id
        for version, key in ((1, split_threading_key), (2, merged_threading_key)):
            old_id = digest(
                canonical_bytes([f"platform-family-v{version}", sorted(key)])
            )[:20]
            if old_id != new_id:
                aliases[old_id] = new_id
    return aliases


def default_plot_series(current: list[Series], fallback: Series | None) -> list[Series]:
    """Start with one current CPython series on each of the three common OSes."""
    selected = []
    for os, arch in (("Linux", "x86_64"), ("Windows", "x86_64"), ("macOS", "aarch64")):
        candidates = [
            s
            for s in current
            if len(s.key) == 1
            and s.key[0][:2] == (os, arch)
            and s.key[0][3] == "CPython"
        ]
        if candidates:
            selected.append(
                min(
                    candidates,
                    key=lambda s: (
                        {"manylinux": 0, "musllinux": 1}.get(s.key[0][2], 2),
                        s.key,
                    ),
                )
            )
    return selected or ([fallback] if fallback else [])


def representative_rank(wheel: Wheel) -> tuple:
    """Choose by Python version and tags, never by size or upload timestamp.

    Other ABI/platform variants at the same Python version use a stable tag
    ordering. Build replacements are resolved separately by their highest tag.
    The original filename is always available to inspect that choice.
    """
    versions = []
    for tag in wheel.tags:
        interpreter = tag.split("-", 1)[0]
        match = re.fullmatch(r"(?:cp|pp|py)(\d)(\d*)", interpreter)
        if match:
            versions.append((int(match[1]), int(match[2] or 0)))
    # Keep the oldest Python policy; prefer its regular build on a version tie.
    free_threaded = all(is_free_threaded(*tag.split("-", 2)[:2]) for tag in wheel.tags)
    return min(versions, default=(999, 999)), free_threaded, wheel.tags


def build_priority(wheel: Wheel) -> tuple[int, str, str]:
    """Numeric build number, then suffix; an absent build precedes numbered ones."""
    match = re.fullmatch(r"(\d+)(.*)", wheel.build)
    return (
        (int(match[1]), match[2], wheel.filename) if match else (-1, "", wheel.filename)
    )


def selection_order(wheels: list[Wheel]) -> list[Wheel]:
    # Stable sorts put the oldest Python/tag variant first, with its highest
    # build number preferred. This same ordering is exported for the browser.
    return sorted(
        sorted(wheels, key=build_priority, reverse=True), key=representative_rank
    )


def representative_wheel(wheels: list[Wheel]) -> Wheel | None:
    return selection_order(wheels)[0] if wheels else None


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
        and family_key(w.tags) == series.key
        and (yanked or not w.yanked)
        and (build is None or w.build == build)
    ]


def all_series(wheels: list[Wheel]) -> list[Series]:
    groups: dict[tuple, set[str]] = defaultdict(set)
    for wheel in wheels:
        if wheel.tags and not wheel.parse_error:
            groups[family_key(wheel.tags)].update(wheel.tags)
    return [Series(tuple(sorted(tags))) for _, tags in sorted(groups.items())]


def default_series(
    catalog: dict[str, Any], project: Project
) -> tuple[Series | None, str]:
    wheels = files_from(catalog)
    available = all_series(wheels)
    if project.default_tags:
        desired = family_key(project.default_tags)
        selected = next((s for s in available if s.key == desired), None)
        if selected is None:
            raise ValueError(
                f"Configured default_tags family not found for {project.name}"
            )
        return selected, "Project-configured platform family"
    releases = release_versions(catalog)
    if not available or not releases:
        return None, "No parsed stable wheel series available"
    groups: dict[tuple, list[Wheel]] = defaultdict(list)
    for wheel in wheels:
        if wheel.version is not None and not wheel.yanked:
            groups[Version(wheel.version), family_key(wheel.tags)].append(wheel)
    latest = [s for s in available if groups[Version(releases[-1]), s.key]]
    candidates = [s for s in latest if s.preferred] or latest or available

    def rank(series: Series) -> tuple:
        counts = [int(bool(groups[Version(v), series.key])) for v in releases]
        tail = 0
        for count in reversed(counts):
            if count != 1:
                break
            tail += 1
        return -tail, -sum(n == 1 for n in counts), series.key

    choice = min(candidates, key=rank)
    reason = "Linux x86-64 manylinux, CPython; oldest available CPython per release"
    if not choice.preferred or not latest:
        reason = (
            "Available platform-family fallback; oldest available Python per release"
        )
    return choice, reason


class Change(TypedDict):
    bytes: int | None
    percent: float | None


def delta(old: int | None, new: int | None) -> Change:
    change = new - old if old is not None and new is not None else None
    percent = 100 * change / old if change is not None and old else None
    return {"bytes": change, "percent": percent}


# Compare integer byte counts before rounding for display. Exactly 5% does not
# qualify; every eligible file participates, including replacement builds.
SPREAD_THRESHOLD_PERCENT = 5


def size_spread(wheels: list[Wheel]) -> dict[str, Any]:
    known = [w.size for w in wheels if w.size is not None]
    low, high = min(known, default=None), max(known, default=None)
    return dict(
        minimum=low,
        maximum=high,
        known=len(known),
        count=len(wheels),
        flagged=(
            len(known) > 1
            and low is not None
            and high is not None
            and high * 100 > low * (100 + SPREAD_THRESHOLD_PERCENT)
        ),
        percent=100 * (high - low) / low if low and high is not None else None,
    )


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
            and family_key(wheel.tags) == series.key
            and (yanked or not wheel.yanked)
            and (build is None or wheel.build == build)
        ):
            by_version[Version(wheel.version)].append(wheel)
    rows = []
    for version in release_versions(catalog, prereleases=prereleases, yanked=yanked):
        available = by_version[Version(version)]
        wheel = representative_wheel(available)
        previous = rows[-1] if rows else None
        comparable = bool(wheel and previous and previous["wheel"])
        rows.append(
            dict(
                version=version,
                state="present" if wheel else "missing",
                wheel=wheel.to_dict() if wheel else None,
                equivalent_files=len(available),
                spread=size_spread(available),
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
        raise ValueError("Choose two ordered, available wheels")
    return dict(
        before=before,
        after=after,
        change=delta(rows[a]["wheel"]["size"], rows[b]["wheel"]["size"]),
        warning="Comparison crosses missing or intervening releases"
        if b != a + 1
        else None,
    )
