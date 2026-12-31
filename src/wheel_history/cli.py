"""Local collection and offline publishing commands."""

from __future__ import annotations

import json
from pathlib import Path

import click

from .pypi import sync
from .registry import load_registry
from .storage import Store


@click.group()
@click.option(
    "--registry",
    type=click.Path(path_type=Path),
    default="projects.toml",
    show_default=True,
)
@click.option(
    "--state-dir", type=click.Path(path_type=Path), default="state", show_default=True
)
@click.pass_context
def main(ctx: click.Context, registry: Path, state_dir: Path) -> None:
    """Track published wheel sizes without building or installing projects."""
    ctx.obj = (registry, state_dir)


@main.command("sync")
@click.option("--project")
@click.option("--all", "all_projects", is_flag=True)
@click.option(
    "--accept-removals",
    is_flag=True,
    help="Accept reviewed mass deletions in the index.",
)
@click.pass_context
def sync_command(
    ctx: click.Context, project: str | None, all_projects: bool, accept_removals: bool
) -> None:
    """Refresh project metadata. No wheels are downloaded."""
    registry, state_dir = ctx.obj
    if bool(project) == all_projects:
        raise click.UsageError("Choose exactly one of --project or --all")
    from packaging.utils import canonicalize_name

    projects = [
        p
        for p in load_registry(registry)
        if all_projects or p.name == canonicalize_name(project or "")
    ]
    if not projects:
        raise click.UsageError("Project is not in the registry")
    failed = False
    for p in projects:
        result = sync(Store(state_dir, p.name), accept_removals=accept_removals)
        click.echo(json.dumps(result, sort_keys=True))
        failed |= "error" in result
    if failed:
        raise click.ClickException(
            "Some refreshes failed; previous valid catalogs were retained"
        )


@main.command("render")
@click.option(
    "--offline",
    is_flag=True,
    required=True,
    help="Use saved catalogs only; no network access.",
)
@click.option(
    "--output", type=click.Path(path_type=Path), default="site", show_default=True
)
@click.option("--site-prefix", default="/", show_default=True)
@click.pass_context
def render_command(
    ctx: click.Context, offline: bool, output: Path, site_prefix: str
) -> None:
    """Render relocatable static history pages from saved metadata."""
    from .render import render

    registry, state_dir = ctx.obj
    try:
        result = render(
            load_registry(registry), state_dir, output, site_prefix=site_prefix
        )
    except (ValueError, OSError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
