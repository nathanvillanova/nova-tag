"""CLI commands for inspecting and installing runtime dependencies."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import override

from rich.console import Console
from rich.table import Table

from novatag.cli_options import CliOptions
from novatag.command_result import CommandResult
from novatag.commands.command import Command
from novatag.commands.common_cli_parser_arguments import add_verbose_argument
from novatag.store.dependencies import (
    DependencyStatus,
    check_all,
    install_ffmpeg_windows,
)


class DependenciesCommand(Command):
    @staticmethod
    @override
    def setup_cli_parser(subparsers):
        parser = subparsers.add_parser(
            "dependencies",
            help="check or install Nova Tagger dependencies",
            description="Inspect required programs and Python packages.",
        )
        add_verbose_argument(parser)
        actions = parser.add_subparsers(dest="dependency_action", required=True)
        check_parser = actions.add_parser(
            "check", help="check all registered dependencies"
        )
        check_parser.set_defaults(func=DependenciesCommand.execute)
        install_parser = actions.add_parser(
            "install", help="install a managed dependency"
        )
        install_parser.add_argument("dependency", choices=["ffmpeg"])
        install_parser.set_defaults(func=DependenciesCommand.execute)

    @staticmethod
    @override
    def execute(files: Iterable[Path], options: CliOptions) -> CommandResult:
        del files
        console = Console()
        if options.dependency_action == "install":
            try:
                location = install_ffmpeg_windows()
            except (RuntimeError, OSError, ValueError) as exc:
                console.print(f"[yellow]{exc}[/yellow]")
                return CommandResult.FAIL
            console.print(f"[green]FFmpeg installed and verified:[/green] {location}")
        results = check_all()
        table = Table(title="Nova Tagger dependencies")
        table.add_column("Dependency")
        table.add_column("Purpose")
        table.add_column("Status")
        table.add_column("Version")
        table.add_column("Location / details")
        for item in results:
            color = "green" if item.status is DependencyStatus.AVAILABLE else "yellow"
            table.add_row(
                item.spec.name,
                item.spec.required_for,
                f"[{color}]{item.status.value}[/{color}]",
                item.version or "—",
                item.location or item.message,
            )
        console.print(table)
        required_missing = [
            item
            for item in results
            if item.spec.key in {"mutagen", "rich"}
            and item.status is not DependencyStatus.AVAILABLE
        ]
        return CommandResult.FAIL if required_missing else CommandResult.SUCCESS
