"""Exercise durable publication against a local Git remote, without credentials."""

import subprocess

import pytest

from tools.pages import git, publish, restore, snapshot
from wheel_history.storage import Store

from .test_render import fixture_site


def registry(tmp_path):
    path = tmp_path / "projects.toml"
    path.write_text(
        '[[projects]]\nname = "demo"\ndisplay_name = "Demo"\nslug = "demo"\n'
    )
    return path


def test_data_branch_round_trip_and_failed_refresh(tmp_path):
    config = registry(tmp_path)
    remote = tmp_path / "remote.git"
    remote.mkdir()
    git(remote, "init", "--bare")
    restored = tmp_path / "restored"
    restore(config, str(remote), restored)
    assert list(restored.iterdir()) == []

    state, _, _ = fixture_site(tmp_path)
    store = Store(state, "demo")
    expected = store.load()
    # Unreferenced generations and arbitrary files are not publication inputs.
    (store.path / "catalogs" / "obsolete.json").write_text("invalid")
    (state / "unexpected.txt").write_text("ignored")
    publish(config, str(remote), state)
    first = git(remote, "rev-parse", "refs/heads/wheel-data").stdout
    publish(config, str(remote), state)
    assert git(remote, "rev-parse", "refs/heads/wheel-data").stdout == first
    restore(config, str(remote), restored)
    assert Store(restored, "demo").load() == expected
    assert len(list(restored.rglob("*.json"))) == 2

    store.status("2026-12-31T13:00:00Z", "PyPI unavailable")
    publish(config, str(remote), state)
    restore(config, str(remote), restored)
    assert Store(restored, "demo").load() == expected
    assert Store(restored, "demo").manifest()["error"] == "PyPI unavailable"
    assert git(remote, "branch", "--list").stdout.strip() == "wheel-data"


def test_corrupt_state_cannot_replace_a_publication(tmp_path):
    config = registry(tmp_path)
    state, _, _ = fixture_site(tmp_path)
    output = tmp_path / "publication"
    snapshot(config, state, output)
    previous = Store(output, "demo").load()
    catalog = next((state / "demo/catalogs").iterdir())
    catalog.write_text("corrupt")
    with pytest.raises(ValueError, match="digest mismatch"):
        snapshot(config, state, output)
    assert Store(output, "demo").load() == previous
    catalog.unlink()
    catalog.symlink_to(tmp_path / "outside")
    with pytest.raises(ValueError, match="symlinks"):
        snapshot(config, state, output)


def test_failed_restore_does_not_discard_local_state(tmp_path):
    config = registry(tmp_path)
    state, _, _ = fixture_site(tmp_path)
    previous = Store(state, "demo").load()
    with pytest.raises(subprocess.CalledProcessError):
        restore(config, str(tmp_path / "missing-remote.git"), state)
    assert Store(state, "demo").load() == previous
