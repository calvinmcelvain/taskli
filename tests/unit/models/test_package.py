import subprocess
import sys


class TestLazyPackage:
    def test_import_leaves_pydantic_unloaded(self):
        result = subprocess.run(  # noqa: S603
            [
                sys.executable,
                "-c",
                "import taskli.models, sys;"
                " sys.exit('pydantic' in sys.modules)",
            ],
            capture_output=True,
        )

        assert result.returncode == 0, result.stderr.decode()
