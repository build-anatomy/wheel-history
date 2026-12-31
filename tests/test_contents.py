"""Selection, bounded transfers, durable replay and the released CLI boundary."""

import hashlib
import io
import json
import os
import zipfile
from copy import deepcopy

import httpx
import pytest
from click.testing import CliRunner

from tools.pages import snapshot
from wheel_history.cli import main
from wheel_history.contents import (
    Contents,
    collect_project,
    download,
    plan_project,
    validate_snapshot,
)
from wheel_history.models import parse_index
from wheel_history.registry import Project
from wheel_history.render import render
from wheel_history.storage import Store

from .fixtures import file, index

PROJECT = Project("demo", "Demo", "demo")
PLATFORMS = ("manylinux_2_17_x86_64", "win_amd64", "macosx_11_0_arm64")


def catalog(tmp_path, rows):
    versions = sorted({r["filename"].split("-")[1] for r in rows})
    wheels, versions, api = parse_index(index(rows, versions), "demo")
    store = Store(tmp_path / "state", "demo")
    store.publish(wheels, versions, api, "2026-12-31T12:00:00Z", {})
    return store


def facts(wheel):
    # Small schema-compatible observation for storage tests. Real analyzer tests
    # below construct actual ZIPs and validate through the installed release.
    return dict(
        kind="build-anatomy.wheel-snapshot",
        schema_version=1,
        classification_version=1,
        producer_version="0.3.0",
        filename=wheel["filename"],
        sha256=wheel["sha256"],
        identity=dict(
            distribution="demo",
            version=wheel["version"],
            build_tag=wheel["build"],
            tags=list(wheel["tags"]),
        ),
        latest_member_date=None,
        totals=dict(
            archive_bytes=wheel["size"],
            compressed_bytes=10,
            uncompressed_bytes=20,
            overhead_bytes=wheel["size"] - 10,
            file_count=1,
        ),
        members=[
            dict(path="demo/__init__.py", compressed_bytes=10, uncompressed_bytes=20)
        ],
    )


def test_plan_uses_six_representatives_and_complete_pairs(tmp_path):
    rows = [
        file(v, f"cp{py}-cp{py}-{platform}")
        for v in ("1.0", "1.1", "1.2rc1")
        for py in (311, 312, 313)
        for platform in PLATFORMS
    ]
    rows += [file("1.1", "cp310-cp310-win_amd64", yanked=True)]
    store = catalog(tmp_path, rows)
    plan = plan_project(PROJECT, store)
    assert len(plan["files"]) == 6
    assert plan["download_bytes"] == 600
    assert all("cp311" in r["wheel"]["filename"] for r in plan["files"])
    assert {(p["baseline"], p["candidate"]) for p in plan["pairs"]} == {("1.0", "1.1")}
    limited = plan_project(PROJECT, store, max_files=3, max_bytes=300)
    assert len(limited["files"]) == 2  # Do not spend the remaining slot on half a pair.
    assert [p["state"] for p in limited["pairs"]] == ["ready", "budget", "budget"]
    cache = Contents(store)
    for r in limited["files"]:
        cache.record(r["wheel"], facts(r["wheel"]))
    warm = plan_project(PROJECT, store, max_files=2, max_bytes=200)
    assert len(warm["files"]) == 4
    assert sum(r["cached"] for r in warm["files"]) == 2
    assert warm["download_bytes"] == 200


def test_missing_endpoint_does_not_substitute_older_release(tmp_path):
    store = catalog(
        tmp_path,
        [
            file("1.0", "cp311-cp311-win_amd64"),
            file("1.1"),
            file("1.2"),
            file("1.2", "cp311-cp311-win_amd64"),
        ],
    )
    plan = plan_project(PROJECT, store)
    win = next(p for p in plan["pairs"] if "Windows" in p["label"])
    assert win["state"] == "unavailable"
    assert win["baseline"] == "1.1"
    assert len(plan["files"]) == 2


@pytest.mark.parametrize(
    "mode",
    ["ok", "redirect", "wrong-hash", "truncated", "overrun", "unsafe-redirect", "loop"],
)
def test_verified_download(tmp_path, mode):
    blob = b"some wheel bytes"
    row = dict(
        url="https://files.pythonhosted.org/packages/demo.whl",
        size=len(blob),
        sha256=hashlib.sha256(blob).hexdigest(),
    )
    requests = []

    def reply(request):
        requests.append(str(request.url))
        if mode == "loop":
            return httpx.Response(302, headers={"Location": row["url"]})
        if len(requests) == 1 and mode in {"redirect", "unsafe-redirect"}:
            location = (
                "https://example.com/payload"
                if mode == "unsafe-redirect"
                else "/new/demo.whl"
            )
            return httpx.Response(302, headers={"Location": location})
        content = (
            blob[:-1]
            if mode == "truncated"
            else blob + b"!"
            if mode == "overrun"
            else blob
        )
        return httpx.Response(200, content=content)

    if mode == "wrong-hash":
        row["sha256"] = "0" * 64
    with httpx.Client(transport=httpx.MockTransport(reply)) as client:
        if mode in {"ok", "redirect"}:
            assert download(client, row, tmp_path / "wheel") == len(blob)
        else:
            with pytest.raises(ValueError):
                download(client, row, tmp_path / "wheel")
    assert all(url.startswith("https://files.pythonhosted.org/") for url in requests)
    assert len(requests) <= 6


