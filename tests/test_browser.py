"""Fixture-only interaction, accessibility and non-root routing checks."""

import functools
import os
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import pytest

from tools.accessibility_assets import checked_asset

from .fixtures import file
from .test_render import fixture_site


@pytest.fixture(scope="module")
def browser():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as driver:
        browser = driver.chromium.launch(
            executable_path=os.environ.get("BUILD_ANATOMY_CHROMIUM")
        )
        yield browser
        browser.close()


@pytest.fixture
def site(tmp_path, request):
    _, output, _ = fixture_site(tmp_path, extra_files=getattr(request, "param", ()))

    class Quiet(SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass

    handler = functools.partial(Quiet, directory=str(output.parent))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}/preview"
    server.shutdown()
    server.server_close()
    thread.join()


def scan(page):
    page.add_script_tag(path=str(checked_asset()))
    result = page.evaluate(
        """async () => await axe.run(document, {runOnly: {type:'tag', values:['wcag2a','wcag2aa','wcag21a','wcag21aa','wcag22aa']}, preload:false})"""
    )
    assert not result["violations"], [
        (v["id"], [(n["target"], n.get("failureSummary")) for n in v["nodes"]])
        for v in result["violations"]
    ]


@pytest.mark.parametrize("width", [1440, 390])
def test_history_controls_and_accessibility(browser, site, width):
    from playwright.sync_api import expect

    page = browser.new_page(viewport={"width": width, "height": 1000})
    failures = []
    remote = []
    page.on("pageerror", lambda e: failures.append(str(e)))

    def route(request):
        if request.request.url.startswith(site.rsplit("/preview", 1)[0]):
            request.continue_()
        else:
            remote.append(request.request.url)
            request.abort()

    page.route("**/*", route)
    try:
        page.goto(site + "/")
        scan(page)
        page.locator("pre").focus()
        expect(page.locator("pre")).to_be_focused()
        page.get_by_role("link", name="Explore history", exact=False).click()
        expect(page.locator("#chart-legend button")).to_be_visible()
        expect(page.get_by_label("Details for", exact=True)).to_have_count(0)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        scan(page)
        page.locator("#history-chart .chart-point").last.focus()
        expect(page.locator("#point-detail")).to_contain_text("1.13:")
        expect(page.locator("#point-detail")).to_contain_text("uploaded 2026-01-01")
        expect(page.locator("#point-detail")).not_to_contain_text("T12:00")
        expect(page.locator("#summary-cards")).to_contain_text("+1.6 MB")
        expect(page.locator("#build")).to_have_count(0)
        expect(page.locator("#order")).to_have_count(0)
        bounds = page.locator("#history-chart svg").evaluate(
            "s=>[s.dataset.yMin,s.dataset.yMax]"
        )
        page.locator("#all-platforms").check()
        expect(page.locator("#chart-legend button")).to_have_count(2)
        assert (
            page.locator("#history-chart svg").evaluate(
                "s=>[s.dataset.yMin,s.dataset.yMax]"
            )
            == bounds
        )
        page.locator("#window").select_option("all")
        page.reload()
        expect(page.locator("#window")).to_have_value("all")
        expect(page.locator("#all-platforms")).to_be_checked()
        expect(page.locator("#selected-file")).to_contain_text(
            "cp312-cp312-manylinux_2_28"
        )
        page.get_by_text("Wheel values and explicit comparisons", exact=True).click()
        expect(page.locator("#history-table")).to_contain_text("demo-1.12-1-")
        # Replacement builds are selected automatically; the change remains
        # comparable when the next version has no build tag.
        page.locator("#from").select_option("1.0")
        page.locator("#to").select_option("1.13")
        page.get_by_role("button", name="Compare sizes").click()
        expect(page.locator("#pair-result")).to_contain_text(
            "Warning: this comparison crosses"
        )
        page.locator("#range-start").select_option("1.9")
        page.locator("#range-end").select_option("1.12")
        expect(page.locator("#window")).to_have_value("custom")
        page.reload()
        expect(page.locator("#range-start")).to_have_value("1.9")
        expect(page.locator("#range-end")).to_have_value("1.12")
        assert page.locator("#history-table tbody th").all_text_contents() == [
            "1.9",
            "1.10",
            "1.11",
            "1.12",
        ]
        expect(page.locator("#summary-cards")).to_contain_text("11.0 MB")
        # Coverage describes the latest stable release, even when the chart
        # stops earlier. The free-threaded flag is in Python tags, not Platform.
        expect(page.locator("#matrix-table caption")).to_contain_text("1.13")
        windows = page.locator("#matrix-table tbody tr").filter(
            has_text="Windows ARM64"
        )
        expect(windows.locator("td").first).to_have_text("cp313t")
        expect(windows.locator("th")).to_have_text("Windows ARM64")

        page.locator("#window").select_option("all")
        page.locator("#prereleases").check()
        expect(page.locator("#history-table")).to_contain_text("1.14rc1")
        page.locator("#file-search").fill("absentfilename")
        expect(page.locator("#file-count")).to_have_text("No matching files")
        page.locator("#file-search").fill("win_arm64")
        expect(page.locator("#file-count")).to_contain_text("1 matching files")
        page.locator("#chart-legend").get_by_role(
            "button", name="Windows ARM64", exact=True
        ).click()
        expect(page.locator("#selected-file")).to_contain_text("cp313-cp313t-win_arm64")
        page.locator("#all-platforms").uncheck()
        expect(page.locator("#history-chart circle")).to_have_count(0)
        expect(page.locator("#point-detail")).to_contain_text("Select a platform")
        page.locator("#all-platforms").check()
        scan(page)
        assert not failures and not remote
    finally:
        page.close()


