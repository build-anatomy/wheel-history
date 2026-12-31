import csv
from html.parser import HTMLParser
from urllib.parse import unquote, urlsplit

import httpx
import pytest
from click.testing import CliRunner

from wheel_history.cli import main
from wheel_history.models import parse_index
from wheel_history.registry import Project
from wheel_history.render import axis_bounds, project_model, render
from wheel_history.storage import Store

from .fixtures import file, index


def fixture_site(root, prefix="/preview/", extra_files=()):
    files = [
        file(
            f"1.{i}",
            size=10_000_000 + i * 200_000,
            uploaded=f"2026-01-{i + 1:02d}T12:00:00Z",
        )
        for i in range(14)
    ]
    files += [
        file("1.12", build="1", size=11_000_000),
        file("1.13", tags="cp313-cp313t-win_arm64"),
        file("1.14rc1"),
        file("1.0", tags="cp312-cp312-manylinux_2_28_x86_64", size=99_000_000),
        file("1.13", tags="cp313-cp313-manylinux_2_35_x86_64", size=1_000_000),
    ]
    files.extend(extra_files)
    files[11]["size"] = 8_000_000
    files[13] = file("1.13", tags="cp312-cp312-manylinux_2_28_x86_64", size=12_600_000)
    invalid = file()
    invalid["filename"] = "<script>alert(1)</script>.whl".replace("/", "_")
    files.append(invalid)
    versions = [f"1.{i}" for i in range(14)] + ["1.14rc1"]
    data = index(files, versions)
    if any(w["size"] is None for w in files):
        data["meta"]["api-version"] = "1.0"
    wheels, versions, api = parse_index(data, "demo")
    state = root / "state"
    store = Store(state, "demo")
    store.publish(wheels, versions, api, "2026-12-31T12:00:00Z", {})
    output = root / "host" / "preview"
    summary = render(
        [Project("demo", "Demo <package>", "demo")], state, output, site_prefix=prefix
    )
    return state, output, summary


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []

    def handle_starttag(self, tag, attrs):
        self.links += [
            value for key, value in attrs if key in ("href", "src") and value
        ]


def test_offline_render_links_escaping_and_determinism(tmp_path, monkeypatch):
    def denied(*a, **k):
        raise AssertionError("Rendering must not use HTTP")

    monkeypatch.setattr(httpx.Client, "send", denied)
    state, output, summary = fixture_site(tmp_path)
    assert summary["site_prefix"] == "/preview/"
    assert summary["projects"][0]["unparsed"] == 1
    page = (output / "project/demo/pypi-wheels/index.html").read_text()
    assert "Demo &lt;package&gt;" in page
    assert "<script>alert(1)" not in page
    assert "application/json" in page and "Representative wheel" in page
    for path in output.rglob("*.html"):
        parser = Links()
        parser.feed(path.read_text())
        for link in parser.links:
            parsed = urlsplit(link)
            if parsed.scheme or not parsed.path:
                continue
            target = (path.parent / unquote(parsed.path)).resolve()
            assert target.is_relative_to(output.resolve())
            assert target.exists(), (path, link)
    before = {
        str(p.relative_to(output)): p.read_bytes()
        for p in output.rglob("*")
        if p.is_file()
    }
    render(
        [Project("demo", "Demo <package>", "demo")],
        state,
        output,
        site_prefix="/preview/",
    )
    assert before == {
        str(p.relative_to(output)): p.read_bytes()
        for p in output.rglob("*")
        if p.is_file()
    }
    with (output / "project/demo/pypi-wheels/files.csv").open() as csv_file:
        assert len(list(csv.DictReader(csv_file))) == summary["projects"][0]["files"]


def test_missing_catalog_and_cli_errors(tmp_path):
    registry = tmp_path / "projects.toml"
    registry.write_text('[[projects]]\nname="demo"\ndisplay_name="Demo"\nslug="demo"\n')
    runner = CliRunner()
    args = ["--registry", str(registry), "--state-dir", str(tmp_path / "state")]
    result = runner.invoke(
        main, args + ["render", "--offline", "--output", str(tmp_path / "site")]
    )
    assert result.exit_code == 0, result.output
    assert (
        "No validated catalog"
        in (tmp_path / "site/project/demo/pypi-wheels/index.html").read_text()
    )
    assert runner.invoke(main, args + ["sync"]).exit_code != 0
    assert (
        runner.invoke(main, args + ["sync", "--all", "--project", "demo"]).exit_code
        != 0
    )
    assert runner.invoke(main, args + ["sync", "--project", "unknown"]).exit_code != 0
    with pytest.raises(ValueError, match="site-prefix"):
        render([], tmp_path / "state", tmp_path / "site", site_prefix="/../escape/")


def test_stable_volume_compares_visible_predecessor(tmp_path):
    store = Store(tmp_path, "demo")
    wheels, versions, api = parse_index(
        index(
            [file("1.0", size=100), file("2.0rc1", size=1000), file("2.0", size=120)]
        ),
        "demo",
    )
    store.publish(wheels, versions, api, "2026-12-31T12:00:00Z", {})
    model = project_model(Project("demo", "Demo", "demo"), store)
    assert model["releases"][-1]["accounting"]["contributions"]["matched"] == 20


@pytest.mark.parametrize(
    "values",
    [[], [None], [0], [35_000_000], [30_100_000, 37_900_000], [1, 200_000_000]],
)
def test_chart_axis_encloses_values_and_handles_flat_or_missing_data(values):
    lower, upper, step = axis_bounds(values)
    assert lower < upper and step > 0
    assert all(lower <= value <= upper for value in values if value is not None)
    if values == [30_100_000, 37_900_000]:
        assert lower == 30_000_000 and upper == 38_000_000
