import pytest

from wheel_history.metrics import release_delta, release_files, release_summary
from wheel_history.models import parse_index
from wheel_history.registry import Project
from wheel_history.series import (
    Series,
    all_series,
    compare_points,
    default_plot_series,
    default_series,
    files_from,
    legacy_series_aliases,
    release_versions,
    timeline,
)

from .fixtures import file, index

A = "cp311-cp311-manylinux2014_x86_64.manylinux_2_17_x86_64"
B = "cp311-cp311-manylinux_2_17_aarch64"


def catalog(files, versions):
    wheels, versions, _ = parse_index(index(files, versions), "demo")
    return dict(project="demo", files=[w.to_dict() for w in wheels], versions=versions)


def test_shrinking_wheels_and_expanding_coverage_reconcile():
    c = catalog(
        [file("1.0", A, size=100), file("1.1", A, size=90), file("1.1", B, size=80)],
        ["1.0", "1.1"],
    )
    wheels = files_from(c)
    before, after = [release_files(wheels, v) for v in ["1.0", "1.1"]]
    result = release_delta(before, after)
    assert result["change"] == 70
    assert result["contributions"] == dict(
        matched=-10, added=80, removed=0, unresolved=0
    )
    assert release_summary(wheels, "1.1")["count"] == 2  # dual tag is one file
    s, reason = default_series(c, Project("demo", "Demo", "demo"))
    assert s.preferred and "oldest available CPython" in reason
    rows = timeline(c, s)
    assert rows[-1]["change"] == dict(bytes=-10, percent=-10)


def test_gaps_pre_releases_post_releases_and_yanks():
    c = catalog(
        [
            file("1.0"),
            file("1.1rc1"),
            file("1.2", size=80),
            file("1.2.post1", size=70),
            file("1.3", yanked=""),
            file("1.10", size=60),
            file("1.9", size=65),
        ],
        ["1.0", "1.1", "1.1rc1", "1.2", "1.2.post1", "1.3", "1.9", "1.10", "garbage"],
    )
    assert release_versions(c) == ["1.0", "1.1", "1.2", "1.2.post1", "1.9", "1.10"]
    assert "1.3" in release_versions(c, yanked=True)
    assert "1.1rc1" in release_versions(c, prereleases=True)
    s = Series(files_from(c)[0].tags)
    rows = timeline(c, s)
    assert rows[1]["state"] == "missing"
    assert rows[2]["change"]["bytes"] is None
    assert rows[3]["change"]["bytes"] == -10
    assert compare_points(rows, "1.0", "1.2")["warning"]
    assert compare_points(rows, "1.0", "1.2")["change"]["bytes"] == -20


def test_replacement_builds_are_selected_numerically_without_breaking_history():
    c = catalog(
        [
            file("1.0"),
            file("1.1"),
            file("1.1", build="2", size=120),
            file("1.1", build="10", size=130),
            file("1.2", size=140),
        ],
        ["1.0", "1.1", "1.2"],
    )
    wheels = files_from(c)
    s = Series(wheels[0].tags)
    rows = timeline(c, s)
    assert rows[1]["wheel"]["build"] == "10"
    assert [r["change"]["bytes"] for r in rows] == [None, 30, 10]
    assert compare_points(rows, "1.0", "1.1")["change"]["bytes"] == 30
    # The series picks one replacement, but release volume still counts all files.
    parts = release_delta(release_files(wheels, "1.0"), release_files(wheels, "1.1"))
    assert parts["contributions"]["unresolved"] == 250
    assert parts["contributions"]["added"] == 0


def test_platform_families_ignore_python_and_policy_versions():
    tags = [
        A,
        "cp312-cp312-manylinux_2_28_x86_64",
        "cp313-cp313-manylinux_2_35_x86_64",
        "cp313-cp313t-manylinux_2_28_x86_64",
        "cp39-abi3-manylinux_2_17_x86_64",
        "pp39-pypy39_pp73-manylinux_2_17_x86_64",
        "py3-none-any",
        "cp311-cp311-macosx_11_0_universal2",
        "cp311-cp311-musllinux_1_2_x86_64",
        "cp311-cp311-win_arm64",
    ]
    c = catalog([file("1.0", t) for t in tags], ["1.0"])
    series = all_series(files_from(c))
    assert len(series) == len({s.id for s in series}) == 6
    regular = next(s for s in series if s.preferred)
    assert {t.split("-")[0] for t in regular.tags} == {
        "cp311",
        "cp312",
        "cp313",
        "cp39",
    }
    assert next(s for s in series if "universal2" in s.label).fields["arch"] == [
        "universal2"
    ]
    assert next(s for s in series if "musllinux" in s.label).fields["libc"] == [
        "musllinux"
    ]
    assert "cp313-cp313t-manylinux_2_28_x86_64" in regular.tags
    assert len(files_from(c)) == 10  # grouping never merges the file inventory