def test_no_javascript_has_meaningful_summary_and_table(browser, site):
    context = browser.new_context(java_script_enabled=False)
    page = context.new_page()
    try:
        page.goto(site + "/project/demo/pypi-wheels/index.html")
        assert "12.6 MB" in page.locator("#summary-cards").inner_text()
        assert page.locator("#files-table tbody tr").count() > 0
        assert page.locator("#chart-legend").is_hidden()
        assert page.locator("#history-chart .wheel-range").count() > 0
        assert "1.0–12.6 MB" in page.locator("#variation-summary").inner_text()
        page.locator("#wheel-variants summary").click()
        assert page.locator("#variants-table tbody tr").count() == 2
        assert "Representative" in page.locator("#variants-table").inner_text()
        page.get_by_text("Wheel values and explicit comparisons", exact=True).click()
        assert page.locator("#history-table").is_visible()
    finally:
        context.close()


@pytest.mark.parametrize(
    "site",
    [
        [
            file("1.13", "cp314-cp314-win_amd64"),
            file("1.13", "cp314-cp314-macosx_14_0_arm64"),
            file("1.13", "cp314-cp314-win_arm64"),
            file("1.0", "cp39-cp39-win32"),
        ]
    ],
    indirect=True,
)
def test_default_platforms_and_current_only_toggle(browser, site):
    from playwright.sync_api import expect

    page = browser.new_page()
    try:
        page.goto(site + "/project/demo/pypi-wheels/")
        expected = [
            "Linux x86-64 · manylinux",
            "macOS ARM64",
            "Windows x86-64",
        ]
        assert page.locator("#chart-legend button").all_text_contents() == expected
        mac_point = page.locator('#history-chart .chart-point[data-line="1"]').last
        mac_point.focus()
        expect(mac_point).to_be_focused()
        mac_legend = page.locator("#chart-legend").get_by_role(
            "button", name="macOS ARM64", exact=True
        )
        expect(mac_legend).to_have_attribute("aria-pressed", "true")
        expect(page.locator("#selected-file")).to_contain_text("macosx_14_0_arm64")
        expect(page.locator("#history-table caption")).to_contain_text("macOS ARM64")
        page.reload()
        expect(mac_legend).to_have_attribute("aria-pressed", "true")
        # Regular and free-threaded Windows ARM64 wheels have one checkbox.
        current = page.locator('.platform-choice[data-current="true"]')
        historical = page.locator('.platform-choice[data-current="false"]')
        expect(current).to_have_count(4)
        expect(historical).to_have_count(1)
        page.locator("#all-platforms").check()
        expect(historical).not_to_be_checked()
        expect(page.locator("#chart-legend button")).to_have_count(4)
        page.reload()
        expect(page.locator("#all-platforms")).to_be_checked()
        # The current-platform toggle does not undo explicit historical choices.
        historical.check()
        page.locator("#all-platforms").uncheck()
        expect(historical).to_be_checked()
        expect(page.locator("#chart-legend button")).to_have_count(1)
        page.locator("#all-platforms").check()
        expect(page.locator("#chart-legend button")).to_have_count(5)
        # Bookmarks for the old split series resolve to the merged series.
        old_ids = page.evaluate("""() => {
            const d = JSON.parse(document.getElementById('history-data').textContent);
            const id = d.series.find(s => s.label === 'Windows ARM64 · CPython').id;
            return Object.keys(d.series_aliases).filter(k => d.series_aliases[k] === id);
        }""")
        assert len(old_ids) == 2
        page.goto(site + "/project/demo/pypi-wheels/?platforms=" + ",".join(old_ids))
        expect(page.locator("#chart-legend button")).to_have_count(1)
        expect(page.locator("#selected-file")).to_contain_text("cp313-cp313t-win_arm64")
        page.locator("#all-platforms").check()
        page.locator("#all-platforms").uncheck()
        page.reload()
        expect(page.locator("#chart-legend button")).to_have_count(0)
        scan(page)
    finally:
        page.close()


