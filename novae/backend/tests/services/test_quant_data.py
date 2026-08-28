from datetime import date, datetime, timedelta, timezone

from novae_api.models.collector import CollectorBatch
from novae_api.models.market import KlineBar, Quote
from novae_api.providers.astock.symbols import normalize_symbol
from novae_api.providers.base import ProviderResult
from novae_api.providers.base import SourceUnavailable
from novae_api.services.quant_data import QuantDataService


NOW = datetime(2026, 8, 25, 1, 25, 10, tzinfo=timezone.utc)


def symbol(value: str):
    return normalize_symbol(value)


def quote(price: float, *, suspended: bool | None = None) -> Quote:
    return Quote(
        code="600000",
        exchange="SH",
        name="浦发银行",
        price=price,
        previous_close=10.0,
        is_suspended=suspended,
        trade_date=date(2026, 8, 25),
        timestamp=NOW,
    )


class BatchSource:
    def __init__(self, *batches: CollectorBatch) -> None:
        self.batches = {batch.dataset.value: batch for batch in batches}

    def latest(self, dataset):
        key = dataset.value if hasattr(dataset, "value") else str(dataset)
        return self.batches.get(key)


class RecentBatchSource:
    def __init__(self, *batches: CollectorBatch) -> None:
        self.batches = list(batches)

    def recent(self, dataset, *, limit=1000):
        key = dataset.value if hasattr(dataset, "value") else str(dataset)
        return [batch for batch in self.batches if batch.dataset.value == key][:limit]


class StaticQuotes:
    name = "fallback"

    def __init__(self, data: dict[str, Quote]) -> None:
        self.data = data
        self.calls: list[list[str]] = []

    def fetch_quotes(self, symbols):
        requested = [item.qualified for item in symbols]
        self.calls.append(requested)
        return ProviderResult(
            source=self.name,
            as_of=NOW,
            data={key: value for key, value in self.data.items() if key in requested},
        )


class FailedQuotes:
    name = "failed-fallback"

    def fetch_quotes(self, symbols):
        raise SourceUnavailable("fallback offline")


class StaticHistory:
    name = "fallback-history"

    def __init__(self, bars: list[KlineBar]) -> None:
        self.bars = bars

    def fetch_daily(self, symbol, *, limit):
        return ProviderResult(source=self.name, as_of=self.bars[-1].timestamp, data=self.bars)


class RecordingKlineRequests:
    def __init__(self) -> None:
        self.calls = []

    def request(self, full_code, *, period, requested_at) -> None:
        self.calls.append((full_code, period, requested_at))


class UnexpectedMinutes:
    def fetch_many(self, symbols, *, limit):
        raise AssertionError("current plugin minute bars must not call fallback")


def plugin_batch(
    dataset: str,
    items: list[dict],
    *,
    captured_at: datetime = NOW,
) -> CollectorBatch:
    return CollectorBatch.model_validate(
        {
            "batchId": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
            "collectorId": "novae-windows-1",
            "dataset": dataset,
            "capturedAt": captured_at.isoformat(),
            "pluginVersion": "0.2.5",
            "provenance": {
                "source": "tonghuasun_plugin",
                "sourceTimestamp": captured_at.isoformat(),
                "receivedAt": captured_at.isoformat(),
                "freshness": "fresh",
                "traceId": "trace-market-1",
            },
            "items": items,
        }
    )


def quote_item(
    code: str,
    price: float,
    *,
    suspended: bool | None = None,
    source_timestamp: datetime = NOW,
) -> dict:
    return {
        "security": {"fullCode": code, "name": "插件证券"},
        "values": {
            "latest": price,
            "prev_close": 10.0,
            "suspended": suspended,
            "trade_date": "2026-08-25",
        },
        "provenance": {
            "sourceTimestamp": source_timestamp.isoformat(),
            "receivedAt": NOW.isoformat(),
            "freshness": "fresh",
            "traceId": "trace-market-1",
            "pluginVersion": "0.2.5",
        },
    }


