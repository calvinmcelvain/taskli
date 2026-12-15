"""Rendering of a command result as the `after_change` mode asks."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..commands.result import CommandResult
    from ..models.config import AfterChange, Config
    from ..models.lists import TaskliList


def _print_list(task_list: "TaskliList", config: "Config") -> None:
    from .. import render

    render.render_items(
        task_list.display_name(config.sublist_delimiter),
        task_list.items,
        task_list.color,
    )

    return None


def emit(
    result: "CommandResult", config: "Config", mode: "AfterChange"
) -> None:
    from .. import render

    if mode != "quiet":
        for change in result.changes:
            render.render_change(
                action=change.action,
                item_id=change.item_id,
                text=change.text,
                list_name=change.list_name,
            )
        for message in result.messages:
            render.render_message(message)

    for warning in result.warnings:
        render.render_warning(warning)

    if mode == "list":
        if result.item_view is not None:
            _print_list(result.item_view, config)
        if result.tree_view is not None:
            render.render_list_tree(result.tree_view, config.sublist_delimiter)

    return None


def after_change(config: "Config") -> "AfterChange":
    return config.after_change


def after_bring_back(config: "Config") -> "AfterChange":
    # for --restore and --undo: the replayed view would prune a done item
    # that was just brought back.
    if config.after_change == "last-view" and config.auto_prune:
        return "line"

    return config.after_change
