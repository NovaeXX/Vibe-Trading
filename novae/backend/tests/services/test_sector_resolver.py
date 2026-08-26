import pytest

from novae_api.models.market import BoardKind, BoardSnapshot
from novae_api.services.sector_resolver import resolve_sector


def board(code: str, name: str) -> BoardSnapshot:
    return BoardSnapshot(
        rank=1,
        code=code,
        name=name,
        kind=BoardKind.INDUSTRY,
        pct=1.2,
    )


def test_resolver_maps_granular_eastmoney_industries_to_sina_broad_sectors() -> None:
    rows = [
        board("sina-food", "酒、饮料和精制茶制造业"),
        board("sina-electronics", "计算机、通信和其他电子设备制造业"),
        board("sina-medicine", "医药制造业"),
    ]

    assert resolve_sector("饮料乳品", rows).code == "sina-food"
    assert resolve_sector("元件", rows).code == "sina-electronics"
    assert resolve_sector("化学制药", rows).code == "sina-medicine"


def boards(*names: str) -> list[BoardSnapshot]:
    return [board(f"BK{index:04d}", name) for index, name in enumerate(names, start=1)]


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