def test_fallback_fills_only_missing_plugin_quote() -> None:
    plugin = plugin_batch("quote", [quote_item("600000.SH", 10.12)])
    fallback = StaticQuotes(
        {"600000.SH": quote(9.8), "000001.SZ": quote(11.0).model_copy(update={"code": "000001", "exchange": "SZ"})}
    )

    result = QuantDataService(
        BatchSource(plugin), fallback_quotes=fallback
    ).quotes([symbol("600000.SH"), symbol("000001.SZ")], at=NOW)

    assert result.data["600000.SH"].price == 10.12
    assert result.data["000001.SZ"].price == 11.0
    assert result.data["600000.SH"].provenance.fallback_used is False
    assert result.data["000001.SZ"].provenance.fallback_used is True
    assert fallback.calls == [["600000.SH", "000001.SZ"]]


def test_quotes_merge_latest_rows_across_separate_collector_batches() -> None:
    first = plugin_batch("quote", [quote_item("600000.SH", 10.12)])
    second = plugin_batch("quote", [quote_item("000001.SZ", 11.0)])

    result = QuantDataService(RecentBatchSource(second, first)).quotes(
        [symbol("600000.SH"), symbol("000001.SZ")], at=NOW
    )

    assert set(result.data) == {"600000.SH", "000001.SZ"}


def test_plugin_quote_batch_confirms_trading_day() -> None:
    plugin = plugin_batch("quote", [quote_item("600000.SH", 10.12)])
    service = QuantDataService(BatchSource(plugin))
    assert service.plugin_trading_day(date(2026, 8, 25)) is True
    assert service.plugin_trading_day(date(2026, 8, 26)) is False


def test_realtime_batch_also_confirms_trading_day() -> None:
    realtime = plugin_batch("realtime", [quote_item("600000.SH", 10.12)])
    assert QuantDataService(BatchSource(realtime)).plugin_trading_day(
        date(2026, 8, 25)
    ) is True


def test_realtime_plugin_event_takes_priority_over_rest_snapshot() -> None:
    rest = plugin_batch("quote", [quote_item("600000.SH", 10.12)])
    realtime = plugin_batch(
        "realtime", [quote_item("600000.SH", 10.18)],
        captured_at=NOW + timedelta(seconds=1),
    )
    result = QuantDataService(RecentBatchSource(realtime, rest)).quotes(
        [symbol("600000.SH")], at=NOW + timedelta(seconds=1)
    )
    assert result.data["600000.SH"].price == 10.18


def test_fallback_fills_missing_common_fields_without_overwriting_plugin() -> None:
    plugin = plugin_batch("quote", [quote_item("600000.SH", 10.12)])
    fallback_quote = quote(9.8).model_copy(
        update={"limit_up": 11.0, "limit_down": 9.0}
    )

    result = QuantDataService(
        BatchSource(plugin),
        fallback_quotes=StaticQuotes({"600000.SH": fallback_quote}),
    ).quotes([symbol("600000.SH")], at=NOW)

    merged = result.data["600000.SH"]
    assert merged.price == 10.12
    assert merged.limit_up == 11.0
    assert merged.provenance.source == "tonghuasun_plugin"
    assert merged.provenance.fallback_used is True


def test_fallback_price_keeps_its_own_source_timestamp_for_audit() -> None:
    item = quote_item("600000.SH", 10.12)
    item["values"]["latest"] = None
    plugin = plugin_batch("quote", [item])
    fallback = quote(9.8)

    result = QuantDataService(
        BatchSource(plugin),
        fallback_quotes=StaticQuotes({"600000.SH": fallback}),
    ).quotes([symbol("600000.SH")], at=NOW)

    merged = result.data["600000.SH"]
    assert merged.price == 9.8
    assert merged.provenance.source == "tonghuasun_plugin+fallback"
    assert merged.provenance.source_timestamp == fallback.timestamp


def test_fallback_failure_does_not_discard_valid_plugin_quote() -> None:
    plugin = plugin_batch("quote", [quote_item("600000.SH", 10.12)])

    result = QuantDataService(
        BatchSource(plugin), fallback_quotes=FailedQuotes()
    ).quotes([symbol("600000.SH")], at=NOW)

    assert result.data["600000.SH"].price == 10.12
    assert any("fallback offline" in warning for warning in result.warnings)


