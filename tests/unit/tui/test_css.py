import re
from pathlib import Path

import taskli.tui

TUI_DIR = Path(taskli.tui.__file__).parent


class TestStyles:
    def test_both_stylesheets_ship_in_the_package(self):
        names = sorted(path.name for path in (TUI_DIR / "_css").glob("*"))

        assert names == ["app.tcss", "forms.tcss"]

    def test_no_module_holds_inline_css(self):
        inline = re.compile(r"^\s*(DEFAULT_CSS|CSS|SCOPED_CSS)\s*=", re.M)

        offenders = [
            path.name
            for path in sorted(TUI_DIR.glob("*.py"))
            if inline.search(path.read_text(encoding="utf-8"))
        ]

        assert offenders == []
