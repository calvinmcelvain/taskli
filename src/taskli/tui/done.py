"""The Done tab: completion stats and the done log, read-only."""

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical, VerticalScroll
from textual.content import Content
from textual.message import Message
from textual.widget import Widget
from textual.widgets import Static

from ..commands import stats as stats_commands
from ..models.stats import TREND_DAYS, Stats, by_day, sparkline
from .details import Details
from .keys import PaneKeys
from .outline import TreePane
from .task_tree import DoneTree, Row, Section, TaskTree


def stats_summary(stats: Stats, delimiter: str) -> Content:
    """Return the completion stats, one group to a line."""

    def line(name: str, value: str) -> Content:
        return Content.assemble((f"{name:<10}", "dim"), value)

    def counts(found: list[tuple[str, int]]) -> str:
        return " · ".join(f"{name} {count}" for name, count in found) or "-"

    lists = [(n.replace(".", delimiter), c) for n, c in stats.per_list]
    tags = [(f"#{tag}", count) for tag, count in stats.per_tag]
    lines = [
        line(
            "completed",
            f"{stats.total} · {stats.velocity:.1f}/week"
            f" · {stats.late} late · {stats.overdue} overdue now",
        ),
        line(
            "streak",
            f"{stats.current_streak} current"
            f" · {stats.longest_streak} longest",
        ),
        line("lists", counts(lists)),
        line("tags", counts(tags)),
    ]
    trend = stats.trend[-TREND_DAYS:]
    if trend:
        overdue = [day[1] for day in trend]
        open_counts = [day[2] for day in trend]
        lines.append(
            Content.styled(f"trend since {trend[0][0]:%Y-%m-%d}", "dim")
        )
        lines.append(line("overdue", f"{sparkline(overdue)} {overdue[-1]}"))
        lines.append(
            line("open", f"{sparkline(open_counts)} {open_counts[-1]}")
        )
    if not stats.total:
        lines.insert(
            0, Content.styled("nothing completed in this window", "bold")
        )

    return Content("\n").join(lines)


# Vertical first, since a widget takes its CSS from its first base only.
class DoneTab(Vertical, PaneKeys):
    """Stats, then done tasks by the day they were completed."""

    BINDINGS = [Binding("g", "go_to_task", "Go to task")]

    class ItemRequested(Message):
        def __init__(self, list_name: str, item_id: str) -> None:
            super().__init__()
            self.list_name = list_name
            self.item_id = item_id

    def __init__(self, *, id: str | None = None) -> None:
        super().__init__(id=id)
        self._delimiter = "."

    @property
    def done_tree(self) -> DoneTree:
        return self.query_one(DoneTree)

    @property
    def tree_pane(self) -> TreePane:
        return self.query_one(TreePane)

    @property
    def details(self) -> Details:
        return self.query_one(Details)

    @property
    def summary(self) -> Static:
        return self.query_one("#done-summary Static", Static)

    @property
    def main_pane(self) -> Widget:
        """The done tree."""

        return self.done_tree

    @property
    def jump_panes(self) -> list[Widget]:
        """The stats, the done tree, and the details."""

        return [self.query_one("#done-summary"), *self.panes]

    @property
    def clearable(self) -> bool:
        """Nothing can be marked here."""

        return False

    def clear_view(self) -> None:
        """Do nothing, as there is nothing to clear."""

    def compose(self) -> ComposeResult:
        stats = VerticalScroll(Static("", markup=False), id="done-summary")
        stats.border_title = "Stats"
        yield stats
        yield TreePane(DoneTree(id="done-tree"))
        yield Details(id="done-details")

    def reload(self) -> None:
        """Read the stats and the log again, keeping the cursor."""

        report = stats_commands.done_report(None)
        self._delimiter = report.delimiter
        trashed = {id(item) for _, item, gone in report.rows if gone}
        sections: list[Section] = [
            (f"{day:%Y-%m-%d %a}", [(name, item) for name, item, _ in found])
            for day, found in by_day(report.rows)
        ]
        self.summary.update(stats_summary(report.stats, self._delimiter))
        self.tree_pane.border_title = "Done"
        self.done_tree.load_log(
            sections, trashed=trashed, delimiter=self._delimiter
        )

    def on_task_tree_row_changed(self, event: TaskTree.RowChanged) -> None:
        event.stop()
        row = event.row
        if row is None or row.item is None:
            self.details.show("", None)
        else:
            self.details.show(row.list_name, row.item, self._delimiter)
        # `g` is offered only on a row that is still in its list.
        self.refresh_bindings()

    def action_go_to_task(self) -> None:
        row = self._live_row()
        if row is not None and row.item is not None:
            self.post_message(self.ItemRequested(row.list_name, row.item.id))

    def on_details_subtask_jump(self, event: Details.SubtaskJump) -> None:
        event.stop()
        if self._live_row() is not None:
            self.post_message(
                self.ItemRequested(event.list_name, event.item_id)
            )

    def on_details_add_subtask(self, event: Details.AddSubtask) -> None:
        event.stop()

    def check_action(
        self, action: str, parameters: tuple[object, ...]
    ) -> bool | None:
        if action == "go_to_task":
            in_tree = isinstance(self.app.focused, DoneTree)

            return in_tree and self._live_row() is not None

        return super().check_action(action, parameters)

    def _live_row(self) -> Row | None:
        """Return the cursor's row if its task is still in a list."""

        row = self.done_tree.cursor_row()
        if row is None or row.item is None or row.trashed:
            return None

        return row
