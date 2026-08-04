import pytest

from novae_api.models.market import BoardKind, BoardSnapshot
from novae_api.services.sector_resolver import resolve_sector


def boards(*names: str) -> list[BoardSnapshot]:
    return [
        BoardSnapshot(
            rank=index,
            kind=BoardKind.INDUSTRY,
            code=f"BK{index:04d}",
            name=name,
        )
        for index, name in enumerate(names, start=1)
    ]


@pytest.mark.parametrize(
    ("candidate", "expected"),
    [("IT服务Ⅱ", "IT服务"), (" 自动化 设备 ", "自动化设备"), ("互联网电", "互联网电商")],
)
def test_resolve_sector_supports_nfkc_suffix_and_unique_prefix(
    candidate: str,
    expected: str,
) -> None:
    result = resolve_sector(candidate, boards("IT服务", "自动化设备", "互联网电商"))

    assert result is not None
    assert result.name == expected


def test_resolve_sector_rejects_ambiguous_prefix() -> None:
    assert resolve_sector("半导体", boards("半导体材料", "半导体设备")) is None


@pytest.mark.parametrize("candidate", (" ", "\t\n"))
def test_resolve_sector_rejects_whitespace_only_name(candidate: str) -> None:
    assert resolve_sector(candidate, boards("银行")) is None
