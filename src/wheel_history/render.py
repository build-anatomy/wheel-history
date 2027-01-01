"""Relocatable static pages; rendering has no network or analyzer calls."""

from __future__ import annotations

import csv
import io
import json
import math
import posixpath
import shutil
from collections import defaultdict
from datetime import datetime
from importlib.resources import files as resources
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from jinja2 import Environment, FileSystemLoader, select_autoescape
from packaging.version import Version

from .coverage import platform_choices, platform_coverage
from .metrics import file_match_key, release_delta, release_summary
from .models import canonical_bytes
from .registry import Project
from .series import (
    SPREAD_THRESHOLD_PERCENT,
    default_plot_series,
    default_series,
    family_key,
    files_from,
    legacy_series_aliases,
    release_versions,
    selection_order,
    timeline,
)
from .storage import Store


def mb(value: int | None, signed: bool = False) -> str:
    if value is None:
        return "Unavailable"
    return f"{value / 1_000_000:+.1f} MB" if signed else f"{value / 1_000_000:.1f} MB"


def content_mb(value: int) -> str:
    return f"{value / 1e6:+.3f} MB"


def content_scales(comparisons: list[dict[str, Any]]) -> dict[str, int]:
    """Share each metric's scale across platforms, including the total rows."""
    complete = [row for row in comparisons if row["state"] == "complete"]
    return {
        metric: max(
            [abs(row["summary"][total]["delta"]) for row in complete]
            + [
                abs(category["delta"][metric])
                for row in complete
                for category in row["categories"]
            ],
            default=0,
        )
        for metric, total in (
            ("compressed_bytes", "archive_bytes"),
            ("uncompressed_bytes", "uncompressed_bytes"),
        )
    }


def size_range(spread: dict[str, Any]) -> str:
    if spread["minimum"] is None:
        return "Unknown"
    return f"{spread['minimum'] / 1e6:.1f}–{spread['maximum'] / 1e6:.1f} MB"


def variant_rows(
    files: list[dict[str, Any]], representative: str
) -> list[dict[str, Any]]:
    return [
        dict(
            w,
            python_abi=sorted({"-".join(t.split("-", 2)[:2]) for t in w["tags"]}),
            platforms=sorted({t.split("-", 2)[2] for t in w["tags"]}),
            representative=w["filename"] == representative,
        )
        for w in sorted(
            files, key=lambda w: (w["size"] is None, w["size"] or 0, w["filename"])
        )
    ]


def checked_date(value: str | None) -> str:
    return (
        datetime.fromisoformat(value).strftime("%d %b %Y, %H:%M UTC")
        if value
        else "unknown"
    )


def change_label(value: dict[str, Any]) -> str:
    if value["bytes"] is None:
        return "No adjacent comparable wheel"
    percent = "" if value["percent"] is None else f" ({value['percent']:+.1f}%)"
    return mb(value["bytes"], True) + percent


def axis_bounds(values: list[int | None]) -> tuple[float, float, float]:
    """Round outward to readable ticks, without forcing a zero baseline."""
    known = [v for v in values if v is not None]
    if not known:
        return 0, 1_000_000, 250_000
    low, high = min(known), max(known)
    span = high - low or max(high * 0.1, 1)
    rough = span / 4
    power = 10 ** math.floor(math.log10(rough))
    step = next(n for n in (1, 2, 2.5, 5, 10) if n >= rough / power) * power
    lower, upper = math.floor(low / step) * step, math.ceil(high / step) * step
    if lower == upper:
        lower, upper = max(0, lower - step), upper + step
    return lower, upper, step


