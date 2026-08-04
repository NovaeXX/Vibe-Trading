import re
import unicodedata
from collections.abc import Sequence

from novae_api.models.market import BoardSnapshot


ROMAN_SUFFIX = re.compile(r"(?:IV|III|II|I)$", re.IGNORECASE)


def normalize_sector_name(name: str) -> str:
    """Normalize a provider sector name for matching.

    Args:
        name: Raw sector name from a provider.

    Returns:
        The NFKC-normalized, whitespace-free name without a Roman suffix.
    """
    compact = re.sub(r"\s+", "", unicodedata.normalize("NFKC", name))
    return ROMAN_SUFFIX.sub("", compact)


def resolve_sector(
    name: str | None,
    boards: Sequence[BoardSnapshot],
) -> BoardSnapshot | None:
    """Resolve a sector name to one unambiguous board.

    Args:
        name: Raw industry name to resolve.
        boards: Available industry board snapshots.

    Returns:
        The uniquely matching board, or ``None`` when no name or unambiguous
        match exists.
    """
    if not name:
        return None
    key = normalize_sector_name(name)
    if not key:
        return None
    exact = [board for board in boards if normalize_sector_name(board.name) == key]
    if len(exact) == 1:
        return exact[0]
    prefixes = [
        board for board in boards if normalize_sector_name(board.name).startswith(key)
    ]
    return prefixes[0] if len(prefixes) == 1 else None
