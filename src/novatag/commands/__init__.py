from novatag.commands.command import Command
from novatag.commands.dependencies_command import DependenciesCommand
from novatag.package_utils import load_entry_point_modules

__all__ = ["CommandFactory"]


commands: dict[str, Command] = load_entry_point_modules(group="novatag.commands")

# Source checkouts and test environments may not have installed package
# entry-point metadata. Keep the built-in commands available in that case.
if not commands:
    from novatag.commands.list import ListCommand
    from novatag.commands.tag import TagCommand
    from novatag.commands.review_command import ReviewCommand

    commands = {"list": ListCommand, "tag": TagCommand, "review": ReviewCommand}


class CommandFactory:
    @classmethod
    def get_cli_parser_setup_fns(cls):
        return [command.setup_cli_parser for command in commands.values()]


# Keep Nova Tagger's built-in management command available in source checkouts
# and environments where only a subset of entry points has been installed.
commands.setdefault("dependencies", DependenciesCommand)