def test_declared_stale_plugin_quote_is_never_upgraded_to_fresh() -> None:
    item = quote_item("600000.SH", 10.12)
    item["provenance"]["freshness"] = "stale"

    result = QuantDataService(BatchSource(plugin_batch("quote", [item]))).quotes(
        [symbol("600000.SH")], at=NOW
    )

    assert result.data == {}
    assert any("stale plugin quote" in warning for warning in result.warnings)


def test_stale_plugin_quote_is_replaced_by_fallback_and_warned() -> None:
    stale_time = NOW - timedelta(seconds=31)
    plugin = plugin_batch(
        "quote", [quote_item("600000.SH", 10.12, source_timestamp=stale_time)]
    )

    result = QuantDataService(
        BatchSource(plugin), fallback_quotes=StaticQuotes({"600000.SH": quote(9.8)})
    ).quotes([symbol("600000.SH")], at=NOW)

    assert result.data["600000.SH"].price == 9.8
    assert result.data["600000.SH"].provenance.fallback_used is True
    assert any("stale plugin quote" in warning for warning in result.warnings)


def test_missing_plugin_auction_is_unavailable_not_synthetic() -> None:
    result = QuantDataService(
        BatchSource(), fallback_quotes=StaticQuotes({})
    ).auction_snapshot([symbol("600000.SH")], at=NOW)

    assert result.data == {}
    assert "plugin-exclusive auction unavailable" in result.warnings


def test_plugin_auction_uses_fallback_only_for_common_quote_fields() -> None:
    source_time = datetime(2026, 8, 25, 1, 24, 59, tzinfo=timezone.utc)
    decision_time = datetime(2026, 8, 25, 1, 25, 3, tzinfo=timezone.utc)
    plugin = plugin_batch("auction", [{
        "security": {"fullCode": "600000.SH"},
        "values": {
            "indicative_price": 10.2,
            "matched_volume": 1000,
            "phase": "open",
        },
        "provenance": {
            "sourceTimestamp": source_time.isoformat(),
            "receivedAt": decision_time.isoformat(),
            "freshness": "fresh",
            "traceId": "trace-auction",
            "pluginVersion": "0.2.5",
        },
    }])
    fallback = quote(10.2, suspended=False).model_copy(
        update={
            "limit_up": 11.0,
            "limit_down": 9.0,
            "timestamp": decision_time,
        }
    )

    result = QuantDataService(
        BatchSource(plugin),
        fallback_quotes=StaticQuotes({"600000.SH": fallback}),
    ).auction_snapshot([symbol("600000.SH")], at=decision_time)

    snapshot = result.data["600000.SH"]
    assert snapshot.price == 10.2
    assert snapshot.previous_close == 10.0
    assert snapshot.limit_up == 11.0
    assert snapshot.amount == 10_200
    assert snapshot.source == "tonghuasun_plugin+fallback"
    assert result.source == "tonghuasun_plugin+fallback"


def test_auction_result_metadata_comes_from_accepted_snapshot() -> None:
    source_time = datetime(2026, 8, 25, 1, 24, 59, tzinfo=timezone.utc)
    decision_time = datetime(2026, 8, 25, 1, 25, 3, tzinfo=timezone.utc)
    future_time = datetime(2026, 8, 25, 2, 0, tzinfo=timezone.utc)

    def auction_batch(captured_at: datetime, batch_id: str) -> CollectorBatch:
        batch = plugin_batch("auction", [{
            "security": {"fullCode": "600000.SH"},
            "values": {
                "indicative_price": 10.2,
                "matched_volume": 1000,
                "phase": "open",
            },
            "provenance": {
                "sourceTimestamp": captured_at.isoformat(),
                "receivedAt": captured_at.isoformat(),
                "freshness": "fresh",
                "traceId": batch_id,
                "pluginVersion": "0.2.5",
            },
        }], captured_at=captured_at)
        return batch.model_copy(update={"batch_id": batch_id})

    fallback = quote(10.2, suspended=False).model_copy(update={
        "limit_up": 11.0,
        "limit_down": 9.0,
        "timestamp": decision_time,
    })
    result = QuantDataService(
        RecentBatchSource(
            auction_batch(future_time, "33333333-3333-4333-8333-333333333333"),
            auction_batch(source_time, "44444444-4444-4444-8444-444444444444"),
        ),
        fallback_quotes=StaticQuotes({"600000.SH": fallback}),
    ).auction_snapshot([symbol("600000.SH")], at=decision_time)

    assert result.source == "tonghuasun_plugin+fallback"
    assert result.as_of == source_time


