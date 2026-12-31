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
        page.locator("#history-chart circle").last.focus()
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
        mac_point = page.locator('#history-chart circle[data-line="1"]').last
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
