import json
from unittest.mock import Mock

import pytest

from taskli.exceptions import (
    CorruptedConfigFileError,
    CorruptedListFileError,
    CorruptedTrashFileError,
    OutdatedConfigFileError,
    OutdatedListFileError,
    OutdatedTrashFileError,
)
from taskli.storage.documents import CONFIG, LIST, TRASH
from utils import resource_dict, resource_text


class TestDocument:
    @pytest.mark.parametrize(
        "content",
        [b"not valid json", b"\xff", b"[1, 2]"],
        ids=["invalid-json", "invalid-utf8", "non-object"],
    )
    @pytest.mark.parametrize(
        ("document", "kind", "error"),
        [
            (CONFIG, "config", CorruptedConfigFileError),
            (LIST, "list", CorruptedListFileError),
            (TRASH, "trash", CorruptedTrashFileError),
        ],
        ids=["config", "list", "trash"],
    )
    def test_read_raises_for_unparsable_file(
        self, tmp_path, document, kind, error, content
    ):
        path = tmp_path / "file.json"
        path.write_bytes(content)

        with pytest.raises(error) as raised:
            document.read(path)

        assert str(raised.value) == (
            f"{kind} file '{path}' is corrupted and could not be read."
        )

    @pytest.mark.parametrize(
        ("document", "kind", "error", "fields"),
        [
            (
                CONFIG,
                "config",
                CorruptedConfigFileError,
                {"default_sort": "bogus"},
            ),
            (LIST, "list", CorruptedListFileError, {"items": []}),
            (
                TRASH,
                "trash",
                CorruptedTrashFileError,
                {"entries": [{"list_name": "work"}]},
            ),
        ],
        ids=["config", "list", "trash"],
    )
    def test_read_raises_for_failed_validation(
        self, tmp_path, document, kind, error, fields
    ):
        path = tmp_path / "file.json"
        path.write_text(json.dumps({"version": document.version, **fields}))

        with pytest.raises(error) as raised:
            document.read(path)

        assert str(raised.value) == (
            f"{kind} file '{path}' is corrupted and could not be read."
        )

    @pytest.mark.parametrize(
        ("document", "error", "resource"),
        [
            (CONFIG, OutdatedConfigFileError, "config_v0_legacy.json"),
            (LIST, OutdatedListFileError, "list_v0_legacy.json"),
            (LIST, OutdatedListFileError, "list_v1.json"),
            (TRASH, OutdatedTrashFileError, "trash_v1.json"),
        ],
        ids=["config", "list-v0", "list-v1", "trash"],
    )
    def test_read_raises_for_older_version(
        self, tmp_path, document, error, resource
    ):
        path = tmp_path / "file.json"
        path.write_text(resource_text(resource))

        with pytest.raises(error, match="run 'tk --migrate'"):
            document.read(path)

    @pytest.mark.parametrize(
        ("document", "resource"),
        [
            (CONFIG, "config_v1.json"),
            (LIST, "list_v2.json"),
            (TRASH, "trash_v1.json"),
        ],
        ids=["config", "list", "trash"],
    )
    def test_write_stamps_version_and_round_trips(
        self, tmp_path, document, resource
    ):
        path = tmp_path / "file.json"
        raw = document.upgrade(resource_dict(resource))
        model = document.model.model_validate(raw)

        document.write(path, model)

        saved = json.loads(path.read_text())
        assert saved["version"] == document.version
        assert document.read(path) == model

    @pytest.mark.parametrize(
        ("document", "resource"),
        [
            (CONFIG, "config_v0_legacy.json"),
            (LIST, "list_v0_legacy.json"),
            (LIST, "list_v1.json"),
            (TRASH, "trash_v1.json"),
        ],
        ids=["config", "list-v0", "list-v1", "trash"],
    )
    def test_migrate_saves_upgraded_form(self, tmp_path, document, resource):
        path = tmp_path / "file.json"
        path.write_text(resource_text(resource))

        outcome = document.migrate(path, lambda: 5)

        assert outcome == "migrated"

        saved = json.loads(path.read_text())
        assert saved == document.upgrade(resource_dict(resource), 5)
        assert isinstance(document.read(path), document.model)

    @pytest.mark.parametrize(
        ("document", "content"),
        [
            (CONFIG, b'{"version": 1, "default_list": "work"}'),
            (LIST, b'{"version": 2, "name": "work", "items": []}'),
            (TRASH, b'{"version": 2, "entries": []}'),
            (LIST, b'{"version": 99, "name": "work", "items": []}'),
        ],
        ids=["config", "list", "trash", "newer-version"],
    )
    def test_migrate_leaves_current_file(self, tmp_path, document, content):
        path = tmp_path / "file.json"
        path.write_bytes(content)
        next_id = Mock(return_value=5)

        outcome = document.migrate(path, next_id)

        assert outcome == "current"
        assert path.read_bytes() == content
        next_id.assert_not_called()

    @pytest.mark.parametrize(
        "content",
        [b"not valid json", b"\xff", b"[1, 2]"],
        ids=["invalid-json", "invalid-utf8", "non-object"],
    )
    @pytest.mark.parametrize(
        "document", [CONFIG, LIST, TRASH], ids=["config", "list", "trash"]
    )
    def test_migrate_leaves_unparsable_file(self, tmp_path, document, content):
        path = tmp_path / "file.json"
        path.write_bytes(content)
        next_id = Mock(return_value=5)

        outcome = document.migrate(path, next_id)

        assert outcome == "unreadable"
        assert path.read_bytes() == content
        next_id.assert_not_called()

    @pytest.mark.parametrize(
        ("document", "content"),
        [
            (LIST, b'{"name": "work", "items": [null]}'),
            (TRASH, b'{"entries": [null]}'),
            (CONFIG, b'{"default_sort": "bogus"}'),
            (LIST, b'{"name": "work", "items": [{"id": 1, "done": true}]}'),
            (TRASH, b'{"entries": [{"item": {"id": "1"}}]}'),
        ],
        ids=[
            "malformed-list-item",
            "malformed-trash-entry",
            "invalid-config",
            "invalid-list",
            "invalid-trash",
        ],
    )
    def test_migrate_leaves_file_it_cannot_upgrade(
        self, tmp_path, document, content
    ):
        path = tmp_path / "file.json"
        path.write_bytes(content)

        outcome = document.migrate(path, lambda: 5)

        assert outcome == "unreadable"
        assert path.read_bytes() == content

    @pytest.mark.parametrize(
        ("document", "oldest_version"),
        [(CONFIG, 0), (LIST, 0), (TRASH, 1)],
        ids=["config", "list", "trash"],
    )
    def test_every_version_has_a_step(self, document, oldest_version):
        assert document.version - len(document.steps) == oldest_version

    def test_negative_version_counts_as_oldest(self):
        raw = resource_dict("list_v0_legacy.json")
        expected = LIST.upgrade(raw, 5)
        raw["version"] = -1

        upgraded = LIST.upgrade(raw, 5)

        assert LIST.is_outdated(raw) is True
        assert upgraded == expected
