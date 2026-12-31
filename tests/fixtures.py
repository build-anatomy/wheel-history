"""Synthetic index files: tests never depend on live PyPI state."""


def file(
    version="1.0",
    tags="cp311-cp311-manylinux_2_17_x86_64",
    *,
    build="",
    size=100,
    name="demo",
    yanked=False,
    uploaded="2026-01-01T12:00:00Z",
):
    filename = f"{name}-{version}-" + (build + "-" if build else "") + tags + ".whl"
    row = dict(
        filename=filename,
        size=size,
        hashes={"sha256": "a" * 64},
        url="https://files.pythonhosted.org/packages/" + filename,
        yanked=yanked,
        **{"requires-python": ">=3.9"},
    )
    if uploaded is not None:
        row["upload-time"] = uploaded
    return row


def index(files=None, versions=None):
    files = [file()] if files is None else files
    return dict(
        name="demo",
        meta={"api-version": "1.4"},
        files=files,
        versions=versions if versions is not None else ["1.0"],
    )
