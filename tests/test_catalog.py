import httpx
import pytest

from wheel_history.models import parse_index
from wheel_history.pypi import ACCEPT, retry_delay, sync
from wheel_history.registry import load_registry
from wheel_history.storage import Store

from .fixtures import file, index

STAMP = "2026-12-01T00:00:00Z"


def refresh(store, response, stamp=STAMP):
    with httpx.Client(transport=httpx.MockTransport(lambda req: response)) as client:
        return sync(store, client=client, sleep=lambda _: None, clock=lambda: stamp)


def response(data, status=200, **headers):
    return httpx.Response(
        status, json=data, headers={"content-type": ACCEPT, **headers}
    )


def test_facts_tags_yanks_invalid_and_legacy_versions():
    a = file(
        tags="cp311.cp312-abi3-manylinux2014_x86_64.manylinux_2_17_x86_64", yanked=""
    )
    b = file("2.0rc1", build="2abc", uploaded=None)
    invalid = file()
    invalid["filename"] = "unparseable.whl"
    mismatch = file(name="someone_else")
    sdist = dict(filename="demo-0.1.tar.gz")
    files, versions, api = parse_index(
        index([a, b, invalid, mismatch, sdist], ["bad version", "1.1"]), "demo"
    )
    assert len(files) == 4
    wheel = next(w for w in files if w.filename == a["filename"])
    assert len(wheel.tags) == 4 and wheel.yanked and wheel.yank_reason == ""
    built = next(w for w in files if w.filename == b["filename"])
    assert built.build == "2abc" and built.uploaded is None
    assert sum(w.parse_error is not None for w in files) == 2
    assert set(versions) == {"1.0", "1.1", "2.0rc1", "bad version"}
    assert api == "1.4"


def test_identical_refresh_and_conditional_reuse(tmp_path):
    store = Store(tmp_path, "demo")
    assert refresh(store, response(index(), etag='"v1"'))["changed"]
    original = store.load()
    original_key = store.manifest()["catalog_sha256"]
    assert not refresh(store, response(index(), etag='"v1"'), "2026-12-02T00:00:00Z")[
        "changed"
    ]
    assert store.load() == original
    assert store.manifest()["catalog_sha256"] == original_key
    assert len(list((store.path / "catalogs").iterdir())) == 1

    def handler(req):
        assert req.headers["if-none-match"] == '"v1"'
        assert req.headers["accept"] == ACCEPT
        assert req.url.path == "/simple/demo/"
        return httpx.Response(304)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        assert sync(store, client=client, clock=lambda: STAMP)["cached"]
    assert store.load() == original


@pytest.mark.parametrize(
    "bad",
    [
        None,
        {},
        index([]),
        index([file(name="other")]) | {"name": "other"},
        index() | {"meta": {"api-version": "2.0"}},
        index() | {"files": [file(size=-1)]},
        index() | {"files": [file(size=None)]},
        index() | {"files": [file(size=True)]},
    ],
)
def test_invalid_response_preserves_state(tmp_path, bad):
    store = Store(tmp_path, "demo")
    refresh(store, response(index()))
    key = store.manifest()["catalog_sha256"]
    assert "error" in refresh(store, response(bad))
    assert store.manifest()["catalog_sha256"] == key
    assert store.load()["files"][0]["size"] == 100


def test_listing_history_and_reviewed_removal(tmp_path):
    store = Store(tmp_path, "demo")
    refresh(store, response(index()))
    refresh(store, response(index([file(yanked="bad")])), "2026-12-02T00:00:00Z")
    refresh(
        store,
        response(index([file(), file(tags="cp311-cp311-win_arm64")])),
        "2026-12-03T00:00:00Z",
    )
    assert [e["kind"] for e in store.load()["events"]] == [
        "listed",
        "changed",
        "changed",
        "listed",
    ]
    assert store.load()["events"][1]["after"]["yank_reason"] == "bad"
    result = refresh(store, response(index()))
    assert "Suspicious removal" in result["error"]
    assert len(store.load()["files"]) == 2
    with httpx.Client(
        transport=httpx.MockTransport(lambda _: response(index()))
    ) as client:
        assert sync(store, client=client, accept_removals=True)["changed"]
    assert store.load()["events"][-1]["kind"] == "removed"


def test_retries_truncation_and_content_type(tmp_path):
    store = Store(tmp_path, "demo")
    calls, delays = [], []

    def handler(req):
        calls.append(req)
        return (
            response(index())
            if len(calls) == 2
            else httpx.Response(429, headers={"retry-after": "2"})
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = sync(store, client=client, sleep=delays.append)
    assert result["requests"] == 2 and delays == [2]
    key = store.manifest()["catalog_sha256"]
    for r in (
        httpx.Response(200, content=b'{"files":[', headers={"content-type": ACCEPT}),
        httpx.Response(200, text="<html>", headers={"content-type": "text/html"}),
        httpx.Response(302, headers={"location": "https://other.invalid/"}),
    ):
        assert "error" in refresh(store, r)
        assert store.manifest()["catalog_sha256"] == key
    with pytest.raises(ValueError, match="budget"):
        retry_delay("3600", 0)


def test_missing_fields_v10_and_duplicate_rows(tmp_path):
    legacy = index([file(size=None)])
    legacy["meta"]["api-version"] = "1.0"
    del legacy["versions"]
    files, versions, _ = parse_index(legacy, "demo")
    assert files[0].size is None and versions == ["1.0"]
    assert len(parse_index(index([file(), file()]), "demo")[0]) == 1
    with pytest.raises(ValueError, match="Conflicting"):
        parse_index(index([file(), file(size=101)]), "demo")
    assert "error" in refresh(Store(tmp_path, "demo"), httpx.Response(304))


def test_tampered_generation_is_not_reused(tmp_path):
    store = Store(tmp_path, "demo")
    refresh(store, response(index()))
    path = next((store.path / "catalogs").iterdir())
    path.write_text("{}")
    assert "Catalog digest mismatch" in refresh(store, httpx.Response(304))["error"]


def test_registry_normalizes_and_rejects_duplicate_or_unsafe_slugs(tmp_path):
    path = tmp_path / "projects.toml"
    entry = '[[projects]]\nname="Demo.Pkg"\ndisplay_name="Demo"\nslug="demo"\n'
    path.write_text(entry)
    assert load_registry(path)[0].name == "demo-pkg"
    path.write_text(entry * 2)
    with pytest.raises(ValueError, match="unique"):
        load_registry(path)
    path.write_text(entry.replace('slug="demo"', 'slug="../demo"'))
    with pytest.raises(ValueError, match="slug"):
        load_registry(path)


def test_corrupt_manifest_returns_project_error_without_overwriting(tmp_path):
    store = Store(tmp_path, "demo")
    store.path.mkdir(parents=True)
    manifest = store.path / "manifest.json"
    manifest.write_text("{broken")
    result = refresh(store, httpx.Response(304))
    assert "error" in result and result["requests"] == 0
    assert manifest.read_text() == "{broken"
