from datetime import datetime
from zoneinfo import ZoneInfo

from novae_collector.realtime import CollectionWorkPlan
from novae_collector.scheduled import PlanTaskRunner


SHANGHAI = ZoneInfo("Asia/Shanghai")


class PlanSource:
    def __init__(self, plan: CollectionWorkPlan) -> None:
        self.collection_plan = plan
        self.calls = 0

    def __call__(self):
        self.calls += 1


def plan(*, mode: str = "backfill70") -> CollectionWorkPlan:
    return CollectionWorkPlan(
        generated_at="2026-08-28T00:00:00Z",
        catalog_due=True,
        close_snapshot_codes=tuple(f"600{i:03d}.SH" for i in range(102)),
        candle_codes=("600000.SH", "600001.SH"),
        candle_limit=70 if mode == "backfill70" else 2,
        minute_candle_codes=("600000.SH", "600001.SH"),
        auction_codes=("600000.SH", "600001.SH"),
    )


def test_backfill_runs_off_market_and_catalog_is_not_repeated() -> None:
    source = PlanSource(plan())
    calls = []
    runner = PlanTaskRunner(
        plan_provider=source,
        collect_catalog=lambda: calls.append(("catalog",)),
        collect_snapshot=lambda codes: calls.append(("snapshot", tuple(codes))),
        collect_candle=lambda code, limit: calls.append(("candle", code, limit)),
        collect_minute_candle=lambda code, limit: calls.append(
            ("minute_candle", code, limit)
        ),
        collect_classifications=lambda codes: None,
        collect_rankings=lambda codes: None,
        collect_news=lambda keyword: None,
        collect_auction=lambda codes: calls.append(("auction", tuple(codes))),
    )
    at = datetime(2026, 8, 28, 8, 0, tzinfo=SHANGHAI)

    assert runner.tick(at) == ("catalog", "candle")
    assert runner.tick(at) == ("candle",)
    assert calls == [
        ("catalog",),
        ("candle", "600000.SH", 70),
        ("candle", "600001.SH", 70),
    ]


def test_auction_is_sampled_once_per_five_second_slot() -> None:
    source = PlanSource(plan())
    calls = []
    runner = PlanTaskRunner(
        plan_provider=source,
        collect_catalog=lambda: None,
        collect_snapshot=lambda codes: None,
        collect_candle=lambda code, limit: None,
        collect_minute_candle=lambda code, limit: None,
        collect_classifications=lambda codes: None,
        collect_rankings=lambda codes: None,
        collect_news=lambda keyword: None,
        collect_auction=lambda codes: calls.append(tuple(codes)),
    )

    first = datetime(2026, 8, 28, 9, 15, 1, tzinfo=SHANGHAI)
    same_slot = datetime(2026, 8, 28, 9, 15, 4, tzinfo=SHANGHAI)
    next_slot = datetime(2026, 8, 28, 9, 15, 5, tzinfo=SHANGHAI)

    runner.tick(first)
    runner.tick(same_slot)
    runner.tick(next_slot)

    assert calls == [
        ("600000.SH", "600001.SH"),
        ("600000.SH", "600001.SH"),
    ]


def test_close_snapshot_is_chunked_and_incremental_candles_run_after_close() -> None:
    source = PlanSource(plan(mode="incremental2"))
    snapshots = []
    candles = []
    runner = PlanTaskRunner(
        plan_provider=source,
        collect_catalog=lambda: None,
        collect_snapshot=lambda codes: snapshots.append(tuple(codes)),
        collect_candle=lambda code, limit: candles.append((code, limit)),
        collect_minute_candle=lambda code, limit: None,
        collect_classifications=lambda codes: None,
        collect_rankings=lambda codes: None,
        collect_news=lambda keyword: None,
        collect_auction=lambda codes: None,
    )
    at = datetime(2026, 8, 28, 15, 5, tzinfo=SHANGHAI)

    runner.tick(at)
    runner.tick(at)

    assert [len(chunk) for chunk in snapshots] == [100, 2]
    assert candles == [("600000.SH", 2), ("600001.SH", 2)]


def test_minute_candles_rotate_across_priority_codes_during_market() -> None:
    source = PlanSource(plan(mode="incremental2"))
    calls = []
    runner = PlanTaskRunner(
        plan_provider=source,
        collect_catalog=lambda: None,
        collect_snapshot=lambda codes: None,
        collect_candle=lambda code, limit: None,
        collect_minute_candle=lambda code, limit: calls.append((code, limit)),
        collect_classifications=lambda codes: None,
        collect_rankings=lambda codes: None,
        collect_news=lambda keyword: None,
        collect_auction=lambda codes: None,
    )

    runner.tick(datetime(2026, 8, 28, 10, 0, 0, tzinfo=SHANGHAI))
    runner.tick(datetime(2026, 8, 28, 10, 0, 1, tzinfo=SHANGHAI))
    runner.tick(datetime(2026, 8, 28, 10, 0, 30, tzinfo=SHANGHAI))
    runner.tick(datetime(2026, 8, 28, 10, 1, 0, tzinfo=SHANGHAI))

    assert calls == [
        ("600000.SH", 260),
        ("600001.SH", 260),
        ("600000.SH", 260),
    ]


def test_classification_rankings_and_news_follow_safe_cadences() -> None:
    enrichment = CollectionWorkPlan(
        close_snapshot_codes=("600000.SH",),
        classification_codes=tuple(f"600{i:03d}.SH" for i in range(101)),
        rankings_due=True,
        news_keywords=("浦发银行", "平安银行"),
    )
    source = PlanSource(enrichment)
    classifications = []
    rankings = []
    news = []
    runner = PlanTaskRunner(
        plan_provider=source,
        collect_catalog=lambda: None,
        collect_snapshot=lambda codes: None,
        collect_candle=lambda code, limit: None,
        collect_minute_candle=lambda code, limit: None,
        collect_classifications=lambda codes: classifications.append(tuple(codes)),
        collect_rankings=lambda codes: rankings.append(tuple(codes)),
        collect_news=lambda keyword: news.append(keyword),
        collect_auction=lambda codes: None,
    )

    runner.tick(datetime(2026, 8, 28, 8, 0, tzinfo=SHANGHAI))
    runner.tick(datetime(2026, 8, 28, 8, 0, 1, tzinfo=SHANGHAI))
    runner.tick(datetime(2026, 8, 28, 10, 0, tzinfo=SHANGHAI))

    assert [len(chunk) for chunk in classifications] == [100, 1]
    assert rankings == [("600000.SH",)]
    assert news == ["浦发银行", "平安银行", "浦发银行"]


def test_rankings_receive_the_nonempty_market_universe_required_by_plugin() -> None:
    market_codes = ("600000.SH", "000001.SZ")
    source = PlanSource(CollectionWorkPlan(
        close_snapshot_codes=market_codes,
        rankings_due=True,
    ))
    ranking_inputs = []
    runner = PlanTaskRunner(
        plan_provider=source,
        collect_catalog=lambda: None,
        collect_snapshot=lambda codes: None,
        collect_candle=lambda code, limit: None,
        collect_minute_candle=lambda code, limit: None,
        collect_classifications=lambda codes: None,
        collect_rankings=lambda codes=(): ranking_inputs.append(tuple(codes)),
        collect_news=lambda keyword: None,
        collect_auction=lambda codes: None,
    )

    runner.tick(datetime(2026, 8, 28, 10, 0, tzinfo=SHANGHAI))

    assert ranking_inputs == [market_codes]
