# Wheel History

Explore how Python wheels change across releases and platforms.

Part of Build Anatomy, Wheel History distinguishes growth within a wheel from
changes to a project's platform coverage.

```sh
pixi run wheel-history sync --all
pixi run wheel-history render --offline --output site
pixi run python -m http.server --directory site 8000
```

Open `http://localhost:8000/pypi-wheels/`. The initial registry contains NumPy,
SciPy and scikit-learn; add an entry to `projects.toml` to track another project.

Sync reads the PyPI Simple JSON index. It does not download wheels. Rendering
uses only saved metadata and local assets. Catalogs live in `state/` by default;
use the global `--state-dir` and `--registry` options for other locations.

Historical coverage is limited to files still listed when monitoring begins.
Release totals mean the sum of listed wheel files, not download traffic,
dependencies, typical installation size or actual storage consumed by PyPI.

This repository is separate from Build Anatomy. Later content inspection will
use the released `build-anatomy==0.3.0` CLI, never a sibling development checkout.


Select an OS and CPU family, with manylinux and musllinux separate and
GIL-enabled and free-threaded CPython separate. Each release uses one actual
wheel for the oldest available CPython version. Python versions and platform
policy versions do not split the series. The selected filename remains visible.
Replacement builds use the highest build tag automatically. Plot any number of
platforms with the checkboxes, or select all. “Details for” chooses the series
used by the summary cards, ranked changes and data table; selecting a legend
entry does the same.

Releases always follow PEP 440 version order. Choose the last 12, 24 or 50
releases, all releases, or set an inclusive version range. Platform selection,
version bounds and prerelease/yank filters persist in the URL. The chart's
vertical axis rounds outward around sizes from **all** platforms in that range,
so toggling a line cannot change the scale. Missing releases remain gaps.

Each project page separates one wheel's size, wheel coverage, and summed release
volume. Coverage combines regular and free-threaded Python by platform, showing
`cp314t`-style tags alongside regular Python tags. Platforms in the latest stable
release appear first, with historical-only platforms in a separate table that
shows their last available stable release. This overview stays independent of
the chart's version range. Release-volume changes are reconciled into matched files, added and
removed coverage, and unresolved build variants. The complete file metadata is
available as CSV. Tables and initial summaries work without JavaScript.

For a site mounted under a path, pass `--site-prefix /wheel-history/`. Mount the
contents of the output directory at that path; all page and asset links are
relative. The output includes a `routes.json` manifest for site assembly.

See [data and comparison policy](docs/architecture.md) for catalog storage,
selection overrides, failure handling and the distinction between listing
observations and upload dates.

## Development

```sh
pixi run test
pixi run lint
pixi run format-check
pixi run typecheck
pixi run -e browser install-browser
pixi run -e browser prepare-accessibility
pixi run -e browser test-browser
pixi run fixture-preview
```

The fixture preview is generated under `tmp/fixture/host/preview/`, including
multiple build tags, missing coverage and an unparsed filename. Tests use
synthetic metadata, without requests to PyPI or downloads of tracked wheels.
Browser checks cover desktop and narrow layouts, keyboard interaction, URL
selection, offline assets, no-JavaScript content and axe-core WCAG checks.
Playwright may require `python -m playwright install --with-deps chromium` on a
fresh Linux machine. Set `BUILD_ANATOMY_CHROMIUM` to use an existing browser.

The accessibility asset downloader is adapted from Build Anatomy; its license is
in `tools/BUILD-ANATOMY-LICENSE`. The site uses the Build Anatomy logo.

CI uses versioned actions. Before enabling workflows in a new remote repository,
run `gh actions-lock` from an authenticated GitHub CLI to generate the lockfile.
