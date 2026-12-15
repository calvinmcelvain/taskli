"""Fuzzy subsequence scoring for item text and descriptions."""

__all__ = ["fuzzy_score"]

_MATCH = 16
_ADJACENT = 8
_WORD_START = 8
_GAP = 1
_TEXT_WEIGHT = 2


def _attempt(term: str, field: str, start: int) -> int | None:
    score = 0
    previous = -1
    position = start
    for char in term:
        position = field.find(char, position)
        if position == -1:
            return None
        score += _MATCH
        if position == previous + 1 and previous >= 0:
            score += _ADJACENT
        if position == 0 or not field[position - 1].isalnum():
            score += _WORD_START
        if previous >= 0:
            score -= (position - previous - 1) * _GAP
        previous = position
        position += 1
    return score


def _field_score(term: str, field: str) -> int | None:
    best = None
    for start, char in enumerate(field):
        if char != term[0]:
            continue
        score = _attempt(term, field, start)
        if score is not None and (best is None or score > best):
            best = score
    return best


def fuzzy_score(query: str, text: str, description: str | None) -> int | None:
    """Score how well ``query`` matches an item's text and description."""

    terms = query.casefold().split()
    if not terms:
        return None

    text = text.casefold()
    description = (description or "").casefold()
    total = 0
    for term in terms:
        in_text = _field_score(term, text)
        in_description = _field_score(term, description)
        if in_text is None and in_description is None:
            return None
        total += max(
            _TEXT_WEIGHT * in_text if in_text is not None else 0,
            in_description if in_description is not None else 0,
        )
    return total
