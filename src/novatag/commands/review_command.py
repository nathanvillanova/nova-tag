from collections.abc import Iterable
from pathlib import Path
from typing import override

from novatag.cli_options import CliOptions
from novatag.command_result import CommandResult
from novatag.commands.command import Command
from novatag.commands.common_cli_parser_arguments import add_path_argument
from novatag.commands.common_cli_parser_arguments import add_verbose_argument
from novatag.commands.review import review_album
from novatag.store.processing_state import ProcessingStateStore


class ReviewCommand(Command):
    @staticmethod
    @override
    def setup_cli_parser(subparsers):
        parser = subparsers.add_parser(
            "review",
            help="match an Apple/iTunes edition or individual recording",
            description=(
                "Inspect a local MP3/M4A/FLAC album or individual track and automatically select a high-confidence "
                "Apple/iTunes edition or recording. Ask for a manual choice only when evidence is ambiguous. "
                "Selected FLAC tracks are converted to ALAC; Apple metadata and artwork "
                "are applied, then files are renamed. Originals are deleted only after "
                "every conversion output validates."
            ),
        )
        parser.set_defaults(func=ReviewCommand.execute)
        add_verbose_argument(parser)
        add_path_argument(parser)
        parser.add_argument(
            "--country",
            default="us",
            help="iTunes storefront country code (default: us)",
        )
        parser.add_argument(
            "--non-interactive",
            action="store_true",
            help="Never prompt; return a review-needed exit code when the edition is ambiguous.",
        )
        parser.add_argument(
            "--limit",
            type=int,
            default=50,
            help="maximum album candidates to inspect (default: 50)",
        )

    @staticmethod
    @override
    def execute(files: Iterable[Path], options: CliOptions) -> CommandResult:
        del files  # The review command inspects the folder itself.
        if options.limit < 1 or options.limit > 50:
            raise ValueError("--limit must be between 1 and 50")
        return review_album(
            options.path,
            country=options.country,
            limit=options.limit,
            interactive=not options.non_interactive,
            state_store=ProcessingStateStore(),
        )[1]
