from taskli.models.fuzzy import fuzzy_score


class TestMatching:
    def test_case_insensitive(self) -> None:
        assert fuzzy_score("QREV", "Quarterly Review", None) is not None

    def test_subsequence_in_order(self) -> None:
        assert fuzzy_score("qrev", "quarterly review", None) is not None

    def test_out_of_order_does_not_match(self) -> None:
        assert fuzzy_score("verq", "quarterly review", None) is None

    def test_description_only(self) -> None:
        assert fuzzy_score("budget", "plan", "annual budget") is not None

    def test_no_match(self) -> None:
        assert fuzzy_score("xyz", "plan", "annual budget") is None

    def test_missing_description(self) -> None:
        assert fuzzy_score("plan", "plan", None) is not None


class TestTerms:
    def test_every_term_must_match(self) -> None:
        assert fuzzy_score("plan xyz", "plan", None) is None

    def test_terms_match_in_different_fields(self) -> None:
        score = fuzzy_score("plan budget", "plan", "annual budget")

        assert score is not None

    def test_term_order_irrelevant(self) -> None:
        first = fuzzy_score("plan budget", "plan", "annual budget")
        second = fuzzy_score("budget plan", "plan", "annual budget")

        assert first == second


class TestRanking:
    def test_substring_beats_scattered(self) -> None:
        exact = fuzzy_score("rev", "a review", None)
        scattered = fuzzy_score("rev", "r e v", None)

        assert exact is not None and scattered is not None
        assert exact > scattered

    def test_word_start_beats_mid_word(self) -> None:
        start = fuzzy_score("rep", "a report", None)
        middle = fuzzy_score("rep", "a prepaid", None)

        assert start is not None and middle is not None
        assert start > middle

    def test_text_beats_description(self) -> None:
        in_text = fuzzy_score("plan", "plan", None)
        in_description = fuzzy_score("plan", "x", "plan")

        assert in_text is not None and in_description is not None
        assert in_text > in_description

    def test_best_start_kept(self) -> None:
        score = fuzzy_score("rev", "quarterly review", None)

        # Contiguous "rev" at a word start: 3 * 16 + 2 * 8 + 8, doubled.
        assert score == 2 * (3 * 16 + 2 * 8 + 8)