def test_conflicting_trade_state_cannot_prove_fill() -> None:
    plugin = plugin_batch(
        "quote", [quote_item("600000.SH", 10.0, suspended=False)]
    )
    fallback = StaticQuotes({"600000.SH": quote(10.0, suspended=True)})

    result = QuantDataService(
        BatchSource(plugin), fallback_quotes=fallback
    ).execution_evidence(symbol("600000.SH"), at=NOW)

    assert result.trade_state_conflict is True
    assert result.can_prove_fill is False


def test_unknown_suspension_or_limit_state_cannot_prove_fill() -> None:
    plugin = plugin_batch("quote", [quote_item("600000.SH", 10.0)])

    result = QuantDataService(BatchSource(plugin)).execution_evidence(
        symbol("600000.SH"), at=NOW
    )

    assert result.can_prove_fill is False
    assert "trade state incomplete" in result.reasons


def test_execution_evidence_uses_fallback_only_to_complete_trade_state() -> None:
    plugin = plugin_batch("quote", [quote_item("600000.SH", 10.12)])
    fallback = quote(10.12, suspended=False).model_copy(
        update={"limit_up": 11.0, "limit_down": 9.0}
    )

    result = QuantDataService(
        BatchSource(plugin),
        fallback_quotes=StaticQuotes({"600000.SH": fallback}),
    ).execution_evidence(symbol("600000.SH"), at=NOW)

    assert result.quote.price == 10.12
    assert result.quote.limit_up == 11.0
    assert result.quote.provenance.fallback_used is True
    assert result.can_prove_fill is True


def test_cumulative_turnover_does_not_prove_current_active_state() -> None:
    item = quote_item("600000.SH", 10.12)
    item["values"].pop("trade_date")
    item["values"]["suspended"] = None
    item["values"]["transaction_volume"] = 100
    plugin = plugin_batch("quote", [item])
    fallback = quote(10.12).model_copy(
        update={"limit_up": 11.0, "limit_down": 9.0}
    )

    result = QuantDataService(
        BatchSource(plugin),
        fallback_quotes=StaticQuotes({"600000.SH": fallback}),
    ).execution_evidence(symbol("600000.SH"), at=NOW)

    assert result.quote.trade_date == date(2026, 8, 25)
    assert result.quote.is_suspended is None
    assert result.can_prove_fill is False


def test_stale_fallback_cannot_complete_fresh_plugin_trade_state() -> None:
    plugin = plugin_batch("quote", [quote_item("600000.SH", 10.12)])
    fallback = quote(10.12, suspended=False).model_copy(
        update={
            "limit_up": 11.0,
            "limit_down": 9.0,
            "timestamp": NOW - timedelta(seconds=31),
        }
    )

    result = QuantDataService(
        BatchSource(plugin),
        fallback_quotes=StaticQuotes({"600000.SH": fallback}),
    ).execution_evidence(symbol("600000.SH"), at=NOW)

    assert result.quote.provenance.fallback_used is True
    assert result.quote.limit_up == 11.0
    assert result.can_prove_fill is False


def test_material_price_or_source_time_difference_is_a_conflict() -> None:
    plugin = plugin_batch("quote", [quote_item("600000.SH", 10.12, suspended=False)])
    fallback = quote(10.0, suspended=False).model_copy(
        update={
            "limit_up": 11.0,
            "limit_down": 9.0,
            "timestamp": NOW - timedelta(seconds=6),
        }
    )

    result = QuantDataService(
        BatchSource(plugin),
        fallback_quotes=StaticQuotes({"600000.SH": fallback}),
    ).execution_evidence(symbol("600000.SH"), at=NOW)

    assert result.trade_state_conflict is True
    assert result.can_prove_fill is False


