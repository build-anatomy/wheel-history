import pytest


def pytest_addoption(parser):
    parser.addoption("--run-browser", action="store_true")


def pytest_collection_modifyitems(config, items):
    if not config.getoption("--run-browser"):
        for item in items:
            if item.path.name == "test_browser.py":
                item.add_marker(
                    pytest.mark.skip(reason="Use pixi run -e browser test-browser")
                )
