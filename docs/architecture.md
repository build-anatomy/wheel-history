# Data and comparison policy

`pypi.py` collects index metadata; `contents.py` is the separate, opt-in wheel
download boundary. `sync` requests the Simple JSON project
index, not individual releases or distribution files. HTTP validators and
freshness live in each project's manifest. A validated catalog generation holds
file facts, the release universe and observed listing changes. Publishing its
SHA-256 in the manifest is the atomic commit point. Failed refreshes leave that
pointer unchanged. Old generations remain locally available; remote retention
is a separate publication concern.

A currently listed file was observed at the manifest's `last_success`; its first
observation and intervening changes are in the event history. Removed files stay
in that history. Observation times are monitoring times, not original yank or
deletion times. Identical refreshes update freshness without rewriting catalog
facts. A mass-removal warning requires review before `sync --accept-removals`.
No API client can identify every syntactically valid but incomplete response;
structural validation and conservative removal thresholds protect common cases.

A series groups OS and CPU family, keeping manylinux, musllinux and unspecified
Linux libc separate. CPython's regular and free-threaded builds share a series;
PyPy and generic Python wheels also have their own runtime families. CPython
versions, ABI versions and platform-policy floors do not define series identity.
Legacy macOS `intel` tags are grouped with x86-64, including wheels advertising
both tags. Original compatibility tags remain available in the file inventory.
A universal2 artifact remains a single multi-architecture wheel, not two files.
Unknown platform tags stay distinct rather than being guessed into a family.

Each release uses one actual representative wheel: the oldest available CPython
version, compared numerically. For a version tie, regular builds precede
free-threaded builds, followed by a stable ordering of the exact expanded tags.
Size and upload timestamp never influence this selection. If that representative has several build tags, the highest numeric build number wins,
then its suffix. An absent tag precedes numbered builds. This normally selects
a replacement build, without requiring the reader to resolve duplicate files.
Yank filtering happens before choosing the representative. Exact
filenames, tags and sizes remain in the catalog and are inspectable on the page.

The default plot selects current CPython series for Linux x86-64 (manylinux
preferred), Windows x86-64 and macOS ARM64. Missing platforms are omitted; if
none is available, a fallback prefers continuous representative coverage.
Linux x86-64 manylinux supplies the detail cards when available. A registry
entry's `default_tags` can supply example tags to choose their platform family;
it replaces the plotted default for that OS without restricting the family
to those Python versions or policy floors.
Adding new Python versions or manylinux policy versions leaves series IDs stable.

Series tables always use PEP 440 release order. Missing releases break comparisons,
while changing the representative's Python version, platform-policy version or
build tag does not.
Optional comparisons across intervening releases are explicitly qualified.
Yanked files and prereleases are opt-in for series, but release totals count all
distinct listed wheels for each included release.

Release-volume accounting matches individual inventory files within each family,
retaining interpreter/ABI tags but ignoring platform-policy versions. An added
Python wheel increases a release's total even though it doesn't create another
platform series. It belongs to added files, not growth of an existing wheel.
Build-tag replacements and multiple files with the same inventory key remain
unresolved rather than being paired arbitrarily.

Release totals decompose into matched wheel changes, additions, removals and an
unresolved subtotal. These reconcile to the exact total difference. Unknown sizes
remain unknown. Invalid wheel names and mismatched distributions remain inspectable
but cannot be assigned trustworthy analytical release/series identities. Legacy
unorderable release names remain in the catalog rather than being lexically sorted
into the PEP 440 history.

Wheel History owns collection, selection, history and rendering. Wheel inspection
belongs to the released Build Anatomy CLI. The optional `analysis` environment
pins version 0.3.0; it does not import the sibling development checkout. The
metadata-only workflow needs neither that environment nor wheel downloads.

The chart permits any subset of platforms, including all or none. The
“All current platforms” toggle affects only platforms in the latest stable
release; historical selections remain independent. One selected
platform supplies the detail cards, ranked changes and HTML values table;
legend entries and chart points select that platform. The
inclusive version range applies to charts, summaries and changes; the full file
inventory remains searchable independently. Axis bounds include every eligible
wheel size on all platforms within that range, then round outward to readable
ticks. They are independent of platform checkboxes. Constant and missing data
have defined nonzero spans, and unknown sizes are never plotted as zero.

