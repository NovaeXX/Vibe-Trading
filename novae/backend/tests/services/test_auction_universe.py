from datetime import date, datetime, timezone

from novae_api.models.auction import LimitPoolItem, LimitPoolKind, LimitPoolSnapshot
from novae_api.providers.astock.ths import HotReason, ThsPopularityItem
from novae_api.providers.astock.symbols import Board, normalize_symbol
from novae_api.providers.base import ProviderResult
from novae_api.services.auction_universe import AuctionUniverseService


class FakePoolProvider:
    def fetch_snapshot(self, trade_date: date):
        rows = [
            LimitPoolItem(
                kind=LimitPoolKind.LIMIT_UP,
                code=f"600{index:03d}",
                exchange="SH",
                name=f"候选{index}",
                price=10 + index / 100,
                pct=10,
                amount=100_000_000,
                limit_days=1 + index % 3,
                industry="测试行业",
            )
            for index in range(90)
        ]
        rows.append(
            LimitPoolItem(
                kind=LimitPoolKind.LIMIT_UP,
                code="600999",
                exchange="SH",
                name="*ST风险",
                price=5,
                pct=5,
                amount=10_000_000,
                limit_days=1,
            )
        )
        return ProviderResult(
            source="fake-pool",
            as_of=datetime(2026, 8, 3, tzinfo=timezone.utc),
            data=LimitPoolSnapshot(
                trade_date=trade_date,
                limit_up=rows,
                broken=[],
                limit_down=[],
                previous_limit_up=[],
            ),
        )


class FakeHotReasonProvider:
    def fetch_hot_reasons(self, trading_date: date):
        return ProviderResult(
            source="fake-hot",
            as_of=datetime(2026, 8, 3, tzinfo=timezone.utc),
            data=[
                HotReason(
                    code="600000",
                    exchange="SH",
                    name="候选0",
                    reason="银行+改革",
                )
            ],
        )

    def fetch_popularity(self, period="day"):
        return ProviderResult(
            source="fake-popularity",
            as_of=datetime(2026, 8, 3, tzinfo=timezone.utc),
            data=[
                ThsPopularityItem(
                    code=f"002{index:03d}",
                    exchange="SZ",
                    name=f"人气候选{index}",
                    rank=index + 1,
                    heat=1_000_000 - index,
                    rank_change=index % 5,
                    pct=2.0,
                    popularity_tag="5天4板" if index == 0 else None,
                    concepts=["光通信"],
                )
                for index in range(100)
            ],
        )


def test_universe_merges_sources_deduplicates_and_caps_at_eighty() -> None:
    service = AuctionUniverseService(
        pool_provider=FakePoolProvider(),
        hot_reason_provider=FakeHotReasonProvider(),
        candidate_limit=80,
    )

    result = service.build(date(2026, 8, 3))

    assert len(result.data) == 80
    assert len({row.qualified_symbol for row in result.data}) == 80
    merged = next(row for row in result.data if row.qualified_symbol == "600000.SH")
    assert merged.sources == ["previous_limit_up", "hot_reason"]
    assert all("ST" not in row.name.upper() for row in result.data)


def test_universe_reserves_twenty_popularity_only_slots() -> None:
    service = AuctionUniverseService(
        pool_provider=FakePoolProvider(),
        hot_reason_provider=FakeHotReasonProvider(),
        candidate_limit=80,
    )

    rows = service.build(date(2026, 8, 3)).data

    popularity_only = [row for row in rows if row.sources == ["ths_popularity"]]
    board_rows = [row for row in rows if row.sources != ["ths_popularity"]]
    assert len(rows) == 80
    assert len(board_rows) == 60
    assert len(popularity_only) == 20
    assert popularity_only[0].popularity_rank == 1
    assert popularity_only[0].popularity_tag == "5天4板"


class MixedBoardPoolProvider:
    def fetch_snapshot(self, trade_date: date):
        rows = [
            LimitPoolItem(kind=LimitPoolKind.LIMIT_UP, code="600001", exchange="SH", name="沪市主板", price=10, pct=10),
            LimitPoolItem(kind=LimitPoolKind.LIMIT_UP, code="300001", exchange="SZ", name="创业板", price=10, pct=20),
            LimitPoolItem(kind=LimitPoolKind.LIMIT_UP, code="688001", exchange="SH", name="科创板", price=10, pct=20),
        ]
        return ProviderResult(
            source="mixed-pool",
            as_of=datetime(2026, 8, 3, tzinfo=timezone.utc),
            data=LimitPoolSnapshot(trade_date=trade_date, limit_up=rows, broken=[], limit_down=[], previous_limit_up=[]),
        )


class MixedBoardPopularityProvider:
    def fetch_hot_reasons(self, trading_date: date):
        return ProviderResult(
            source="mixed-hot",
            as_of=datetime(2026, 8, 3, tzinfo=timezone.utc),
            data=[HotReason(code="301001", exchange="SZ", name="创业热门", reason="热门")],
        )

    def fetch_popularity(self, period="day"):
        return ProviderResult(
            source="mixed-popularity",
            as_of=datetime(2026, 8, 3, tzinfo=timezone.utc),
            data=[
                ThsPopularityItem(code="002001", exchange="SZ", name="深市主板", rank=1, heat=100, pct=3),
                ThsPopularityItem(code="688002", exchange="SH", name="科创热门", rank=2, heat=90, pct=5),
            ],
        )


def test_universe_keeps_only_shanghai_and_shenzhen_main_board_candidates() -> None:
    service = AuctionUniverseService(
        pool_provider=MixedBoardPoolProvider(),
        hot_reason_provider=MixedBoardPopularityProvider(),
        candidate_limit=10,
    )

    rows = service.build(date(2026, 8, 3)).data

    assert {row.qualified_symbol for row in rows} == {"600001.SH", "002001.SZ"}
    assert all(normalize_symbol(row.qualified_symbol).board is Board.MAIN for row in rows)


def test_pool_mapper_preserves_zero_break_times() -> None:
    from novae_api.providers.astock.limit_pool import EastmoneyLimitPoolProvider

    item = EastmoneyLimitPoolProvider._map_item(
        LimitPoolKind.LIMIT_UP,
        {
            "c": "002345",
            "n": "潮宏基",
            "p": 11650,
            "zdp": 10.0,
            "amount": 393_649_408,
            "ltsz": 10_103_222_102.25,
            "hs": 4.0,
            "lbc": 1,
            "fbt": 95715,
            "fund": 73_898_687,
            "zbc": 0,
            "hybk": "饰品",
        },
    )

    assert item is not None
    assert item.break_times == 0


def test_universe_merge_fills_missing_board_evidence_from_later_pool() -> None:
    candidates = {}
    first = LimitPoolItem(
        kind=LimitPoolKind.LIMIT_UP,
        code="600001",
        exchange="SH",
        name="测试股份",
        price=10,
        limit_days=1,
        break_times=None,
        seal_fund=None,
    )
    later = first.model_copy(
        update={
            "kind": LimitPoolKind.PREVIOUS_LIMIT_UP,
            "break_times": 0,
            "seal_fund": 20_000_000,
            "board_stat": "2天2板",
        }
    )

    AuctionUniverseService._merge_pool_item(candidates, first, "previous_limit_up")
    AuctionUniverseService._merge_pool_item(candidates, later, "previous_pool")

    merged = candidates["600001.SH"]
    assert merged.break_times == 0
    assert merged.seal_fund == 20_000_000
    assert merged.board_stat == "2天2板"
