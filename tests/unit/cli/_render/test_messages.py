from taskli.cli._render.messages import (
    render_change,
    render_error,
    render_hidden,
    render_reminder,
    render_value,
)


class TestRenderReminder:
    def test_shows_both_counts(self, capsys):
        render_reminder(2, 1)

        err = capsys.readouterr().err
        assert "2 overdue" in err
        assert "1 due today" in err

    def test_omits_zero_count(self, capsys):
        render_reminder(0, 1)

        err = capsys.readouterr().err
        assert "overdue" not in err
        assert "1 due today" in err

    def test_writes_to_stderr_not_stdout(self, capsys):
        render_reminder(1, 0)

        captured = capsys.readouterr()
        assert captured.out == ""
        assert "1 overdue" in captured.err

    def test_bold_yellow_prefix(self, recording_err_console):
        render_reminder(1, 0)

        out = recording_err_console.export_text(styles=True)
        assert "\x1b[1;33m" in out


class TestRenderHidden:
    def test_singular(self, capsys):
        render_hidden(1)

        out = capsys.readouterr().out
        assert out == "1 planned task hidden (--planned shows it).\n"

    def test_plural(self, capsys):
        render_hidden(2)

        out = capsys.readouterr().out
        assert out == "2 planned tasks hidden (--planned shows them).\n"

    def test_dim(self, recording_console):
        render_hidden(1)

        out = recording_console.export_text(styles=True)
        assert "\x1b[2m1 planned task hidden" in out


class TestRenderError:
    def test_bold_red_prefix(self, recording_err_console):
        render_error("boom")

        out = recording_err_console.export_text(styles=True)
        assert "error:" in out
        assert "\x1b[1;31m" in out


class TestRenderChange:
    def test_plain_line(self, capsys):
        render_change("done", "2.1", "Write report", "work")

        assert capsys.readouterr().out == "✓ done #2.1 Write report (work)\n"

    def test_hash_styled_with_id(self, recording_console):
        render_change("done", "142", "Write report", "work")

        out = recording_console.export_text(styles=True)
        assert "\x1b[36m#142\x1b[0m" in out

    def test_long_title_cut(self, capsys):
        render_change("done", "16", "a" * 46, "work")

        out = capsys.readouterr().out
        assert out == f"✓ done #16 {'a' * 45}... (work)\n"

    def test_bracket_text_printed_verbatim(self, capsys):
        render_change("added", "1", "fix [bug]", "work")

        assert "fix [bug]" in capsys.readouterr().out


class TestRenderChangeNotes:
    def test_one_note_is_last_branch(self, capsys):
        render_change(
            "done", "1", "water", "home", ("next due 2026-12-21 as #2",)
        )

        assert capsys.readouterr().out.splitlines() == [
            "✓ done #1 water (home)",
            "└── next due 2026-12-21 as #2",
        ]

    def test_several_notes_end_with_last_branch(self, capsys):
        render_change("done", "1", "water", "home", ("a", "b", "c"))

        assert capsys.readouterr().out.splitlines()[1:] == [
            "├── a",
            "├── b",
            "└── c",
        ]

    def test_connector_is_dim(self, recording_console):
        render_change("done", "1", "water", "home", ("a",))

        out = recording_console.export_text(styles=True)
        assert "\x1b[2m└── \x1b[0m" in out

    def test_bracket_note_printed_verbatim(self, capsys):
        render_change("updated", "1", "x", "work[1]", ("from '[bold]a'",))

        out = capsys.readouterr().out
        assert "(work[1])" in out
        assert "└── from '[bold]a'" in out


class TestRenderValue:
    def test_bracket_value_printed_verbatim(self, capsys):
        render_value("[bold]/x/y[/bold]")

        assert "[bold]/x/y[/bold]" in capsys.readouterr().out