def test_wencai_snapshot_requires_exact_signal_date() -> None:
    plugin = plugin_batch(
        "wencai",
        [
            {
                "queryText": "昨日涨停且非ST",
                "security": {"fullCode": "600000.SH"},
                "values": {"rank": 1, "source": "问财"},
                "provenance": {
                    "sourceTimestamp": "2026-08-24T07:05:00+00:00",
                    "receivedAt": "2026-08-24T07:05:01+00:00",
                    "freshness": "fresh",
                    "traceId": "trace-wencai",
                    "pluginVersion": "0.2.5",
                },
            }
        ],
        captured_at=datetime(2026, 8, 24, 7, 5, tzinfo=timezone.utc),
    )

    snapshot = QuantDataService(BatchSource(plugin)).wencai_snapshot(
        "昨日涨停且非ST", signal_date=date(2026, 8, 25)
    )

    assert snapshot.rows == []
    assert snapshot.freshness == "stale"


def test_daily_bars_fill_missing_history_without_overwriting_plugin_bar() -> None:
    plugin = plugin_batch("candle", [{
        "security": {"fullCode": "600000.SH"},
        "values": {
            "open": 10.0, "high": 10.6, "low": 9.9, "close": 10.5,
            "volume": 1000,
        },
        "provenance": {
            "sourceTimestamp": "2026-08-25T07:00:00+00:00",
            "receivedAt": "2026-08-25T07:00:01+00:00",
            "freshness": "fresh", "traceId": "trace-candle",
            "pluginVersion": "0.2.5",
        },
    }])
    fallback = StaticHistory([
        KlineBar(
            timestamp=datetime(2026, 8, 24, 7, tzinfo=timezone.utc),
            open=9.5, high=10.1, low=9.4, close=10.0, volume=800,
        ),
        KlineBar(
            timestamp=datetime(2026, 8, 25, 7, tzinfo=timezone.utc),
            open=10.0, high=10.4, low=9.9, close=10.2, volume=900,
        ),
    ])

    requests = RecordingKlineRequests()
    result = QuantDataService(
        BatchSource(plugin),
        fallback_history=fallback,
        kline_requests=requests,
        clock=lambda: NOW,
    ).daily_bars(symbol("600000.SH"), end_date=date(2026, 8, 25), limit=2)

    assert [bar.close for bar in result.data] == [10.0, 10.5]
    assert result.data[-1].provenance.source == "tonghuasun_plugin"
    assert requests.calls == [("600000.SH", 7, NOW)]


def test_daily_bars_are_unavailable_when_fallback_misses_expected_session() -> None:
    fallback = StaticHistory([
        KlineBar(
            timestamp=datetime(2026, 8, 24, 7, tzinfo=timezone.utc),
            open=9.5, high=10.1, low=9.4, close=10.0, volume=800,
        )
    ])

    result = QuantDataService(
        BatchSource(), fallback_history=fallback
    ).daily_bars(symbol("600000.SH"), end_date=date(2026, 8, 25), limit=20)

    assert result.data == []
    assert any("does not cover expected session" in item for item in result.warnings)


def test_minute_bars_queue_demand_and_prefer_plugin_period_2() -> None:
    at = datetime(2026, 8, 25, 2, 0, tzinfo=timezone.utc)
    plugin = plugin_batch("candle", [{
        "security": {"fullCode": "600000.SH"},
        "period": 2,
        "timestampUtc": at.isoformat(),
        "values": {
            "open": 10.0, "high": 10.2, "low": 9.9, "close": 10.1,
            "volume": 1000, "amount": 10100,
        },
        "provenance": {
            "sourceTimestamp": at.isoformat(),
            "receivedAt": at.isoformat(),
            "freshness": "fresh", "traceId": "trace-minute",
            "pluginVersion": "0.2.5",
        },
    }], captured_at=at)
    requests = RecordingKlineRequests()

    result = QuantDataService(
        BatchSource(plugin),
        fallback_minutes=UnexpectedMinutes(),
        kline_requests=requests,
    ).minute_bars([symbol("600000.SH")], at=at, limit=260)

    assert result.source == "tonghuasun_plugin"
    assert result.data["600000.SH"][0].close == 10.1
    assert requests.calls == [("600000.SH", 2, at)]


