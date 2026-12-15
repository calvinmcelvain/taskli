"""Sort key for dotted item ids."""

__all__ = ["id_key"]


def id_key(item_id: str) -> tuple[int, ...]:
    """Return one int per segment, so ``"1.10"`` sorts after ``"1.2"``."""

    return tuple(int(segment) for segment in item_id.split("."))
