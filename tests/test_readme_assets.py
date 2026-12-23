"""Guard that the committed README screenshots keep their sizes."""

import re
from pathlib import Path


def asset_paths() -> list[Path]:
    """Return the SVG files in the repo ``docs/assets`` dir."""

    root = Path(__file__).resolve().parent.parent

    return sorted((root / "docs" / "assets").glob("*.svg"))


def view_box(path: Path) -> str | None:
    """Return the first ``viewBox`` value in ``path``, if it has one."""

    match = re.search(r'viewBox="([^"]*)"', path.read_text(encoding="utf-8"))

    return match.group(1) if match else None


class TestReadmeAssets:
    def test_has_cli_and_tui_files(self) -> None:
        names = [path.name for path in asset_paths()]

        assert any(name.startswith("tui_") for name in names)
        assert any(not name.startswith("tui_") for name in names)

    def test_view_boxes_match(self) -> None:
        paths = asset_paths()

        actual = {path.name: view_box(path) for path in paths}

        assert actual == {
            path.name: (
                "0 0 1043 782.0"
                if path.name.startswith("tui_")
                else "0 0 994 489.2"
            )
            for path in paths
        }
