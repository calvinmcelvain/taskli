import pytest

from taskli.models.ids import id_key


class TestPathKey:
    @pytest.mark.parametrize(
        ("path", "expected"),
        [
            ("1", (1,)),
            ("1.2", (1, 2)),
            ("1.2.3", (1, 2, 3)),
        ],
        ids=["single", "nested", "deep"],
    )
    def test_segments(self, path, expected):
        assert id_key(path) == expected

    def test_orders_numerically(self):
        assert id_key("1.10") > id_key("1.2")

    def test_non_numeric_segment_raises(self):
        with pytest.raises(ValueError):
            id_key("1.x")
