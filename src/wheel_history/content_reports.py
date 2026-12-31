"""Offline comparison reports from cached Build Anatomy observations."""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path
from typing import Any

from .contents import PRODUCER, Contents, content_key, plan_project, run_analyzer
from .models import canonical_bytes, digest
from .registry import Project
from .storage import Store, read_json

# Presentation labels only; classification and all accounting come from the
# released analyzer. Unknown future categories retain their supplied name.
LABELS = {
    "metadata": "Distribution metadata",
    "tests": "Tests",
    "bundled-libraries": "Bundled native libraries",
    "extensions": "Python extensions",
    "native": "Other native files",
    "python": "Python code",
    "stubs": "Type stubs",
    "development": "Headers and development sources",
    "data": "Data files",
    "other": "Other files",
}


def reports(project: Project, store: Store, output: Path) -> list[dict[str, Any]]:
    # This directory contains only derived comparison reports. Rebuilding in
    # place should not leave unlisted reports for obsolete selections behind.
    if (output / "contents").exists():
        shutil.rmtree(output / "contents")
    result = []
    cache = Contents(store)
    for pair in plan_project(project, store)["pairs"]:
        row = dict(pair)
        result.append(row)
        wheels = pair.get("wheels", [])
        if len(wheels) != 2 or pair["state"] == "unavailable":
            continue
        snapshots = [cache.load(w) for w in wheels]
        if not all(snapshots):
            entries = cache.index()["entries"]
            failed = any(
                entries.get(content_key(w), {}).get("state") == "failed" for w in wheels
            )
            row.update(
                state="failed" if failed else "unselected",
                reason="Wheel inspection failed; metadata is still available"
                if failed
                else "Wheel contents have not been collected for this pair",
            )
            continue
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for name, data in zip(("baseline", "candidate"), snapshots, strict=True):
                (root / f"{name}.json").write_bytes(canonical_bytes(data))
            run_analyzer(
                "compare",
                str(root / "baseline.json"),
                str(root / "candidate.json"),
                "--json",
                str(root / "comparison.json"),
                "--html",
                str(root / "comparison.html"),
            )
            document = read_json(root / "comparison.json")
            if (
                document.get("kind") != "build-anatomy.wheel-comparison"
                or document.get("schema_version") != 1
                or document.get("classification_version") != 1
                or document.get("producer_version") != PRODUCER
                or document["baseline"] != snapshots[0]
                or document["candidate"] != snapshots[1]
            ):
                raise ValueError("Unsupported or mismatched Build Anatomy comparison")
            analysis = document["analysis"]
            categories = [*analysis["categories"], analysis["overhead"]]
            for metric, total in (
                ("compressed_bytes", "archive_bytes"),
                ("uncompressed_bytes", "uncompressed_bytes"),
            ):
                for side in ("baseline", "candidate", "delta"):
                    if (
                        sum(r[side][metric] for r in categories)
                        != analysis["summary"][total][side]
                    ):
                        raise ValueError("Comparison categories do not reconcile")
            if (
                analysis["summary"]["archive_bytes"]["delta"]
                != wheels[1]["size"] - wheels[0]["size"]
            ):
                raise ValueError("Comparison does not match the PyPI size change")
            categories.sort(
                key=lambda r: (-abs(r["delta"]["compressed_bytes"]), r["name"])
            )
            for category in categories:
                category["label"] = LABELS.get(category["name"], category["name"])
            key = digest(canonical_bytes([content_key(w) for w in wheels]))[:24]
            relative = f"contents/{key}.html"
            destination = output / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(root / "comparison.html", destination)
            row.update(
                state="complete",
                href=relative,
                summary=analysis["summary"],
                categories=categories,
                warnings=analysis["warnings"],
                filenames=[w["filename"] for w in wheels],
                hashes=[w["sha256"] for w in wheels],
            )
    return result
