import hashlib

import pytest
from pydantic import ValidationError

from taskli.models.undo import FileChange, FileState, UndoEntry, diff_states


def build_state(text: str, *, mode: int = 0o644) -> FileState:
    return FileState(text=text, mode=mode)


def build_change(before: str | None, after: str | None) -> FileChange:
    return FileChange(
        before=None if before is None else build_state(before),
        after=None if after is None else build_state(after).digest,
    )


def build_entry(before: str | None, after: str | None) -> UndoEntry:
    return UndoEntry(
        messages=["changed"], files={"work.json": build_change(before, after)}
    )


class TestFileState:
    def test_digest_hashes_raw_bytes(self):
        raw = b"\xff\x00\xc3("

        state = build_state(raw.decode("latin-1"))

        assert state.digest == hashlib.sha256(raw).hexdigest()

    def test_rejects_text_that_is_not_bytes(self):
        with pytest.raises(ValidationError):
            build_state("☐")


class TestDiffStates:
    def test_records_edited_file(self):
        old, new = build_state("old"), build_state("new")

        changes = diff_states({"work.json": old}, {"work.json": new})

        assert list(changes) == ["work.json"]
        assert changes["work.json"].before == old
        assert changes["work.json"].after == new.digest

    def test_records_created_file(self):
        new = build_state("new")

        changes = diff_states({}, {"work.json": new})

        assert changes["work.json"].before is None
        assert changes["work.json"].after == new.digest

    def test_records_deleted_file(self):
        old = build_state("old")

        changes = diff_states({"work.json": old}, {})

        assert changes["work.json"].before == old
        assert changes["work.json"].after is None

    def test_ignores_mode(self):
        before = {"work.json": build_state("same", mode=0o644)}
        after = {"work.json": build_state("same", mode=0o600)}

        assert diff_states(before, after) == {}

    @pytest.mark.parametrize(
        ("before", "after"),
        [
            ({"work.json": None}, {"work.json": build_state("new")}),
            ({"work.json": build_state("old")}, {"work.json": None}),
            ({"work.json": None}, {}),
            ({}, {"work.json": None}),
        ],
        ids=["before", "after", "then-deleted", "created"],
    )
    def test_skips_unreadable_file(self, before, after):
        assert diff_states(before, after) == {}


class TestUndoEntry:
    def test_survives_json_round_trip(self):
        entry = build_entry("\xff\x00old", "new")

        restored = UndoEntry.model_validate_json(entry.model_dump_json())

        assert restored == entry

    def test_absorb_adds_new_file(self):
        entry = build_entry("old", "new")
        change = build_change(None, "other")

        entry.absorb({"home.json": change})

        assert list(entry.files) == ["work.json", "home.json"]
        assert entry.files["home.json"] == change

    def test_absorb_keeps_first_before(self):
        entry = build_entry("old", "new")

        entry.absorb({"work.json": build_change("new", "newer")})

        assert entry.files["work.json"] == build_change("old", "newer")

    def test_absorb_recreated_file(self):
        entry = build_entry("old", None)

        entry.absorb({"work.json": build_change(None, "recreated")})

        assert entry.files["work.json"] == build_change("old", "recreated")

    def test_absorb_change_to_restored_file(self):
        entry = build_entry("old", "new")

        entry.absorb({"work.json": build_change("old", "pruned")})

        assert entry.files["work.json"] == build_change("old", "pruned")

    def test_absorb_keeps_outside_edit_visible(self):
        entry = build_entry("old", "new")

        entry.absorb({"work.json": build_change("outside edit", "newer")})

        assert entry.files["work.json"] == build_change("old", "new")
        assert entry.conflicts({"work.json": build_state("newer")}) == [
            "work.json"
        ]

    @pytest.mark.parametrize(
        ("before", "after", "current"),
        [
            ("old", "new", {"work.json": build_state("new")}),
            ("old", "new", {"work.json": build_state("old")}),
            ("old", "new", {}),
            (None, "new", {}),
            ("old", None, {}),
            ("old", None, {"work.json": build_state('{"items": []}')}),
            (None, "new", {"work.json": build_state('{"items": []}')}),
        ],
        ids=[
            "unchanged",
            "already-restored",
            "missing",
            "created-already-removed",
            "still-deleted",
            "deleted-then-recreated-empty",
            "created-then-recreated-empty",
        ],
    )
    def test_no_conflict(self, before, after, current):
        entry = build_entry(before, after)

        assert entry.conflicts(current) == []

    @pytest.mark.parametrize(
        ("before", "after", "current"),
        [
            ("old", "new", build_state("edited")),
            (None, "new", build_state("edited")),
            ("old", "new", None),
            ("old", "new", build_state('{"items": []}')),
            ("old", None, build_state('{"items": [{"id": "1"}]}')),
            ("old", None, build_state('{"name": "work"}')),
            ("old", None, build_state("[]")),
            ("old", None, build_state("not valid json")),
        ],
        ids=[
            "edited",
            "created-then-edited",
            "unreadable",
            "emptied",
            "recreated-with-items",
            "recreated-without-items-key",
            "recreated-non-object",
            "recreated-invalid-json",
        ],
    )
    def test_conflict(self, before, after, current):
        entry = build_entry(before, after)

        assert entry.conflicts({"work.json": current}) == ["work.json"]

    def test_conflicts_names_only_conflicting_files(self):
        entry = build_entry("old", "new")
        entry.absorb({"home.json": build_change("old", "new")})

        conflicts = entry.conflicts(
            {
                "work.json": build_state("new"),
                "home.json": build_state("edited"),
                "other.json": build_state("unrelated"),
            }
        )

        assert conflicts == ["home.json"]
