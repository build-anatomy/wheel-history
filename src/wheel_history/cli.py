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


@main.command("plan")
@click.option("--project")
@click.option("--all", "all_projects", is_flag=True)
@click.option(
    "--max-files",
    type=click.IntRange(min=0),
    default=6,
    show_default=True,
    help="Maximum new downloads per project.",
)
@click.option(
    "--max-bytes",
    type=click.IntRange(min=0),
    default=500_000_000,
    show_default=True,
    help="Maximum new download bytes per project.",
)
@click.option("--output", type=click.Path(path_type=Path), default="contents-plan.json")
@click.pass_context
def plan_command(ctx, project, all_projects, max_files, max_bytes, output):
    """Plan the default platforms across the two latest stable releases."""
    from packaging.utils import canonicalize_name

    from .contents import plan_project
    from .models import canonical_bytes
    from .storage import atomic_write

    registry, state_dir = ctx.obj
    if bool(project) == all_projects:
        raise click.UsageError("Choose exactly one of --project or --all")
    projects = [
        p
        for p in load_registry(registry)
        if all_projects or p.name == canonicalize_name(project or "")
    ]
    if not projects:
        raise click.UsageError("Project is not in the registry")
    plans = [
        plan_project(p, Store(state_dir, p.name), max_files, max_bytes)
        for p in projects
    ]
    atomic_write(output, canonical_bytes(dict(schema_version=1, projects=plans)))
    for plan in plans:
        click.echo(
            f"{plan['project']}: {len(plan['files'])} wheels "
            f"({sum(item['cached'] for item in plan['files'])} cached), "
            f"{plan['download_bytes'] / 1e6:.1f} MB to download"
        )
        for pair in plan["pairs"]:
            click.echo(
                f"  {pair['label']}: {pair['baseline']} → {pair['candidate']} · {pair['state']}"
            )
    click.echo(f"Plan saved to {output}")


@main.command("collect")
@click.option(
    "--plan", "plan_path", type=click.Path(exists=True, path_type=Path), required=True
)
@click.pass_context
def collect_command(ctx, plan_path):
    """Download planned wheels, inspect with Build Anatomy, then discard them."""
    import httpx

    from .contents import collect_project
    from .storage import read_json

    registry, state_dir = ctx.obj
    projects = {p.name: p for p in load_registry(registry)}
    document = read_json(plan_path)
    if document.get("schema_version") != 1:
        raise click.ClickException("Unsupported plan schema")
    failed = False
    try:
        with httpx.Client(
            timeout=60,
            headers={
                "User-Agent": "wheel-history/0.1 (build-anatomy)",
                "Accept-Encoding": "identity",
            },
        ) as client:
            for plan in document["projects"]:
                project = projects[plan["project"]]
                result = collect_project(
                    project, Store(state_dir, project.name), plan, client
                )
                click.echo(json.dumps(result, sort_keys=True))
                failed |= bool(result["failed"])
    except (ValueError, KeyError, OSError) as exc:
        raise click.ClickException(str(exc)) from exc
    if failed:
        raise click.ClickException(
            "Some wheel inspections failed; metadata and successful snapshots retained"
        )


if __name__ == "__main__":
    main()
