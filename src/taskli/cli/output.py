"""Rendering of a command result as the `after_change` mode asks."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..commands.result import CommandResult
    from ..models.config import AfterChange, Config
    from ..models.lists import TaskliList


def _print_list(task_list: "TaskliList", config: "Config") -> None:
    from ._render.items import render_items

    render_items(
        task_list.display_name(config.sublist_delimiter),
        task_list.items,
        task_list.color,
    )

    return None


def emit(
    result: "CommandResult", config: "Config", mode: "AfterChange"
) -> None:
    from ._render.lists import render_list_tree
    from ._render.messages import (
        render_change,
        render_message,
        render_warning,
    )

    if mode != "quiet":
        for change in result.changes:
            render_change(
                action=change.action,
                item_id=change.item_id,
                text=change.text,
                list_name=change.list_name,
                notes=change.notes,
            )
        for message in result.messages:
            render_message(message)

    for warning in result.warnings:
        render_warning(warning)

    if mode == "list":
        if result.item_view is not None:
            _print_list(result.item_view, config)
        if result.tree_view is not None:
            render_list_tree(result.tree_view, config.sublist_delimiter)

    return None


def after_change(config: "Config") -> "AfterChange":
    return config.after_change


def after_bring_back(config: "Config") -> "AfterChange":
    # for --restore and --undo: the replayed view would prune a done item
    # that was just brought back.
    if config.after_change == "last-view" and config.auto_prune:
        return "line"

    return config.after_change
