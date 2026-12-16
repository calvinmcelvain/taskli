import pytest
from pydantic import ValidationError

from taskli.exceptions import InvalidViewNameError, UnknownViewError
from taskli.models.saved_views import SavedViews


class TestSave:
    def test_stores_flags(self):
        saved = SavedViews()

        saved.save("focus", "-p high")

        assert saved.views == {"focus": "-p high"}

    def test_overwrites(self):
        saved = SavedViews(views={"focus": "-p high"})

        saved.save("focus", "-p low")

        assert saved.views == {"focus": "-p low"}

    @pytest.mark.parametrize("name", ["bad name", "", "a.b", "@x", "é"])
    def test_rejects_a_bad_name(self, name):
        saved = SavedViews()

        with pytest.raises(
            InvalidViewNameError, match="is not a valid view name"
        ):
            saved.save(name, "-p high")

        assert saved.views == {}

    @pytest.mark.parametrize("name", ["focus", "Work_2", "a-b"])
    def test_accepts_a_good_name(self, name):
        saved = SavedViews()

        saved.save(name, "--agenda")

        assert saved.views == {name: "--agenda"}


class TestValidation:
    def test_rejects_a_bad_name_on_load(self):
        with pytest.raises(ValidationError):
            SavedViews.model_validate({"views": {"bad name": "-p high"}})

    def test_rejects_a_bad_name_on_assignment(self):
        saved = SavedViews()

        with pytest.raises(ValidationError):
            saved.views = {"bad name": "-p high"}


class TestDrop:
    def test_removes_the_view(self):
        saved = SavedViews(views={"a": "-p high", "b": "--agenda"})

        saved.drop("a")

        assert saved.views == {"b": "--agenda"}

    def test_unknown_view_raises(self):
        saved = SavedViews(views={"a": "-p high"})

        with pytest.raises(UnknownViewError, match="no saved view 'nope'."):
            saved.drop("nope")

        assert saved.views == {"a": "-p high"}


class TestFlags:
    def test_returns_the_flags(self):
        saved = SavedViews(views={"focus": "work -p high"})

        assert saved.flags("focus") == "work -p high"

    def test_unknown_view_raises(self):
        with pytest.raises(UnknownViewError, match="no saved view 'nope'."):
            SavedViews().flags("nope")
