"""Within-release ranges describe distinct eligible wheels, not uncertainty."""

import pytest

from wheel_history.models import parse_index
from wheel_history.series import Series, files_from, size_spread, timeline

from .fixtures import file, index


def catalog(files):
    data = index(files, ["1.0"])
    data["meta"]["api-version"] = "1.0"  # This API may omit file sizes.
    wheels, versions, _ = parse_index(data, "demo")
    return dict(project="demo", files=[w.to_dict() for w in wheels], versions=versions)


@pytest.mark.parametrize(
    "sizes, flagged",
    [
        ([], False),
        ([None], False),
        ([0], False),
        ([0, 0], False),
        ([0, 10], True),
        ([100], False),
        ([100, 100], False),
        ([100, 105], False),
        ([100, 106], True),
        ([10_000_000, 10_500_001], True),
        ([None, 100, 106], True),
        ([None, 100], False),
    ],
)
def test_spread_threshold_and_unknown_sizes(sizes, flagged):
    wheels = (
        files_from(catalog([file(build=str(i), size=s) for i, s in enumerate(sizes)]))
        if sizes
        else []
    )
    spread = size_spread(wheels)
    known = [s for s in sizes if s is not None]
    assert spread["flagged"] is flagged
    assert spread["minimum"] == min(known, default=None)
    assert spread["maximum"] == max(known, default=None)
    assert spread["known"] == len(known)
    assert spread["count"] == len(sizes)


def test_range_includes_python_abi_and_build_variants_but_respects_filters():
    a = "cp311-cp311-macosx_11_0_arm64"
    c = catalog(
        [
            file(tags=a, size=100),
            file(tags=a, build="1", size=110),
            file(tags="cp312-cp312-macosx_14_0_arm64", size=60),
            file(tags="cp313-cp313t-macosx_14_0_arm64.macosx_15_0_arm64", size=65),
            file(tags="cp314-cp314-macosx_14_0_arm64", size=500, yanked=""),
            file(tags="cp311-cp311-win_amd64", size=2000),
            file("0.9", tags=a, size=3000),
        ]
    )
    row = next(r for r in timeline(c, Series((a,))) if r["version"] == "1.0")
    assert row["wheel"]["build"] == "1"
    assert row["spread"]["count"] == 4  # Compressed platform tags count once.
    assert (row["spread"]["minimum"], row["spread"]["maximum"]) == (60, 110)
    included = next(
        r for r in timeline(c, Series((a,)), yanked=True) if r["version"] == "1.0"
    )["spread"]
    assert included["maximum"] == 500 and included["count"] == 5


def test_static_chart_can_show_a_range_without_a_representative_size():
    from wheel_history.render import chart

    spread = size_spread(
        files_from(
            catalog(
                [
                    file(size=None),
                    file(build="1", size=5_000_000),
                    file(build="2", size=10_000_000),
                ]
            )
        )
    )
    svg = chart([dict(version="1.0", size=None, spread=spread)])
    assert 'class="wheel-range"' in svg
    assert "5.0–10.0 MB" in svg
    assert "<circle" not in svg
