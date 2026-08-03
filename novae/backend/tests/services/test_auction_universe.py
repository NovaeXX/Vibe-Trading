from datetime import date, datetime, timezone

from novae_api.models.auction import LimitPoolItem, LimitPoolKind, LimitPoolSnapshot
from novae_api.providers.astock.ths import HotReason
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


def test_universe_merges_sources_deduplicates_and_caps_at_eighty() -> None:
    service = AuctionUniverseService(
        pool_provider=FakePoolProvider(),
        hot_reason_provider=FakeHotReasonProvider(),
        candidate_limit=80,
    )

    result = service.build(date(2026, 8, 3))

    assert len(result.data) == 80
    assert len({row.qualified_symbol for row in result.data}) == 80
    assert result.data[0].qualified_symbol == "600000.SH"
    assert result.data[0].sources == ["previous_limit_up", "hot_reason"]
    assert all("ST" not in row.name.upper() for row in result.data)
