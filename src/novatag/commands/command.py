from collections.abc import Iterable
from pathlib import Path
from typing import Protocol

from novatag.cli_options import CliOptions
from novatag.command_result import CommandResult


class Command(Protocol):
    @staticmethod
    def setup_cli_parser(subparsers): ...

    @staticmethod
    def execute(files: Iterable[Path], options: CliOptions) -> CommandResult: ...
