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

This repository is separate from Build Anatomy. Content inspection uses the
released `build-anatomy==0.3.0` CLI through its versioned JSON format.


Select an OS and CPU family, with manylinux and musllinux separate.
Regular and free-threaded CPython builds share a series. Each release uses one
actual wheel for the oldest available CPython version, preferring the regular build
when both threading modes exist for that version. Python versions and platform
policy versions do not split the series. The selected filename remains visible.
Replacement builds use the highest build tag automatically. Plot any number of
platforms with the checkboxes. “All current platforms” selects those available
in the latest stable release; historical choices remain individually selectable.
The initial plot shows Linux x86-64 (manylinux preferred), Windows x86-64 and
macOS ARM64 where available. Select a legend entry or chart point to choose the
platform used by the summary cards, ranked changes and detailed values table.

Releases always follow PEP 440 version order. Choose the last 12, 24 or 50
releases, all releases, or set an inclusive version range. Platform selection,
version bounds and prerelease/yank filters persist in the URL. The chart's
vertical axis rounds outward around sizes from **all** platforms in that range,
so toggling a line cannot change the scale. Missing releases remain gaps.

When wheels within a platform and release differ by more than 5%, the chart
adds a minimum–maximum whisker beside the representative point. Select a point
to inspect its range and expand a size-ordered table of wheels, including Python,
ABI and platform tags. The representative is marked. The download-size card also
shows the latest release's range when applicable. Ranges include all eligible
files, follow the yanked-file filter and report how many sizes are known.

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

## Explain size changes

Collect one representative wheel for each of the three default platforms across
the two latest stable releases: at most **six wheels per project**. Selection
uses the oldest available CPython version in each release, just like the chart.
Missing endpoints remain missing; an older release is not substituted.

```sh
pixi run wheel-history plan --all --output tmp/contents-plan.json
pixi run -e analysis wheel-history collect --plan tmp/contents-plan.json
pixi run -e analysis wheel-history render --offline --output site
```

Use `--project scipy` instead of `--all` to inspect just SciPy. The plan lists
selected filenames, cache hits, expected bytes and unavailable pairs. The limits
`--max-files 6` and `--max-bytes 500000000` apply to new downloads **per project**;
a pair is deferred if it cannot fit. Repeating a plan reuses verified snapshots
without downloading unchanged wheels. Regenerate the plan after refreshing
catalogs if the selected files changed.

Collection verifies each wheel against its PyPI size and SHA-256, inspects it
without installing or executing it, then discards the archive. Compressed
snapshots remain in `state/`. Rendering with snapshots requires the `analysis`
environment but makes no network requests and needs no original wheels.

The **What changed inside the wheel?** section shows category contributions,
with compressed and unpacked changes kept separate. **Explore file changes**
opens the full offline Build Anatomy comparison. Matching chart points and
ranked changes link to that report too. These comparisons explain which contents
grew or shrank, not which source or build decision caused the change. In
particular, the chosen macOS wheel does not represent every deployment-target
variant: the chart's size range still shows variation among all listed wheels.

## Development

```sh
pixi run test
pixi run lint
pixi run format-check
pixi run typecheck
pixi run -e browser install-browser
pixi run -e browser prepare-accessibility
pixi run -e browser test-browser
WHEEL_HISTORY_TEST_ANALYZER=1 pixi run -e analysis pytest tests/test_contents.py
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

CI uses versioned actions. After changing action versions or adding actions,
run `gh actions-lock` from an authenticated GitHub CLI and commit the lockfile.


## GitHub Pages

The **CI** workflow publishes after successful checks on `main`, every Monday,
and when run manually on `main` from the Actions tab. Pull requests run only
fixture-based checks. In **Settings → Pages**, select **GitHub Actions** as the
build and deployment source. The site is served at
<https://build-anatomy.github.io/wheel-history/>.

Each publication refreshes PyPI metadata, collects up to six new wheels per
project, and renders the site offline. Failed
project refreshes retain their last valid catalogs and display freshness
warnings; a first run with no valid catalogs cannot deploy. An individual wheel
inspection failure leaves metadata and successful comparisons available. Refresh
and collection status, download counts and bytes appear in the workflow logs.

The `wheel-data` branch is created automatically and stores validated manifests
and the catalogs they reference, including listing-change history. It also retains
compressed inspection snapshots and their index, so later runs need not download
unchanged wheels. It contains no wheel archives or generated HTML. Collection has read-only repository permissions;
a separate job validates and commits state before Pages deploys. Runs are
serialized so state writers cannot overlap. Changes to this branch do not
trigger another publication.

To restore the current data and rebuild locally:

```sh
pixi run python -m tools.pages restore --remote https://github.com/build-anatomy/wheel-history.git
pixi run -e analysis wheel-history render --offline --output site
```

For an older snapshot, fetch `wheel-data`, select a commit from its history,
and extract its state into an empty directory:

```sh
git fetch upstream wheel-data
git log FETCH_HEAD
mkdir -p tmp/restore
git archive <data-commit> state | tar -x -C tmp/restore
pixi run wheel-history --state-dir tmp/restore/state render --offline --output tmp/restored-site
```

Do not delete `wheel-data` unless you intend to discard monitoring history.
Temporary Actions artifacts can expire without losing this durable state.
