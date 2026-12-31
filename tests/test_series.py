import pytest

from wheel_tracker.metrics import release_delta, release_files, release_summary
from wheel_tracker.models import parse_index
from wheel_tracker.registry import Project
from wheel_tracker.series import (
    Series,
    compare_points,
    default_series,
    files_from,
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
    assert s.preferred and "continuous" in reason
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


def test_build_ambiguity_is_never_silently_resolved():
    c = catalog(
        [file("1.0"), file("1.1"), file("1.1", build="1", size=120)], ["1.0", "1.1"]
    )
    s = Series(files_from(c)[0].tags)
    rows = timeline(c, s)
    assert rows[-1]["state"] == "ambiguous"
    assert rows[-1]["change"]["bytes"] is None
    assert timeline(c, s, build="")[-1]["change"]["bytes"] == 0
    parts = release_delta(
        release_files(files_from(c), "1.0"), release_files(files_from(c), "1.1")
    )
    assert parts["contributions"]["unresolved"] == 120
    assert parts["contributions"]["added"] == 0
    with pytest.raises(ValueError, match="unambiguous"):
        compare_points(rows, "1.0", "1.1")


def test_policy_floor_and_free_threading_are_separate():
    tags = [
        A,
        A.replace("manylinux2014_x86_64.manylinux_2_17", "manylinux_2_28"),
        "cp313-cp313-manylinux_2_28_x86_64",
        "cp313-cp313t-manylinux_2_28_x86_64",
        "cp39-abi3-manylinux_2_17_x86_64",
        "pp39-pypy39_pp73-manylinux_2_17_x86_64",
        "py3-none-any",
        "cp311-cp311-macosx_11_0_universal2",
        "cp311-cp311-musllinux_1_2_x86_64",
        "cp311-cp311-win_arm64",
    ]
    c = catalog([file("1.0", t) for t in tags], ["1.0"])
    from wheel_tracker.series import all_series

    series = all_series(files_from(c))
    assert len(series) == 10
    assert len({s.id for s in series}) == 10
    assert next(s for s in series if "universal2" in s.tags[0]).fields["arch"] == [
        "universal2"
    ]
    assert next(s for s in series if "musllinux" in s.tags[0]).fields["libc"] == [
        "musl"
    ]
    assert not next(s for s in series if "cp313t" in s.tags[0]).preferred
    assert len([s for s in series if len(s.tags) == 2]) == 1


def test_default_longest_tail_does_not_stitch_or_skip_gaps():
    newer = "cp312-cp312-manylinux_2_17_x86_64"
    c = catalog(
        [file("1.0"), file("1.1"), file("1.2"), file("1.1", newer), file("1.2", newer)],
        ["1.0", "1.1", "1.2"],
    )
    default, _ = default_series(c, Project("demo", "Demo", "demo"))
    assert "cp311" in default.tags[0]
    override, _ = default_series(c, Project("demo", "Demo", "demo", (newer,)))
    assert override.tags == (newer,)
    with pytest.raises(ValueError, match="not found"):
        default_series(c, Project("demo", "Demo", "demo", ("py2-none-any",)))
    # The latest release drops cp311, so it cannot remain the default.
    c = catalog([file("1.0"), file("1.1"), file("1.2", newer)], ["1.0", "1.1", "1.2"])
    assert default_series(c, Project("demo", "Demo", "demo"))[0].tags == (newer,)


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
    from wheel_tracker.metrics import release_summary
    from wheel_tracker.models import parse_index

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
