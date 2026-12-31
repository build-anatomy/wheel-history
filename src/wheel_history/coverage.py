"""Platform coverage, independent of the chart's separate runtime series."""

from __future__ import annotations

import re
from collections import defaultdict
from typing import Any

from packaging.version import Version

from .models import Wheel
from .series import all_series, family_key, runtime_family


def python_tags(wheels: list[Wheel]) -> list[str]:
    """Show threading in the tag column: the wheel's ABI carries the `t` flag."""
    tags = set()
    for wheel in wheels:
        for tag in wheel.tags:
            interpreter, abi, _ = tag.split("-", 2)
            if runtime_family(interpreter, abi) == "CPython (free-threaded)":
                interpreter += "t"
            tags.add(interpreter)

    def order(tag: str) -> tuple:
        match = re.fullmatch(r"(cp|pp|py)(\d)(\d*)(t?)", tag)
        if match:
            # Regular CPython versions first, then free-threaded versions, each
            # ordered numerically (cp39 before cp310). Other runtimes stay visible.
            return (
                {"cp": 0, "pp": 1, "py": 2}[match[1]],
                bool(match[4]),
                int(match[2]),
                int(match[3] or 0),
                tag,
            )
        return 3, False, 0, 0, tag

    return sorted(tags, key=order)


def platform_label(key: tuple[tuple[str, str, str], ...]) -> str:
    groups: dict[tuple[str, str], list[str]] = defaultdict(list)
    names = {"x86_64": "x86-64", "aarch64": "ARM64", "universal2": "universal2"}
    for os, arch, libc in key:
        groups[os, libc].append(names.get(arch, arch))
    return " / ".join(
        f"{os} {', '.join(arches)}" + (f" · {libc}" if libc else "")
        for (os, libc), arches in groups.items()
    )


def platform_coverage(wheels: list[Wheel], latest: str | None) -> dict[str, Any]:
    """Separate latest-release platforms from platforms with only older wheels.

    Coverage merges runtime/threading variants; chart series deliberately do not.
    Count each artifact once even when it advertises several compatibility tags.
    Use stable, non-yanked wheels so prerelease-only and withdrawn artifacts do
    not suggest a platform is supported by the latest stable release.
    """
    result: dict[str, Any] = dict(latest=latest, current=[], historical=[])
    if latest is None:
        return result
    latest_version = Version(latest)
    groups: dict[tuple, dict[Version, list[Wheel]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for wheel in wheels:
        if wheel.version is None or wheel.parse_error or wheel.yanked:
            continue
        version = Version(wheel.version)
        if version.is_prerelease or version.is_devrelease or version > latest_version:
            continue
        key = tuple(sorted({part[:3] for part in family_key(wheel.tags)}))
        groups[key][version].append(wheel)
    for key, releases in groups.items():
        last = max(releases)
        selected = releases[last]
        row = dict(
            platform=platform_label(key),
            interpreters=python_tags(selected),
            version=latest if last == latest_version else str(last),
            count=len(selected),
        )
        result["current" if last == latest_version else "historical"].append(row)
    for section in ("current", "historical"):
        result[section].sort(key=lambda row: row["platform"])
    return result


def platform_choices(wheels: list[Wheel], latest: str | None) -> dict[str, list]:
    """Group plot series by current availability, then OS and CPU family.

    Unlike the coverage table, these choices retain separate runtime series.
    Membership follows the latest stable release, not the chart's time window.
    Keep prerelease-only and yanked-only series selectable in the second list.
    """
    current = {
        family_key(w.tags)
        for w in wheels
        if latest is not None
        and w.version is not None
        and Version(w.version) == Version(latest)
        and not w.yanked
        and not w.parse_error
    }
    groups: dict[str, dict[str, list]] = {
        "current": defaultdict(list),
        "historical": defaultdict(list),
    }
    for series in all_series(wheels):
        section = "current" if series.key in current else "historical"
        os = " / ".join(series.fields["os"])
        groups[section][os].append(series)
    os_order = {"Linux": 0, "macOS": 1, "Windows": 2, "Any OS": 3}
    runtime_order = {"CPython (GIL enabled)": 0, "CPython (free-threaded)": 1}
    return {
        section: [
            dict(
                name=os,
                series=sorted(
                    choices,
                    key=lambda s: (
                        s.fields["arch"],
                        s.fields["libc"],
                        [runtime_order.get(r, 2) for r in s.fields["runtime"]],
                        s.label,
                    ),
                ),
            )
            for os, choices in sorted(
                by_os.items(), key=lambda item: (os_order.get(item[0], 4), item[0])
            )
        ]
        for section, by_os in groups.items()
    }
