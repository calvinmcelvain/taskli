from taskli.hierarchy import ancestor_chain, descendant_list_names


class TestListHierarchyHelpers:
    def test_descendant_list_names_includes_all_depths(self):
        names = [
            "work",
            "work.meetings",
            "work.meetings.notes",
            "personal",
        ]

        assert descendant_list_names("work", names) == [
            "work.meetings",
            "work.meetings.notes",
        ]

    def test_descendant_list_names_excludes_unrelated_sibling(self):
        names = ["work", "workshop"]

        assert descendant_list_names("work", names) == []

    def test_ancestor_chain_nested(self):
        assert ancestor_chain("a.b.c") == ["a", "a.b"]

    def test_ancestor_chain_top_level(self):
        assert ancestor_chain("a") == []
