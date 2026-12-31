"""Fixture-only interaction, accessibility and non-root routing checks."""

import functools
import os
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import pytest

from tools.accessibility_assets import checked_asset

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
def site(tmp_path):
    _, output, _ = fixture_site(tmp_path)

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
        page.goto(site + "/pypi-wheels/index.html")
        scan(page)
        page.get_by_role("link", name="Explore history", exact=False).click()
        expect(page.locator("#series")).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        scan(page)
        page.locator("#history-chart circle").last.focus()
        expect(page.locator("#point-detail")).to_contain_text("1.13:")
        expect(page.locator("#summary-cards")).to_contain_text(
            "No adjacent comparable wheel"
        )
        page.locator("#window").select_option("all")
        page.reload()
        expect(page.locator("#window")).to_have_value("all")
        page.get_by_text("Wheel values and explicit comparisons", exact=True).click()
        expect(page.locator("#history-table")).to_contain_text(
            "Ambiguous: choose a build tag"
        )
        page.locator("#build").select_option("build:")
        expect(page.locator("#summary-cards")).to_contain_text("+0.2 MB")
        page.locator("#from").select_option("1.0")
        page.locator("#to").select_option("1.13")
        page.get_by_role("button", name="Compare sizes").click()
        expect(page.locator("#pair-result")).to_contain_text(
            "Warning: this comparison crosses"
        )
        page.get_by_text("More series options", exact=True).click()
        page.locator("#prereleases").check()
        expect(page.locator("#history-table")).to_contain_text("1.14rc1")
        page.locator("#file-search").fill("absentfilename")
        expect(page.locator("#file-count")).to_have_text("No matching files")
        page.locator("#file-search").fill("win_arm64")
        expect(page.locator("#file-count")).to_contain_text("1 matching files")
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
        assert page.locator("#series").is_hidden()
        page.get_by_text("Wheel values and explicit comparisons", exact=True).click()
        assert page.locator("#history-table").is_visible()
    finally:
        context.close()