Coverage uses platform identity without runtime or GIL mode. A `t` suffix in the
Python tag column is derived from the wheel's free-threaded ABI tag, so those
builds remain visible within the combined platform row. The overview is anchored
to the latest stable release, independent of chart filters. A separate table
lists platforms absent from that release using their most recent stable,
non-yanked wheel set; counts and Python tags describe that last release, not all
historical files combined. Prerelease-only platforms are not labeled current.


Within-release variation is computed separately from the representative trend.
For each release and platform series, consider every eligible distinct wheel,
including Python versions, threading modes and build tags. Draw a range only
when at least two sizes are known and `maximum * 100 > minimum * 105`.
Compare exact byte counts before rounding; a spread of exactly 5% is unflagged.
The range shows observed file sizes, not uncertainty or a cause of growth.
Unknown sizes are excluded from extrema and shown as incomplete coverage;
zero-byte files remain zero, and a positive maximum with a zero minimum is
flagged without calculating a percentage. A representative with unknown size
has no dot, but other files may still establish a range.

Selecting a release exposes a size-ordered wheel table. The chart and summary
cards continue to use the established representative policy, while the range
provides context. Yank filtering affects both selection and extrema. Each wheel
counts once regardless of how many compatibility tags it advertises. Static
HTML provides ranges and the latest selected series' wheel table without JavaScript.


## Wheel content evidence

`plan` selects the two latest stable releases in PEP 440 order and the same
three default platform families as the chart. Each endpoint follows the existing
representative policy, including the oldest available CPython and replacement
build preference. Plans contain the exact file facts used for selection. The
collector recomputes selection against the current catalog before downloading;
a changed pair requires a new plan. Unavailable platforms and missing size/hash
metadata remain explicit. File and byte budgets count new downloads per project,
reserve complete pairs and do not charge cache hits. Defaults are six files and
500 MB per project. There is no automatic historical backfill.

Downloads allow only HTTPS on `files.pythonhosted.org`, including every redirect.
Transfers are streamed into temporary files, bounded by the advertised size and
verified against SHA-256. Build Anatomy 0.3.0 runs as a subprocess with a timeout;
on POSIX systems it also has address-space, CPU-time and output-file limits.
Neither wheel code nor native libraries are executed. Original wheel basenames
are preserved for inspection, and temporary wheels are removed even on failure.

Snapshots are schema- and producer-version checked, matched to catalog identity,
size and digest, and their member totals reconciled. The installed analyzer also
validates complete snapshots when comparing. Content cache identity combines
filename, archive digest and producer version; identical archives under distinct
filenames cannot inherit the wrong identity. The index distinguishes failed and
complete inspections. Unselected and unavailable pairs are derived from the
current selection, never represented as zero-sized content.

Canonical snapshots are compressed with deterministic gzip and addressed by their
uncompressed JSON digest. The contents index is switched atomically after its
object exists. For this bounded registry, these small inventories are retained
on `wheel-data` alongside catalog state, avoiding a separate storage service.
Publication validates referenced objects and omits unreferenced files. Original
wheel archives, comparison JSON (which repeats both inventories), and generated
HTML are not committed. Git history retains older index states; the latest index
also keeps previously collected snapshots for cache reuse.

Offline rendering calls the pinned CLI on decompressed snapshots. Its comparison
JSON is projected into category summaries and discarded; the self-contained HTML
is published as a relative link. Category deltas plus ZIP overhead must reconcile
to the full archive delta, which must also equal the PyPI byte difference.
Unpacked totals are checked separately. ZIP overhead contributes only to compressed
size. Categories are disjoint; directory and per-file views in the full report
are alternative breakdowns, not additional bytes. Hashed library renames can
appear as added/removed files; no causal explanation is inferred from filenames.

Links from chart points and ranked changes require the exact pair of filenames
and archive hashes, in addition to the platform and versions. Changing yank filters
or representative files therefore cannot silently reuse the wrong comparison.
The static comparison section remains anchored to the latest pair, independent
of the chart's selected history window. Only small summaries enter the history
page; full member inventories live in separate comparison reports.
