import copy

from taskli.migrations import (
    CURRENT_CONFIG_VERSION,
    CURRENT_LIST_VERSION,
    CURRENT_TRASH_VERSION,
    config_needs_migration,
    list_needs_migration,
    migrate_config,
    migrate_list,
    migrate_trash,
    trash_needs_migration,
)
from utils import resource_dict


class TestMigrateList:
    def test_transforms_legacy_item_shape(self):
        raw = resource_dict("list_v0_legacy.json")

        migrated = migrate_list(raw)

        done, undone, prioritized = migrated["items"]
        assert done["status"] == "done"
        assert "done" not in done
        assert undone["status"] == "todo"
        assert done["modified_at"] == done["created_at"]
        assert undone["modified_at"] == "2020-01-03T00:00:00"
        assert prioritized["priority"] == "high"
        assert done["id"] == "1"
        assert undone["id"] == "2"
        assert prioritized["id"] == "3"
        assert done["children"] == []
        assert undone["children"] == []
        assert prioritized["children"] == []

    def test_stamps_current_version(self):
        raw = resource_dict("list_v0_legacy.json")

        migrated = migrate_list(raw)

        assert migrated["version"] == CURRENT_LIST_VERSION

    def test_idempotent(self):
        raw = resource_dict("list_v0_legacy.json")

        once = migrate_list(raw, 5)
        twice = migrate_list(once, 20)

        assert twice == once

    def test_v1_becomes_v2(self):
        raw = resource_dict("list_v1.json")

        migrated = migrate_list(raw)

        assert migrated == resource_dict("list_v2.json")

    def test_v1_shape_without_version_becomes_v2(self):
        raw = resource_dict("list_v1.json")
        raw.pop("version")

        migrated = migrate_list(raw)

        assert migrated == resource_dict("list_v2.json")

    def test_numbers_roots_from_next_id(self):
        raw = resource_dict("list_v1.json")

        migrated = migrate_list(raw, 10)

        assert [item["id"] for item in migrated["items"]] == ["10", "11", "12"]
        assert migrated["items"][0]["children"][0]["id"] == "10.1"

    def test_legacy_list_is_numbered_from_next_id(self):
        raw = resource_dict("list_v0_legacy.json")

        migrated = migrate_list(raw, 5)

        assert [item["id"] for item in migrated["items"]] == ["5", "6", "7"]
        assert migrated["version"] == CURRENT_LIST_VERSION

    def test_renumbers_nested_ids_by_position(self):
        raw = {
            "version": 1,
            "name": "inbox",
            "items": [
                {
                    "id": "4",
                    "children": [
                        {"id": "4.7", "children": []},
                        {"id": "4.2", "children": [{"id": "4.2.9"}]},
                    ],
                }
            ],
        }

        migrated = migrate_list(raw, 142)

        root = migrated["items"][0]
        first, second = root["children"]
        assert root["id"] == "142"
        assert first["id"] == "142.1"
        assert second["id"] == "142.2"
        assert second["children"][0]["id"] == "142.2.1"

    def test_does_not_mutate_argument(self):
        raw = resource_dict("list_v0_legacy.json")
        original = copy.deepcopy(raw)

        migrate_list(raw, 5)

        assert raw == original

    def test_needs_migration_true_for_legacy(self):
        raw = resource_dict("list_v0_legacy.json")

        assert list_needs_migration(raw) is True

    def test_needs_migration_true_for_v1(self):
        raw = resource_dict("list_v1.json")

        assert list_needs_migration(raw) is True

    def test_needs_migration_false_for_current(self):
        raw = resource_dict("list_v2.json")

        assert list_needs_migration(raw) is False

    def test_null_version_treated_as_legacy(self):
        raw = {"version": None, "name": "inbox", "items": []}

        assert list_needs_migration(raw) is True

    def test_bool_version_treated_as_legacy(self):
        raw = {"version": True, "name": "inbox", "items": []}

        assert list_needs_migration(raw) is True

    def test_newer_version_is_not_stamped_backwards(self):
        raw = {"version": 5, "name": "inbox", "items": []}

        migrated = migrate_list(raw)

        assert migrated["version"] == 5


