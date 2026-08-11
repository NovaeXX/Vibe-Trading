import re
import unicodedata
from collections.abc import Sequence

from novae_api.models.market import BoardSnapshot


ROMAN_SUFFIX = re.compile(r"(?:IV|III|II|I)$", re.IGNORECASE)

# Eastmoney uses investor-facing granular industries while Sina falls back to
# broad CSRC industries. These aliases keep the fallback deterministic instead
# of dropping the whole sector dimension when Eastmoney is unavailable.
BROAD_SECTOR_ALIASES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("酒、饮料和精制茶制造业", ("饮料乳品", "白酒", "啤酒", "非白酒", "软饮料")),
    ("食品制造业", ("调味发酵品", "休闲食品", "食品加工", "烘焙食品")),
    ("医药制造业", ("化学制药", "中药", "生物制品", "医药商业")),
    (
        "计算机、通信和其他电子设备制造业",
        ("元件", "半导体", "消费电子", "光学光电子", "通信设备", "电子化学品"),
    ),
    ("文教、工美、体育和娱乐用品制造业", ("饰品", "珠宝首饰")),
    ("专用设备制造业", ("地面兵装", "军工装备", "专用设备")),
)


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
    if len(prefixes) == 1:
        return prefixes[0]
    for broad_name, aliases in BROAD_SECTOR_ALIASES:
        if key not in {normalize_sector_name(alias) for alias in aliases}:
            continue
        broad_key = normalize_sector_name(broad_name)
        matches = [
            board
            for board in boards
            if normalize_sector_name(board.name) == broad_key
        ]
        if len(matches) == 1:
            return matches[0]
    return None
