# Wheel tracker

Follow the size of one comparable PyPI wheel across releases, and distinguish
growth within a wheel from changes to a project's platform coverage.

```sh
pixi run tracker sync --all
pixi run tracker render --offline --output site
python -m http.server --directory site 8000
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

