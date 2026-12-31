# Data and comparison policy

`pypi.py` is the only network boundary. `sync` requests the Simple JSON project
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

A strict series is one exact set of expanded compatibility tags within a project.
Build tags remain a separate dimension. Dual-platform tags do not double a file's
bytes or count. The default favors regular CPython manylinux x86_64 series in the
latest stable release, maximizing consecutive unambiguous trailing coverage.
Ties use total unambiguous coverage and sorted tags. `default_tags` in a registry
entry can override the exact expanded set. A fallback is explicitly labeled.

Series tables use PEP 440 release order. Missing releases break comparisons;
multiple builds require a choice. We never splice successive Python versions
into a line labeled as one wheel. Optional comparisons across intervening releases
are explicitly qualified. Yanked files and prereleases are opt-in for series,
but release totals always count all distinct listed wheels for that release.
A build-tag replacement is unresolved accounting, not newly added platform support.

Release totals decompose into matched wheel changes, additions, removals and an
unresolved subtotal. These reconcile to the exact total difference. Unknown sizes
remain unknown. Invalid wheel names and mismatched distributions remain inspectable
but cannot be assigned trustworthy analytical release/series identities. Legacy
unorderable release names remain in the catalog rather than being lexically sorted
into the PEP 440 history.

The tracker owns collection, selection, history and rendering. Wheel inspection
belongs to the released Build Anatomy CLI. The optional `analysis` environment
pins version 0.3.0; it does not import the sibling development checkout. The
metadata-only milestone needs neither that environment nor wheel downloads.