@pytest.mark.parametrize(
    "site",
    [
        [
            file("1.10", "cp311-cp311-macosx_11_0_arm64", size=10_000_000),
            file("1.10", "cp312-cp312-macosx_14_0_arm64", size=10_500_001),
            file("1.11", "cp311-cp311-macosx_11_0_arm64", size=10_000_000),
            file("1.11", "cp312-cp312-macosx_14_0_arm64", size=10_500_000),
            file("1.12", "cp311-cp311-macosx_11_0_arm64", size=10_000_000),
            file("1.12", "cp312-cp312-macosx_14_0_arm64", size=5_000_000),
            file("1.12", "cp313-cp313t-macosx_14_0_arm64", size=5_100_000),
            file("1.13", "cp311-cp311-macosx_11_0_arm64", size=None),
            file("1.13", "cp312-cp312-macosx_14_0_arm64", size=5_000_000),
            file("1.13", "cp313-cp313-macosx_11_0_arm64", size=10_000_000),
            file(
                "1.13",
                "cp314-cp314-macosx_14_0_arm64",
                size=20_000_000,
                yanked="withdrawn",
            ),
        ]
    ],
    indirect=True,
)
@pytest.mark.parametrize("width", [1440, 390])
def test_wheel_ranges_and_variant_details(browser, site, width):
    import re

    from playwright.sync_api import expect

    page = browser.new_page(viewport={"width": width, "height": 1000})
    try:
        page.goto(site + "/project/demo/pypi-wheels/")

        def point(version):
            return page.locator("#history-chart").get_by_role(
                "button", name=re.compile(r"macOS ARM64 .* " + re.escape(version) + ":")
            )

        expect(point("1.10")).to_have_attribute("data-spread", "true")
        expect(point("1.11")).to_have_attribute("data-spread", "false")
        point("1.13").focus()
        expect(point("1.13")).to_be_focused()
        # Unknown representative size must not become a dot at zero. Other
        # known files still establish a meaningful, keyboard-accessible range.
        expect(point("1.13").locator("circle")).to_have_count(0)
        expect(point("1.13").locator(".wheel-range")).to_have_count(1)
        expect(page.locator("#variation-summary")).to_contain_text(
            "Known sizes: 5.0–10.0 MB"
        )
        expect(page.locator("#variation-summary")).to_contain_text(
            "Sizes known for 2 of 3"
        )
        expect(page.locator("#summary-cards article").first).to_contain_text(
            "Known wheel sizes: 5.0–10.0 MB"
        )
        page.locator("#wheel-variants summary").click()
        rows = page.locator("#variants-table tbody tr")
        expect(rows).to_have_count(3)
        expect(rows.last).to_contain_text("Unavailable")
        expect(rows.last).to_contain_text("Representative")
        expect(rows.first).to_contain_text("cp312-cp312")
        expect(rows.first).to_contain_text("macosx_14_0_arm64")
        page.locator("#yanked").check()
        expect(page.locator("#variation-summary")).to_contain_text(
            "Known sizes: 5.0–20.0 MB"
        )
        expect(rows).to_have_count(4)
        expect(page.locator("#variants-table")).to_contain_text("Yanked")
        page.locator("#yanked").uncheck()
        point("1.12").focus()
        point("1.12").press("Space")
        expect(point("1.12")).to_be_focused()
        expect(page.locator("#variation-context")).to_contain_text("Release 1.12")
        expect(rows.locator("td:first-child")).to_have_text(
            [
                "5.0 MB5,000,000 bytes",
                "5.1 MB5,100,000 bytes",
                "10.0 MB10,000,000 bytes",
            ]
        )
        page.reload()
        expect(page.locator("#variation-context")).to_contain_text("Release 1.12")
        page.locator("#wheel-variants summary").click()
        scan(page)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        # Returning to a release at exactly the threshold hides the variation
        # panel, even if a different release in the series is still flagged.
        point("1.11").focus()
        expect(page.locator("#wheel-variation")).to_be_hidden()
    finally:
        page.close()


