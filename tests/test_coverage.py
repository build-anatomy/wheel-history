from wheel_history.coverage import platform_coverage
from wheel_history.models import parse_index
from wheel_history.series import all_series

from .fixtures import file, index


def test_coverage_merges_threading_variants_but_chart_series_do_not():
    files = [
        file(
            "2.0", f"cp{version}-cp{version}-manylinux2014_x86_64.manylinux_2_17_x86_64"
        )
        for version in (312, 313, 314, 315)
    ] + [
        file("2.0", f"cp{version}-cp{version}t-manylinux_2_28_x86_64")
        for version in (314, 315)
    ]
    files += [file("1.9", "cp39-cp39-win32"), file("1.10", "cp310-cp310-win32")]
    wheels, _, _ = parse_index(index(files), "demo")
    result = platform_coverage(wheels, "2.0")
    assert result["current"] == [
        dict(
            platform="Linux x86-64 · manylinux",
            version="2.0",
            count=6,
            interpreters=["cp312", "cp313", "cp314", "cp315", "cp314t", "cp315t"],
        )
    ]
    assert result["historical"] == [
        dict(
            platform="Windows x86",
            version="1.10",
            count=1,
            interpreters=["cp310"],
        )
    ]
    # Grouping is a coverage presentation decision, not a change to size-series
    # identity. Dual-platform tags also must not double file counts.
    assert len(all_series(wheels)) == 3


def test_current_platforms_follow_non_yanked_stable_release_evidence():
    wheels, _, _ = parse_index(
        index(
            [
                file("1.0", "cp39-cp39-win32"),
                file("2.0", "cp312-cp312-win32", yanked="withdrawn"),
                file("2.0", "cp314-cp314t-manylinux_2_28_aarch64"),
                file("2.1rc1", "cp314-cp314-win_amd64"),
            ]
        ),
        "demo",
    )
    result = platform_coverage(wheels, "2.0")
    assert [r["platform"] for r in result["current"]] == ["Linux ARM64 · manylinux"]
    assert result["current"][0]["interpreters"] == ["cp314t"]
    assert [r["version"] for r in result["historical"]] == ["1.0"]
    assert platform_coverage(wheels, None) == dict(
        latest=None, current=[], historical=[]
    )


def test_plot_choices_sort_os_and_cpu_with_current_series_first():
    from wheel_history.coverage import platform_choices

    wheels, _, _ = parse_index(
        index(
            [
                file("2.0", "cp314-cp314-win_amd64"),
                file("2.0", "cp314-cp314-manylinux_2_28_x86_64"),
                file("2.0", "cp314-cp314t-manylinux_2_28_aarch64"),
                file("2.0", "cp314-cp314-macosx_14_0_arm64"),
                file("2.0", "cp314-cp314-manylinux_2_28_aarch64"),
                file("1.9", "cp313-cp313-manylinux_2_28_ppc64le"),
                # Threading variants have independent availability, even on
                # an OS/CPU that is still supported by regular CPython wheels.
                file("1.9", "cp314-cp314t-win_amd64"),
                file("2.0", "cp314-cp314t-win_amd64", yanked="withdrawn"),
                file("2.1rc1", "cp314-cp314-macosx_14_0_x86_64"),
            ],
            ["1.9", "2.0", "2.1rc1"],
        ),
        "demo",
    )
    choices = platform_choices(wheels, "2.0")
    assert [g["name"] for g in choices["current"]] == ["Linux", "macOS", "Windows"]
    assert [s.label for s in choices["current"][0]["series"]] == [
        "Linux ARM64 · manylinux · CPython (GIL enabled)",
        "Linux ARM64 · manylinux · CPython (free-threaded)",
        "Linux x86-64 · manylinux · CPython (GIL enabled)",
    ]
    assert [s.label for g in choices["historical"] for s in g["series"]] == [
        "Linux ppc64le · manylinux · CPython (GIL enabled)",
        "macOS x86-64 · CPython (GIL enabled)",
        "Windows x86-64 · CPython (free-threaded)",
    ]
    assert platform_choices(wheels, None)["current"] == []
