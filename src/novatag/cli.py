import logging
import sys
from argparse import ArgumentParser
from collections.abc import Callable
from collections.abc import Iterable

from novatag.cli_options import CliOptions
from novatag.command_result import CommandResult
from novatag.commands import CommandFactory
from novatag.errors import novatagError
from novatag.exit_code import ExitCode
from novatag.file_handling import collect_files
from novatag.file_types import AudioFileFactory
from novatag.logging import configure_logging


def create_parser(command_cli_parser_setup_fns: Iterable[Callable]):
    parser = ArgumentParser(
        description="%(prog)s - music files tagging using Apple Music/iTunes Store metadata.",
        epilog="`%(prog)s <command> -h` shows help for a specific command.",
    )
    command_subparsers = parser.add_subparsers(
        dest="command", title="commands", required=True
    )
    for parser_setup_fn in command_cli_parser_setup_fns:
        parser_setup_fn(command_subparsers)
    return parser


def parse_args(args: Iterable[str]) -> CliOptions:
    parser = create_parser(CommandFactory.get_cli_parser_setup_fns())
    return parser.parse_args(args, namespace=CliOptions())


def _to_exit_code(command_result: CommandResult) -> ExitCode:
    return {
        CommandResult.SUCCESS: ExitCode.OK,
        CommandResult.FAIL: ExitCode.ERROR,
        CommandResult.NEEDS_REVIEW: ExitCode.NEEDS_REVIEW,
    }.get(command_result, ExitCode.ERROR)


def cli() -> None:
    try:
        options: CliOptions = parse_args(sys.argv[1:])
        sys.exit(_to_exit_code(main(options)))
    except novatagError as e:
        print(e, file=sys.stderr)
        sys.exit(ExitCode.USAGE_ERROR)


def main(options: CliOptions) -> CommandResult:
    # TODO options set up in commands to commands
    configure_logging(_to_log_level(options.verbose_level))
    logging.info("CLI options: %s", options)

    if options.command == "dependencies":
        return options.func([], options)
    if options.command == "review":
        supported_extensions = [".mp3", ".m4a", ".flac"]
        if options.path.is_file():
            if options.path.suffix.casefold() not in supported_extensions:
                raise novatagError(
                    "The review command requires an album folder or an MP3, M4A or FLAC file."
                )
            files = [options.path]
        elif options.path.is_dir():
            files = [
                path
                for path in options.path.iterdir()
                if path.is_file() and path.suffix.casefold() in supported_extensions
            ]
        else:
            raise novatagError(
                "The review command requires an existing album folder or supported audio file."
            )
    else:
        supported_extensions = AudioFileFactory.get_supported_extensions()
        files = collect_files(options.path, supported_extensions)
    if not files:
        raise novatagError(
            f"No matching files found (supported extensions: {', '.join(supported_extensions)})."
        )
    logging.info("Input path: %s", options.path)

    return options.func(files, options)


def _to_log_level(verbose_level: int) -> int:
    return {
        1: logging.INFO,
        2: logging.DEBUG,  # TODO not used anymore
    }.get(verbose_level, logging.WARN)
