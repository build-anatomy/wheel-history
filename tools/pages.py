"""Retain validated catalogs on a data branch, independently of Pages artifacts."""

from __future__ import annotations

import argparse
import shutil
import subprocess
import tempfile
from pathlib import Path

from wheel_history.contents import Contents
from wheel_history.registry import load_registry
from wheel_history.storage import Store

BRANCH = "wheel-data"


def git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(root), *args], check=True, capture_output=True, text=True
    )


def checkout(root: Path, remote: str) -> None:
    git(root, "init", "--initial-branch", BRANCH)
    git(root, "remote", "add", "origin", remote)
    # Exit 2 means the branch does not exist yet. Authentication or transport
    # failures must stop the run, rather than silently erase observation history.
    result = subprocess.run(
        [
            "git",
            "-C",
            str(root),
            "ls-remote",
            "--exit-code",
            "origin",
            f"refs/heads/{BRANCH}",
        ],
        capture_output=True,
        text=True,
    )
    if result.returncode == 2:
        return
    result.check_returncode()
    git(root, "fetch", "--depth=1", "origin", f"refs/heads/{BRANCH}")
    git(root, "reset", "--hard", "FETCH_HEAD")


def snapshot(registry: Path, source: Path, destination: Path) -> None:
    """Copy only manifests and their current catalogs, validating before writing.

    Listing events are already in the current catalog. Older generations stay
    recoverable through Git history, without accumulating in each snapshot.
    Neither arbitrary artifact paths nor symlinks are promoted to the branch.
    """
    if any(p.is_symlink() for p in [source, *source.rglob("*")]):
        raise ValueError("State must not contain symlinks")
    files = {}
    for project in load_registry(registry):
        store = Store(source, project.name)
        manifest = store.manifest()
        if not manifest:
            continue
        catalog = store.load()  # Checks schema, project identity and SHA-256.
        paths = [store.path / "manifest.json"]
        if catalog is not None:
            paths.insert(
                0, store.path / "catalogs" / f"{manifest['catalog_sha256']}.json"
            )
        paths.extend(Contents(store).publication_files())
        for path in paths:
            files[path.relative_to(source)] = path.read_bytes()
    # Validate the entire input before replacing any existing state.
    if destination.exists():
        shutil.rmtree(destination)
    destination.mkdir(parents=True)
    for relative, payload in files.items():
        path = destination / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)


def restore(registry: Path, remote: str, state: Path) -> None:
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        checkout(root, remote)
        snapshot(registry, root / "state", state)


def publish(registry: Path, remote: str, state: Path) -> None:
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        checkout(root, remote)
        snapshot(registry, state, root / "state")
        git(root, "add", "state")
        if not git(root, "status", "--porcelain").stdout:
            return
        git(root, "config", "user.name", "github-actions[bot]")
        git(
            root,
            "config",
            "user.email",
            "41898282+github-actions[bot]@users.noreply.github.com",
        )
        git(root, "commit", "-m", "DATA: refresh PyPI wheel metadata")
        # Never force-push: a concurrent writer must fail instead of losing data.
        git(root, "push", "origin", f"HEAD:refs/heads/{BRANCH}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["restore", "snapshot", "publish"])
    parser.add_argument("--registry", type=Path, default=Path("projects.toml"))
    parser.add_argument("--state", type=Path, default=Path("state"))
    parser.add_argument("--remote")
    parser.add_argument("--output", type=Path, default=Path("publication"))
    args = parser.parse_args()
    if args.command == "snapshot":
        snapshot(args.registry, args.state, args.output)
        if not any(args.output.glob("*/catalogs/*.json")):
            raise ValueError("No valid catalogs available for publication")
    else:
        if not args.remote:
            parser.error("--remote is required for restore and publish")
        operation = restore if args.command == "restore" else publish
        operation(args.registry, args.remote, args.state)


if __name__ == "__main__":
    main()