def test_industry_names_read_plugin_classification_without_guessing() -> None:
    plugin = plugin_batch("classification", [{
        "security": {"fullCode": "600000.SH"},
        "classificationKind": "industry",
        "values": {"industryName": "银行"},
    }])

    result = QuantDataService(BatchSource(plugin)).industry_names([
        symbol("600000.SH")
    ])

    assert result == {"600000.SH": "银行"}


def test_empty_historical_results_use_deterministic_metadata() -> None:
    signal_date = date(2026, 8, 25)
    expected_boundary = datetime(
        2026, 8, 25, 23, 59, 59, 999999,
        tzinfo=timezone(timedelta(hours=8)),
    )
    service = QuantDataService(BatchSource())

    daily = service.daily_bars(
        symbol("600000.SH"), end_date=signal_date, limit=20
    )
    wencai = service.wencai_snapshot("昨日涨停", signal_date=signal_date)

    assert daily.as_of == expected_boundary
    assert wencai.source_timestamp == expected_boundary


def test_wencai_snapshot_does_not_reuse_a_different_query() -> None:
    plugin = plugin_batch(
        "wencai",
        [{"queryText": "低估值", "security": {"fullCode": "600000.SH"}}],
    )

    snapshot = QuantDataService(BatchSource(plugin)).wencai_snapshot(
        "昨日涨停", signal_date=date(2026, 8, 25)
    )

    assert snapshot.rows == []
    assert snapshot.freshness == "unknown"


def test_wencai_unknown_item_timestamp_is_not_fresh() -> None:
    plugin = plugin_batch(
        "wencai",
        [
            {
                "queryText": "昨日涨停",
                "security": {"fullCode": "600000.SH"},
                "provenance": {
                    "sourceTimestamp": NOW.isoformat(),
                    "receivedAt": NOW.isoformat(),
                    "freshness": "unknown",
                    "traceId": "trace-wencai",
                    "pluginVersion": "0.2.5",
                },
            }
        ],
    )

    snapshot = QuantDataService(BatchSource(plugin)).wencai_snapshot(
        "昨日涨停", signal_date=date(2026, 8, 25)
    )

    assert snapshot.rows == []
    assert snapshot.freshness == "unknown"


def test_verified_empty_wencai_result_is_distinct_from_missing_query() -> None:
    plugin = plugin_batch(
        "wencai",
        [{
            "queryText": "昨日涨停",
            "resultMeta": {"empty": True},
            "provenance": {
                "sourceTimestamp": NOW.isoformat(),
                "receivedAt": NOW.isoformat(),
                "freshness": "fresh",
                "traceId": "trace-wencai",
                "pluginVersion": "0.2.5",
            },
        }],
    )

    snapshot = QuantDataService(BatchSource(plugin)).wencai_snapshot(
        "昨日涨停", signal_date=date(2026, 8, 25)
    )

    assert snapshot.rows == []
    assert snapshot.freshness == "fresh"


def test_newer_wencai_batch_does_not_hide_requested_historical_date() -> None:
    older_time = datetime(2026, 8, 24, 7, 5, tzinfo=timezone.utc)
    older = plugin_batch(
        "wencai",
        [{
            "queryText": "昨日涨停",
            "security": {"fullCode": "600000.SH"},
            "provenance": {
                "sourceTimestamp": older_time.isoformat(),
                "receivedAt": older_time.isoformat(),
                "freshness": "fresh",
                "traceId": "trace-old",
                "pluginVersion": "0.2.5",
            },
        }],
        captured_at=older_time,
    )
    newer = plugin_batch(
        "wencai",
        [{
            "queryText": "昨日涨停",
            "security": {"fullCode": "000001.SZ"},
            "provenance": {
                "sourceTimestamp": NOW.isoformat(),
                "receivedAt": NOW.isoformat(),
                "freshness": "fresh",
                "traceId": "trace-new",
                "pluginVersion": "0.2.5",
            },
        }],
    )

    snapshot = QuantDataService(RecentBatchSource(newer, older)).wencai_snapshot(
        "昨日涨停", signal_date=date(2026, 8, 24)
    )

    assert snapshot.freshness == "fresh"
    assert snapshot.rows[0]["security"]["fullCode"] == "600000.SH"