def test_stale_plan_and_corrupt_snapshot_cannot_be_promoted(tmp_path):
    store = catalog(tmp_path, [file("1.0"), file("1.1")])
    plan = plan_project(PROJECT, store)
    edited = deepcopy(plan)
    edited["pairs"][0]["wheels"][0]["url"] = "https://example.com/"
    with httpx.Client(
        transport=httpx.MockTransport(lambda r: pytest.fail("no download"))
    ) as client:
        with pytest.raises(ValueError, match="stale or modified"):
            collect_project(PROJECT, store, edited, client)
    wheel = plan["files"][0]["wheel"]
    data = facts(wheel)
    bad = deepcopy(data)
    bad["totals"]["compressed_bytes"] += 1
    with pytest.raises(ValueError, match="reconcile"):
        validate_snapshot(bad, wheel)
    cache = Contents(store)
    cache.record(wheel, data)
    registry = tmp_path / "projects.toml"
    registry.write_text('[[projects]]\nname="demo"\ndisplay_name="Demo"\nslug="demo"\n')
    destination = tmp_path / "publication"
    snapshot(registry, store.path.parent, destination)
    assert Contents(Store(destination, "demo")).load(wheel) == data
    next(cache.path.glob("*.gz")).write_bytes(b"corrupt")
    with pytest.raises(OSError):
        snapshot(registry, store.path.parent, destination)
    assert Contents(Store(destination, "demo")).load(wheel) == data


def test_inspection_failure_preserves_successful_endpoint(tmp_path, monkeypatch):
    store = catalog(tmp_path, [file("1.0"), file("1.1")])
    plan = plan_project(PROJECT, store)
    cache = Contents(store)
    first = plan["files"][0]["wheel"]
    cache.record(first, facts(first))
    monkeypatch.setattr("wheel_history.contents.download", lambda *a, **k: 100)

    def fail(*args):
        raise ValueError("corrupt ZIP")

    monkeypatch.setattr("wheel_history.contents.run_analyzer", fail)
    with httpx.Client() as client:
        result = collect_project(PROJECT, store, plan, client)
    assert result["cached"] == 1
    assert len(result["failed"]) == 1
    assert cache.load(first) == facts(first)
    assert store.load() is not None


@pytest.mark.skipif(
    not os.environ.get("WHEEL_HISTORY_TEST_ANALYZER"),
    reason="Use the analysis environment and WHEEL_HISTORY_TEST_ANALYZER=1",
)
def test_released_cli_collect_replay_and_offline_report(tmp_path, monkeypatch):
    rows, payloads = [], {}
    for version, count in (("1.0", 10), ("1.1", 100)):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("demo/__init__.py", "# Python\n" * count)
            archive.writestr("demo/tests/test_demo.py", "# test\n" * (200 - count))
            archive.writestr(
                f"demo-{version}.dist-info/METADATA",
                f"Name: demo\nVersion: {version}\n",
            )
        blob = buffer.getvalue()
        row = file(version, size=len(blob))
        row["hashes"]["sha256"] = hashlib.sha256(blob).hexdigest()
        payloads[row["url"]] = blob
        rows.append(row)
    store = catalog(tmp_path, rows)
    plan = plan_project(PROJECT, store)
    # The command reads JSON, so exercise the same tuple/list conversion here.
    plan = json.loads(json.dumps(plan))

    def reply(request):
        return httpx.Response(200, content=payloads[str(request.url)])

    with httpx.Client(transport=httpx.MockTransport(reply)) as client:
        result = collect_project(PROJECT, store, plan, client)
    assert result["downloaded"] == 2 and result["failed"] == []
    assert result["bytes"] == sum(map(len, payloads.values()))

    def denied(*a, **k):
        pytest.fail("Warm replay and rendering must not access the network")

    monkeypatch.setattr(httpx.Client, "send", denied)
    with httpx.Client() as client:
        warm = collect_project(PROJECT, store, plan, client)
    assert warm["downloaded"] == 0 and warm["cached"] == 2
    assert not list(store.path.parent.rglob("*.whl"))
    output = tmp_path / "site"
    routes = render([PROJECT], store.path.parent, output, site_prefix="/preview/")
    page = output / "project/demo/pypi-wheels/index.html"
    assert "Explore file changes" in page.read_text()
    comparison = next((output / "project/demo/pypi-wheels/contents").glob("*.html"))
    assert "baseline" in comparison.read_text().lower()
    assert any("contents/" in route for route in routes["routes"])
    registry = tmp_path / "projects.toml"
    registry.write_text('[[projects]]\nname="demo"\ndisplay_name="Demo"\nslug="demo"\n')
    invocation = CliRunner().invoke(
        main,
        [
            "--registry",
            str(registry),
            "--state-dir",
            str(store.path.parent),
            "plan",
            "--all",
            "--output",
            str(tmp_path / "plan.json"),
        ],
    )
    assert invocation.exit_code == 0, invocation.output
    assert (
        json.loads((tmp_path / "plan.json").read_text())["projects"][0][
            "download_bytes"
        ]
        == 0
    )