@pytest.fixture
def content_evidence(monkeypatch):
    """Keep UI checks independent of the analyzer process tested separately."""
    from wheel_history.contents import plan_project

    def reports(project, store, output):
        pair = plan_project(project, store)["pairs"][0]
        old, new = pair["wheels"]
        change = new["size"] - old["size"]
        report = output / "contents/demo.html"
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(
            '<!doctype html><html lang="en"><title>Comparison</title><h1>Wheel comparison</h1></html>'
        )
        pair.update(
            state="complete",
            href="contents/demo.html",
            filenames=[old["filename"], new["filename"]],
            hashes=[old["sha256"], new["sha256"]],
            summary={
                k: dict(delta=change) for k in ("archive_bytes", "uncompressed_bytes")
            },
            categories=[
                dict(
                    label="Python code",
                    delta=dict(compressed_bytes=change, uncompressed_bytes=change),
                )
            ],
            warnings=["Wheel tags differ; compare the exact filenames."],
        )
        return [pair]

    monkeypatch.setattr("wheel_history.content_reports.reports", reports)


@pytest.mark.usefixtures("content_evidence")
@pytest.mark.parametrize(
    "site",
    [(file("1.13", "cp310-cp310-manylinux_2_17_x86_64", yanked=True),)],
    indirect=True,
)
@pytest.mark.parametrize("width", [1440, 390])
def test_content_comparison_links_follow_exact_wheels(browser, site, width):
    from playwright.sync_api import expect

    page = browser.new_page(viewport={"width": width, "height": 1000})
    try:
        page.goto(site + "/project/demo/pypi-wheels/")
        panel = page.get_by_role("region", name="What changed inside the wheel?")
        expect(panel.get_by_role("link", name="Explore file changes")).to_be_visible()
        panel.get_by_text("Category breakdown and compared wheels", exact=True).click()
        expect(panel.get_by_role("rowheader", name="Python code").first).to_be_visible()
        scan(page)
        expect(page.locator("#content-link a")).to_be_visible()
        page.locator("#history-chart .chart-point").first.focus()
        expect(page.locator("#content-link a")).to_have_count(0)
        page.locator("#history-chart .chart-point").last.focus()
        expect(page.locator("#content-link a")).to_be_visible()
        # Enabling yanked wheels changes the representative. Do not link that
        # different artifact to an analysis made for the original selection.
        page.locator("#yanked").check()
        expect(page.locator("#content-link a")).to_have_count(0)
        page.locator("#yanked").uncheck()
        page.locator("#content-link a").focus()
        page.keyboard.press("Enter")
        expect(page.get_by_role("heading", name="Wheel comparison")).to_be_visible()
        assert page.url.endswith("/contents/demo.html")
    finally:
        page.close()