class TestMigrateTrash:
    def test_numbers_items_from_next_id(self):
        raw = resource_dict("trash_v1.json")

        migrated = migrate_trash(raw, 8)

        first, second = (entry["item"] for entry in migrated["entries"])
        assert first["id"] == "8"
        assert first["children"][0]["id"] == "8.1"
        assert second["id"] == "9"

    def test_clears_parent_path_only(self):
        raw = resource_dict("trash_v1.json")

        migrated = migrate_trash(raw)

        nested = migrated["entries"][1]
        assert nested["parent_path"] is None
        assert nested["parent_created_at"] == "2020-01-01T00:00:00"
        assert nested["list_name"] == "inbox"
        assert nested["removed_at"] == "2020-01-07T00:00:00"

    def test_stamps_current_version(self):
        raw = resource_dict("trash_v1.json")

        migrated = migrate_trash(raw)

        assert migrated["version"] == CURRENT_TRASH_VERSION

    def test_missing_version_treated_as_v1(self):
        raw = resource_dict("trash_v1.json")
        expected = migrate_trash(raw, 8)
        raw.pop("version")

        migrated = migrate_trash(raw, 8)

        assert migrated == expected

    def test_idempotent(self):
        raw = resource_dict("trash_v1.json")

        once = migrate_trash(raw, 8)
        twice = migrate_trash(once, 20)

        assert twice == once

    def test_does_not_mutate_argument(self):
        raw = resource_dict("trash_v1.json")
        original = copy.deepcopy(raw)

        migrate_trash(raw, 8)

        assert raw == original

    def test_needs_migration_true_for_v1(self):
        raw = resource_dict("trash_v1.json")

        assert trash_needs_migration(raw) is True

    def test_needs_migration_false_for_current(self):
        raw = {"version": CURRENT_TRASH_VERSION, "entries": []}

        assert trash_needs_migration(raw) is False

    def test_newer_version_is_not_stamped_backwards(self):
        raw = {"version": 5, "entries": []}

        migrated = migrate_trash(raw)

        assert migrated["version"] == 5


class TestMigrateConfig:
    def test_transforms_priority_dict_to_label(self):
        raw = resource_dict("config_v0_legacy.json")

        migrated = migrate_config(raw)

        assert migrated["default_priority"] == "high"

    def test_stamps_current_version(self):
        raw = resource_dict("config_v0_legacy.json")

        migrated = migrate_config(raw)

        assert migrated["version"] == CURRENT_CONFIG_VERSION

    def test_idempotent(self):
        raw = resource_dict("config_v0_legacy.json")

        once = migrate_config(raw)
        twice = migrate_config(once)

        assert twice == once

    def test_current_shape_without_version_is_stamped_noop(self):
        expected = resource_dict("config_v1.json")
        raw = resource_dict("config_v1.json")
        raw.pop("version")

        migrated = migrate_config(raw)

        assert migrated == expected

    def test_does_not_mutate_argument(self):
        raw = resource_dict("config_v0_legacy.json")
        original = copy.deepcopy(raw)

        migrate_config(raw)

        assert raw == original

    def test_needs_migration_true_for_legacy(self):
        raw = resource_dict("config_v0_legacy.json")

        assert config_needs_migration(raw) is True

    def test_needs_migration_false_for_current(self):
        raw = resource_dict("config_v1.json")

        assert config_needs_migration(raw) is False

    def test_null_version_treated_as_legacy(self):
        raw = {"version": None, "default_priority": "medium"}

        assert config_needs_migration(raw) is True

    def test_bool_version_treated_as_legacy(self):
        raw = {"version": True, "default_priority": "medium"}

        assert config_needs_migration(raw) is True

    def test_newer_version_is_not_stamped_backwards(self):
        raw = {"version": 5, "default_priority": "medium"}

        migrated = migrate_config(raw)

        assert migrated["version"] == 5
