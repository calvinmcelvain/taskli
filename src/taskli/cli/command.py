"""The `Command` type, its flag and group types, and list-name helpers."""

from argparse import ArgumentParser, Namespace
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, NamedTuple

if TYPE_CHECKING:
    from ..commands.result import CommandResult
    from ..models.config import AfterChange, Config


class Flag(NamedTuple):
    names: tuple[str, ...]
    dest: str
    kwargs: dict[str, Any]
    completer: Callable[..., list[str]] | None = None
    filter_word: str | None = None


class Group(NamedTuple):
    title: str
    description: str
    # how the "multiple option groups" warning names the group.
    label: str


class Command(NamedTuple):
    # saved as the last view's "op"; matches registry modifier_ops.
    name: str
    # how errors name it, like "-a/--add".
    label: str
    group: Group
    run: Callable[[Namespace, "Config"], "CommandResult | None"]
    flags: tuple[Flag, ...] = ()
    modifiers: frozenset[str] = frozenset()
    check: Callable[[Namespace, ArgumentParser], None] | None = None
    # None: always "list".
    output: Callable[["Config"], "AfterChange"] | None = None
    # False: --agenda, which shows the same items.
    banner: bool = True
    # False: --migrate, whose config may not load.
    loads_config: bool = True
    # False: -d/-i/-u/-rm, which combine.
    exclusive: bool = True
    # COLOR: chosen by the --color modifier.
    selected_by: str | None = None
    # True: the default view, --agenda, and --find, which a saved view holds.
    saveable: bool = False

    def chosen(self, args: Namespace) -> bool:
        dests = [flag.dest for flag in self.flags]
        if self.selected_by:
            dests.append(self.selected_by)

        # not a truthiness check: a bare --agenda is "" and a bare --config
        # is [].
        return any(getattr(args, dest) not in (None, False) for dest in dests)


LIST_GROUP = Group(
    "List management",
    "Add, remove, view, prune, or change the color for the given LIST.",
    "list management",
)
ITEM_GROUP = Group(
    "Item actions",
    "Add, remove, edit, or mark item(s) done/in-progress/undone. An ID"
    " is looked up in every list, or only in LIST when it is given.",
    "item action",
)
CONFIG_GROUP = Group(
    "Configuration management",
    "View or edit Taskli configs.",
    "config",
)
SAVED_VIEWS_GROUP = Group(
    "Saved views",
    "Save, run, remove, or list named view flags.",
    "saved view",
)


def dotted_name(name: str, config: "Config") -> str:
    return name.replace(config.sublist_delimiter, ".")


def list_name(args: Namespace, config: "Config") -> str:
    name: str = args.list or config.default_list

    return dotted_name(name, config)
