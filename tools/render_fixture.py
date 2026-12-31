"""Build the same small, offline example exercised by the browser tests."""

from pathlib import Path

from tests.test_render import fixture_site

if __name__ == "__main__":
    _, output, _ = fixture_site(Path("tmp/fixture"))
    print(output / "project/demo/pypi-wheels/index.html")