def chart(
    rows: list[dict[str, Any]],
    *,
    metric: str = "size",
    label: str = "Wheel download size",
    scale_values: list[int | None] | None = None,
) -> str:
    # SVG is paired with an HTML table. Focusable points expose exact values;
    # no SVG links are needed, avoiding SVG/HTML navigation interoperability bugs.
    from html import escape

    width, height, left, bottom = 960, 220, 65, 185
    values = [r.get(metric) for r in rows]
    values += [
        r["spread"][bound]
        for r in rows
        if r.get("spread", {}).get("flagged")
        for bound in ("minimum", "maximum")
    ]
    lower, upper, step = axis_bounds(values if scale_values is None else scale_values)
    decimals = max(1, -math.floor(math.log10(step / 1_000_000)))
    svg = [
        f'<svg viewBox="0 0 {width} {height}" role="group" aria-label="{escape(label)}. Exact values are in the table below.">'
    ]
    for i in range(round((upper - lower) / step) + 1):
        value = lower + i * step
        y = bottom - (value - lower) / (upper - lower) * 152
        svg.append(
            f'<path d="M{left} {y}H940" class="gridline"/><text x="55" y="{y + 4}" text-anchor="end">{value / 1_000_000:.{decimals}f}</text>'
        )
    svg.append('<text x="8" y="18">MB</text>')
    previous = None
    for i, row in enumerate(rows):
        x = left + i * 875 / max(1, len(rows) - 1)
        size = row.get(metric)
        spread = row.get("spread", {})
        if spread.get("flagged"):
            y_low = bottom - (spread["minimum"] - lower) / (upper - lower) * 152
            y_high = bottom - (spread["maximum"] - lower) / (upper - lower) * 152
            text = f"{row['version']}: wheel sizes {size_range(spread)}; {spread['known']} of {spread['count']} sizes known"
            svg.append(
                f'<path class="wheel-range" d="M{x} {y_low}V{y_high}M{x - 5} {y_low}H{x + 5}M{x - 5} {y_high}H{x + 5}" role="img" aria-label="{escape(text)}"><title>{escape(text)}</title></path>'
            )
        if size is None:
            previous = None
            continue
        y = bottom - (size - lower) / (upper - lower) * 152
        if previous is not None and row.get("connect", True):
            svg.append(
                f'<path d="M{previous[0]:.2f} {previous[1]:.2f}L{x:.2f} {y:.2f}" class="series-line"/>'
            )
        title = f"{row['version']}: {size:,} bytes" + (
            f" · {row['filename']}" if row.get("filename") else ""
        )
        if spread.get("flagged"):
            title += f" · wheel sizes vary: {size_range(spread)}"
        if spread and spread["known"] < spread["count"]:
            title += f" · sizes known for {spread['known']} of {spread['count']} wheels"
        if row.get("uploaded"):
            title += f" · uploaded {row['uploaded'][:10]}"
        svg.append(
            f'<circle cx="{x:.2f}" cy="{y:.2f}" r="5" tabindex="0" role="button" aria-label="{escape(title)}" data-version="{escape(row["version"])}"><title>{escape(title)}</title></circle>'
        )
        if i % max(1, (len(rows) + 7) // 8) == 0 or i == len(rows) - 1:
            svg.append(
                f'<text x="{x:.2f}" y="211" text-anchor="middle">{escape(row["version"])}</text>'
            )
        previous = (x, y)
    return "".join(svg) + "</svg>"


def project_model(project: Project, store: Store) -> dict[str, Any]:
    catalog = store.load()
    if catalog is None:
        return dict(project=project, unavailable=True, status=store.manifest())
    wheels = files_from(catalog)
    stable_versions = release_versions(catalog)
    choices = platform_choices(wheels, stable_versions[-1] if stable_versions else None)
    series = [
        s for groups in choices.values() for group in groups for s in group["series"]
    ]
    selected, reason = default_series(catalog, project)
    current = [s for group in choices["current"] for s in group["series"]]
    plotted_defaults = default_plot_series(current, selected)
    if project.default_tags and selected:
        plotted_defaults = [selected] + [
            s for s in plotted_defaults if s.fields["os"] != selected.fields["os"]
        ]
    if selected not in plotted_defaults:
        selected = next(iter(plotted_defaults), None)
    default_ids = [s.id for s in plotted_defaults]
    versions = release_versions(catalog, prereleases=True, yanked=True)
    canonical_versions = {Version(v): v for v in versions}
    by_version: dict[str, list] = defaultdict(list)
    for wheel in wheels:
        if wheel.version is not None:
            by_version[canonical_versions[Version(wheel.version)]].append(wheel)
    releases = []
    previous = []
    for v in versions:
        group = by_version[v]
        row = release_summary(group, v)
        row.update(
            prerelease=Version(v).is_prerelease or Version(v).is_devrelease,
            all_yanked=bool(group) and all(w.yanked for w in group),
            accounting=release_delta(previous, group) if releases else None,
        )
        releases.append(row)
        previous = group
    rows = timeline(catalog, selected) if selected else []
    recent = rows[-12:]
    latest = next((r for r in reversed(rows) if r["wheel"]), None)
    ranked = [r for r in rows if r["change"]["bytes"] is not None]
    growth = sorted(
        (r for r in ranked if r["change"]["bytes"] > 0),
        key=lambda r: -r["change"]["bytes"],
    )[:5]
    shrinkage = sorted(
        (r for r in ranked if r["change"]["bytes"] < 0),
        key=lambda r: r["change"]["bytes"],
    )[:5]
    # The browser receives a compact projection, not the event journal or snapshots.
    identities = {s.key: s.id for s in series}
    # Export an ordinal computed by the same policy as the HTML view. The
    # browser can select representatives without reimplementing tag ordering.
    selection_ranks = {
        wheel.filename: i for i, wheel in enumerate(selection_order(wheels))
    }
    projected = []
    for wheel in wheels:
        row = wheel.to_dict()
        row["series"] = identities.get(family_key(wheel.tags))
        row["match_key"] = file_match_key(wheel)
        row["selection_rank"] = selection_ranks[wheel.filename]
        row["version"] = (
            canonical_versions.get(Version(wheel.version)) if wheel.version else None
        )
        projected.append(row)
    payload = dict(
        name=project.name,
        default=selected.id if selected else None,
        default_platforms=default_ids,
        series_aliases=legacy_series_aliases(wheels),
        releases=releases,
        spread_threshold_percent=SPREAD_THRESHOLD_PERCENT,
        files=projected,
        series=[dict(id=s.id, label=s.label, fields=s.fields) for s in series],
    )
    plotted = [
        dict(
            version=r["version"],
            size=r["wheel"]["size"] if r["wheel"] else None,
            filename=r["wheel"]["filename"] if r["wheel"] else "",
            uploaded=r["wheel"]["uploaded"] if r["wheel"] else None,
            connect=r["previous_version"] is not None,
            spread=r["spread"],
        )
        for r in recent
    ]
    stable = [dict(r) for r in releases if not r["prerelease"] and not r["all_yanked"]]
    # The no-JavaScript totals use the same visible predecessor as the browser.
    # A hidden release candidate must not become the denominator for a stable row.
    for i, row in enumerate(stable):
        row["accounting"] = (
            release_delta(
                by_version[stable[i - 1]["version"]], by_version[row["version"]]
            )
            if i
            else None
        )
    active_release = next(
        (r for r in releases if latest and r["version"] == latest["version"]), None
    )
    coverage = platform_coverage(wheels, stable[-1]["version"] if stable else None)
    file_rows = sorted(
        projected,
        key=lambda w: (
            Version(w["version"]) if w["version"] else Version("0"),
            w["filename"],
        ),
        reverse=True,
    )
    return dict(
        project=project,
        unavailable=False,
        status=store.manifest(),
        default=selected,
        reason=reason,
        rows=recent,
        latest=latest,
        variants=variant_rows(
            [
                w
                for w in projected
                if latest
                and selected
                and w["series"] == selected.id
                and w["version"] == latest["version"]
                and not w["yanked"]
            ],
            latest["wheel"]["filename"] if latest else "",
        ),
        has_spread=any(r["spread"]["flagged"] for r in recent),
        latest_project=stable[-1]["version"] if stable else None,
        active_release=active_release,
        series=series,
        platform_choices=choices,
        default_platforms=default_ids,
        recent_growth=sorted(
            (
                r
                for r in recent
                if r["change"]["bytes"] is not None and r["change"]["bytes"] > 0
            ),
            key=lambda r: -r["change"]["bytes"],
        )[:1],
        recent_shrinkage=sorted(
            (
                r
                for r in recent
                if r["change"]["bytes"] is not None and r["change"]["bytes"] < 0
            ),
            key=lambda r: r["change"]["bytes"],
        )[:1],
        growth=growth,
        shrinkage=shrinkage,
        releases=stable,
        coverage=coverage,
        files=file_rows[:100],
        file_count=len(file_rows),
        unparsed=sum(w.parse_error is not None for w in wheels),
        main_chart=chart(
            plotted,
            scale_values=[
                w.size
                for w in wheels
                if not w.yanked
                and w.version
                and canonical_versions[Version(w.version)]
                in {r["version"] for r in recent}
            ],
        ),
        volume_chart=chart(
            [dict(version=r["version"], size=r["bytes"]) for r in stable[-12:]],
            label="All listed wheels, summed release bytes",
        ),
        payload=json.dumps(payload, ensure_ascii=True, separators=(",", ":"))
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026"),
        projected=projected,
    )


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    out = io.StringIO(newline="")
    columns = [
        "filename",
        "version",
        "build",
        "size",
        "uploaded",
        "yanked",
        "yank_reason",
        "series",
        "sha256",
        "requires_python",
        "url",
        "parse_error",
    ]
    writer = csv.DictWriter(out, fieldnames=columns, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        # Spreadsheet formula injection is not needed to preserve metadata.
        writer.writerow(
            {
                k: "'" + v
                if isinstance(v, str) and v.startswith(("=", "+", "-", "@", "\t", "\r"))
                else v
                for k, v in row.items()
                if k in columns
            }
        )
    path.write_text(out.getvalue())


def render(
    projects: list[Project], state: Path, output: Path, *, site_prefix: str = "/"
) -> dict[str, Any]:
    parsed = urlsplit(site_prefix)
    if (
        parsed.scheme
        or parsed.netloc
        or parsed.query
        or parsed.fragment
        or not site_prefix.startswith("/")
        or ".." in site_prefix.split("/")
    ):
        raise ValueError(
            "site-prefix must be an absolute URL path without parent traversal"
        )
    prefix = "/" + site_prefix.strip("/") + "/" if site_prefix.strip("/") else "/"
    if output.resolve() == state.resolve() or state.resolve().is_relative_to(
        output.resolve()
    ):
        raise ValueError("Output must not contain the state directory")
    assets = Path(str(resources("wheel_history").joinpath("assets")))
    env = Environment(
        loader=FileSystemLoader(assets), autoescape=select_autoescape(["html"])
    )
    env.filters["checked_date"] = checked_date
    env.filters["size_range"] = size_range
    env.filters["mb"] = mb
    env.filters["content_mb"] = content_mb
    env.filters["change"] = change_label
    models = [project_model(p, Store(state, p.name)) for p in projects]
    output.mkdir(parents=True, exist_ok=True)
    for name in ("history.css", "history.js", "logo.svg"):
        destination = output / "assets" / name
        destination.parent.mkdir(exist_ok=True)
        shutil.copyfile(assets / name, destination)
    routes = ["pypi-wheels/index.html", "index.html"]

    def page(route: str, template: str, **context: Any) -> None:
        parent = posixpath.dirname(route)
        destination = output / route
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(
            env.get_template(template).render(
                asset=posixpath.relpath("assets", parent),
                home=posixpath.relpath("pypi-wheels/index.html", parent),
                **context,
            )
        )

    for route in routes:
        page(
            route,
            "landing.html",
            models=models,
            project_root=posixpath.relpath("project", posixpath.dirname(route) or "."),
        )
    for model in models:
        project = model["project"]
        route = f"project/{project.slug}/pypi-wheels/index.html"
        routes.append(route)
        if not model["unavailable"]:
            from .content_reports import reports

            model["contents"] = reports(
                project, Store(state, project.name), output / posixpath.dirname(route)
            )
            model["content_scales"] = content_scales(model["contents"])
            completed = [r for r in model["contents"] if r["state"] == "complete"]
            for row in model["growth"] + model["shrinkage"]:
                match = next(
                    (
                        r
                        for r in completed
                        if model["default"]
                        and r["series"] == model["default"].id
                        and r["candidate"] == row["version"]
                        and r["baseline"] == row["previous_version"]
                    ),
                    None,
                )
                row["content_href"] = match["href"] if match else None
            payload = json.loads(model["payload"])
            payload["contents"] = [
                {
                    key: row[key]
                    for key in (
                        "series",
                        "baseline",
                        "candidate",
                        "href",
                        "filenames",
                        "hashes",
                    )
                }
                for row in model["contents"]
                if row["state"] == "complete"
            ]
            model["payload"] = canonical_bytes(payload).decode().replace("<", "\\u003c")
            routes.extend(
                posixpath.join(posixpath.dirname(route), r["href"])
                for r in model["contents"]
                if r["state"] == "complete"
            )
        page(route, "project.html", **model)
        if not model["unavailable"]:
            write_csv(
                output / posixpath.dirname(route) / "files.csv", model["projected"]
            )
    summary = dict(
        schema_version=1,
        site_prefix=prefix,
        routes=[prefix + r for r in routes],
        projects=[
            dict(
                name=m["project"].name,
                files=m.get("file_count", 0),
                unparsed=m.get("unparsed", 0),
                default_series=m["default"].label if m.get("default") else None,
                latest_release=m.get("latest_project"),
            )
            for m in models
        ],
    )
    (output / "routes.json").write_bytes(canonical_bytes(summary))
    summary["site_bytes"] = sum(
        p.stat().st_size for p in output.rglob("*") if p.is_file()
    )
    summary["site_files"] = sum(1 for p in output.rglob("*") if p.is_file())
    return summary
