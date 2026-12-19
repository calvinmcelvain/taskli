"""Run ``tk`` against a seeded demo store, for the README GIF tapes."""

import os
import sys
from pathlib import Path
from unittest.mock import patch

from gen_readme_assets import DEMO_SETUP, FROZEN_NOW, seed

from taskli.cli import main


def run(argv: list[str]) -> int:
    """Seed on ``--seed``, else run ``argv`` with the demo's frozen clock."""

    # without it, both paths would write to the user's real ~/.taskli.
    if not os.environ.get("TASKLI_PATH"):
        raise SystemExit("demo_tk.py: set TASKLI_PATH first.")

    if argv == ["--seed"]:
        if any(Path(os.environ["TASKLI_PATH"]).glob("*")):
            raise SystemExit("demo_tk.py: --seed needs an empty folder.")
        seed(DEMO_SETUP)

        return 0

    with patch("taskli.clock.now", return_value=FROZEN_NOW):
        return main(argv)


if __name__ == "__main__":
    raise SystemExit(run(sys.argv[1:]))
