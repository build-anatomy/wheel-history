"""Small project registry, independent of collection and rendering."""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

from packaging.utils import canonicalize_name


@dataclass(frozen=True)
class Project:
    name: str
    display_name: str
    slug: str
    default_tags: tuple[str, ...] = ()


def load_registry(path: Path) -> list[Project]:
    data = tomllib.loads(path.read_text())
    result = []
    for row in data["projects"]:
        name = canonicalize_name(row["name"], validate=True)
        slug = row["slug"]
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug):
            raise ValueError(f"Invalid project slug: {slug!r}")
        if not isinstance(row["display_name"], str) or not row["display_name"].strip():
            raise ValueError("Project display name must be nonempty")
        tags = row.get("default_tags", [])
        if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
            raise ValueError("default_tags must be a list of expanded tag strings")
        result.append(
            Project(name, row["display_name"], slug, tuple(sorted(set(tags))))
        )
    if len({p.name for p in result}) != len(result) or len(
        {p.slug for p in result}
    ) != len(result):
        raise ValueError("Project names and slugs must be unique")
    return result