@pytest.mark.parametrize(
    "a,b",
    [
        ("cp39-cp39-manylinux2014_x86_64", "cp314-cp314-manylinux_2_28_x86_64"),
        ("cp313-cp313-manylinux_2_28_x86_64", "cp314-cp314t-manylinux_2_35_x86_64"),
        ("cp39-cp39-macosx_10_9_x86_64", "cp314-cp314-macosx_14_0_x86_64"),
        ("cp39-cp39-macosx_10_6_intel", "cp314-cp314-macosx_14_0_x86_64"),
        ("cp39-cp39-musllinux_1_1_aarch64", "cp314-cp314-musllinux_1_2_aarch64"),
        ("cp39-cp39-win_arm64", "cp314-cp314-win_arm64"),
    ],
)
def test_family_identity_is_stable_when_compatibility_tags_change(a, b):
    old, new = Series((a,)), Series((b,))
    assert old == new and old.id == new.id
    assert Series(tuple(sorted((a, b)))) == old


def test_platform_and_runtime_boundaries():
    tags = [
        "cp313-cp313-manylinux_2_28_x86_64",
        "cp313-cp313-manylinux_2_28_aarch64",
        "cp313-cp313-musllinux_1_2_x86_64",
        "cp313-cp313t-manylinux_2_28_x86_64",
        "cp313-cp313-macosx_14_0_x86_64",
        "cp313-cp313-macosx_14_0_universal2",
        "cp313-cp313-win_amd64",
        "pp39-pypy39_pp73-manylinux_2_28_x86_64",
        "cp313-cp313-unknown_a",
        "cp313-cp313-unknown_b",
    ]
    assert len({Series((t,)) for t in tags}) == len(tags) - 1


def test_oldest_representative_continues_across_python_and_policy_changes():
    oldest = "cp39-cp39-manylinux2014_x86_64"
    middle = "cp310-cp310-manylinux_2_17_x86_64"
    newest = "cp312-cp312-manylinux_2_28_x86_64"
    c = catalog(
        [
            file("1.0", oldest, size=100),
            file("1.0", middle, size=40),
            file("1.1", oldest, size=110),
            file("1.1", newest, size=200),
            file("1.2", newest, size=90),
        ],
        ["1.0", "1.1", "1.2"],
    )
    default, _ = default_series(c, Project("demo", "Demo", "demo"))
    override, _ = default_series(c, Project("demo", "Demo", "demo", (newest,)))
    assert default == override
    rows = timeline(c, default)
    assert [r["state"] for r in rows] == ["present"] * 3
    assert [r["wheel"]["size"] for r in rows] == [100, 110, 90]
    assert [r["change"]["bytes"] for r in rows] == [None, 10, -20]
    assert [r["equivalent_files"] for r in rows] == [2, 2, 1]
    with pytest.raises(ValueError, match="not found"):
        default_series(c, Project("demo", "Demo", "demo", ("py2-none-any",)))


def test_inventory_changes_keep_python_files_but_ignore_policy_versions():
    c = catalog(
        [
            file("1.0", "cp39-cp39-manylinux2014_x86_64", size=100),
            file("1.1", "cp39-cp39-manylinux_2_28_x86_64", size=90),
            file("1.1", "cp310-cp310-manylinux_2_28_x86_64", size=80),
        ],
        ["1.0", "1.1"],
    )
    wheels = files_from(c)
    parts = release_delta(release_files(wheels, "1.0"), release_files(wheels, "1.1"))
    assert parts["contributions"] == dict(
        matched=-10, added=80, removed=0, unresolved=0
    )
    assert parts["change"] == 70
    assert len(all_series(wheels)) == 1


