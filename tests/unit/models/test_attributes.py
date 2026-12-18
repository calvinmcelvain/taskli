import pytest
from rich.color import Color as RichColor

from taskli.models.attributes import Color


class TestColor:
    @pytest.mark.parametrize("member", list(Color))
    def test_values_parse_as_rich_colors(self, member):
        RichColor.parse(member.value)