def test_unknown_sizes_and_equivalent_version_spellings():
    data = index(
        [file("1.0.0", size=None), file("1.1", size=200)], ["1.0", "1.0.0", "1.1"]
    )
    data["meta"]["api-version"] = "1.0"
    files, versions, _ = parse_index(data, "demo")
    c = dict(project="demo", files=[w.to_dict() for w in files], versions=versions)
    assert len(release_versions(c)) == 2
    assert release_summary(files, "1.0")["bytes"] is None
    assert release_summary(files, "1.0")["count"] == 1
    assert (
        release_delta(release_files(files, "1.0"), release_files(files, "1.1"))[
            "change"
        ]
        is None
    )


def test_release_upload_date_orders_optional_fractional_seconds():
    from wheel_history.metrics import release_summary
    from wheel_history.models import parse_index

    from .fixtures import file, index

    wheels, _, _ = parse_index(
        index(
            [
                file(uploaded="2026-01-01T00:00:00.123Z"),
                file(tags="cp311-cp311-win_amd64", uploaded="2026-01-01T00:00:00Z"),
            ]
        ),
        "demo",
    )
    assert (
        release_summary(wheels, "1.0")["first_wheel_upload"] == "2026-01-01T00:00:00Z"
    )


def test_merged_threading_series_choose_oldest_python_then_regular_build():
    c = catalog(
        [
            file("1.0", "cp313-cp313-manylinux_2_28_x86_64", size=100),
            file("1.0", "cp313-cp313t-manylinux_2_28_x86_64", size=900),
            file("1.1", "cp314-cp314-manylinux_2_28_x86_64", size=120),
            file("1.1", "cp313-cp313t-manylinux_2_28_x86_64", size=110),
        ],
        ["1.0", "1.1"],
    )
    wheels = files_from(c)
    series = all_series(wheels)
    assert len(series) == 1
    assert [r["wheel"]["size"] for r in timeline(c, series[0])] == [100, 110]
    aliases = legacy_series_aliases(wheels)
    assert len(aliases) == 2  # Old regular and free-threaded bookmarks converge.
    assert set(aliases.values()) == {series[0].id}
    assert release_summary(wheels, "1.0")["bytes"] == 1000


def test_default_plots_choose_one_current_platform_per_os():
    current = [
        Series((tag,))
        for tag in [
            "cp314-cp314-manylinux_2_28_x86_64",
            "cp314-cp314-musllinux_1_2_x86_64",
            "cp314-cp314-manylinux_2_28_aarch64",
            "cp314-cp314-win_amd64",
            "cp314-cp314-macosx_14_0_arm64",
            "cp314-cp314-macosx_14_0_x86_64",
        ]
    ]
    assert default_plot_series(current, current[0]) == [
        current[0],
        current[3],
        current[4],
    ]
    assert default_plot_series([current[1]], current[1]) == [current[1]]
    assert default_plot_series([], current[2]) == [current[2]]
    assert default_plot_series([], None) == []


def test_legacy_macos_intel_wheels_share_x86_64_history_and_coverage():
    from wheel_history.coverage import platform_choices, platform_coverage

    c = catalog(
        [
            file("1.0", "cp39-cp39-macosx_10_6_intel", size=100),
            file("1.1", "cp39-cp39-macosx_10_6_intel.macosx_10_9_x86_64", size=110),
            file("1.2", "cp39-cp39-macosx_10_9_x86_64", size=120),
        ],
        ["1.0", "1.1", "1.2"],
    )
    wheels = files_from(c)
    series = all_series(wheels)
    assert len(series) == 1
    assert series[0].label == "macOS x86-64 · CPython"
    rows = timeline(c, series[0])
    assert [r["wheel"]["size"] for r in rows] == [100, 110, 120]
    assert "intel" in rows[0]["wheel"]["filename"]
    coverage = platform_coverage(wheels, "1.2")
    assert [r["platform"] for r in coverage["current"]] == ["macOS x86-64"]
    assert coverage["historical"] == []
    assert platform_choices(wheels, "1.2")["historical"] == []
    # IDs from the previously separate intel and intel+x86-64 series.
    aliases = legacy_series_aliases(wheels)
    assert aliases["0ca3afcce19a0f5ab88f"] == series[0].id
    assert aliases["09a187165f8478984edd"] == series[0].id
