import argparse
import asyncio
from dataclasses import dataclass
from datetime import date, datetime, timezone
import json
import re
import time
from zoneinfo import ZoneInfo

import httpx

from novae_collector.catalog import CatalogCollector, CatalogSyncResult
from novae_collector.config import CollectorSettings
from novae_collector.market_data import MarketDataCollector
from novae_collector.models import CollectorBatch
from novae_collector.realtime import (
    CloudSubscriptionProvider,
    RealtimeCollector,
    SubscriptionPlanner,
)
from novae_collector.scheduled import PlanTaskRunner
from novae_collector.spool import Spool
from novae_collector.ths_client import PluginApiError, TonghuasunClient
from novae_collector.uploader import BatchUploader


FULL_CODE_PATTERN = re.compile(r"^\d{6}\.(SH|SZ|BJ)$")
SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")


@dataclass(frozen=True, slots=True)
class MarketCollectionResult:
    batches: tuple[CollectorBatch, ...]
    accepted_batch_ids: tuple[str, ...]
    queued_batch_ids: tuple[str, ...]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="novae-collector")
    parser.add_argument("command", choices=("run", "once", "market", "health"))
    parser.add_argument("--codes", nargs="*", default=[])
    parser.add_argument("--position-codes", nargs="*", default=[])
    parser.add_argument("--exit-codes", nargs="*", default=[])
    parser.add_argument("--candles", action="store_true")
    parser.add_argument("--auction", action="store_true")
    parser.add_argument("--level2", action="store_true")
    parser.add_argument("--trade-date")
    parser.add_argument("--candle-limit", type=int, default=260)
    return parser


def collect_catalog_once(
    settings,
    plugin: TonghuasunClient,
    uploader: BatchUploader,
    *,
    captured_at: datetime | None = None,
    page_size: int = 200,
    max_pages: int = 50,
) -> CatalogSyncResult:
    collector = CatalogCollector(plugin, page_size=page_size, max_pages=max_pages)
    result = collector.collect_all()
    if not result.complete:
        return result
    batches = collector.build_batches(
        result,
        collector_id=settings.collector_id,
        plugin_version=settings.plugin_version,
        captured_at=captured_at or datetime.now(timezone.utc),
        max_batch_items=settings.max_batch_items,
    )
    for batch in batches:
        uploader.send(batch)
    return result


def collect_market_once(
    settings,
    plugin: TonghuasunClient,
    uploader: BatchUploader,
    *,
    codes: list[str],
    include_snapshot: bool = True,
    include_candles: bool = False,
    include_auction: bool = False,
    include_level2: bool = False,
    trade_date: date | str | None = None,
    candle_limit: int = 260,
    candle_period: int = 7,
    level2_modes=("orders", "cancels", "trades"),
    clock=None,
) -> MarketCollectionResult:
    """Execute explicit REST collection work and enqueue every resulting batch."""
    normalized_codes = list(
        dict.fromkeys(str(code).strip().upper() for code in codes if str(code).strip())
    )
    if any(FULL_CODE_PATTERN.fullmatch(code) is None for code in normalized_codes):
        raise ValueError("market codes must use the 600000.SH full-code format")
    if not 1 <= candle_limit <= 800:
        raise ValueError("candle limit must be between 1 and 800")
    if not normalized_codes:
        raise ValueError("market collection requires at least one full code")
    collector = MarketDataCollector(
        plugin,
        collector_id=settings.collector_id,
        plugin_version=settings.plugin_version,
        clock=clock or (lambda: datetime.now(timezone.utc)),
    )
    batches = []
    if normalized_codes and include_snapshot:
        batches.append(collector.collect_snapshot(normalized_codes))
    if normalized_codes:
        if include_candles:
            batches.extend(
                collector.collect_candles(
                    code, period=candle_period, limit=candle_limit
                )
                for code in normalized_codes
            )
    if normalized_codes and include_auction:
        batches.append(
            collector.collect_auction(
                normalized_codes, trade_date=trade_date
            )
        )
    if include_level2:
        for code in normalized_codes:
            batches.extend(
                collector.collect_level2(
                    code,
                    trade_date=trade_date,
                    modes=level2_modes,
                )
            )
    accepted: list[str] = []
    queued: list[str] = []
    for batch in batches:
        target = accepted if uploader.send(batch) else queued
        target.append(batch.batch_id)
    return MarketCollectionResult(tuple(batches), tuple(accepted), tuple(queued))


async def run_level2_direct_polling(
    cloud_subscriptions: CloudSubscriptionProvider,
    collect_code,
    *,
    interval_seconds: float = 1.0,
) -> None:
    """Rotate across the priority pool without ever synthesizing Level2 data."""
    cursor = 0
    while True:
        await asyncio.to_thread(cloud_subscriptions)
        codes = cloud_subscriptions.level2_codes
        if not codes:
            await asyncio.sleep(5)
            continue
        code = codes[cursor % len(codes)]
        cursor += 1
        try:
            await asyncio.to_thread(collect_code, code)
        except (httpx.HTTPError, PluginApiError, OSError):
            pass
        await asyncio.sleep(interval_seconds)


async def run_level2_subscription(
    cloud_subscriptions: CloudSubscriptionProvider,
    collector: MarketDataCollector,
    uploader: BatchUploader,
) -> None:
    """Maintain the plugin kind=5 subscription used by Level2 orders."""
    subscription_id: str | None = None
    subscribed_codes: tuple[str, ...] = ()
    try:
        while True:
            await asyncio.to_thread(cloud_subscriptions)
            codes = cloud_subscriptions.level2_codes
            try:
                if codes != subscribed_codes:
                    if subscription_id is not None:
                        await asyncio.to_thread(
                            collector.cancel_level2_subscription,
                            subscription_id,
                        )
                    subscription_id = None
                    subscribed_codes = ()
                    if codes:
                        subscription_id = await asyncio.to_thread(
                            collector.create_level2_subscription,
                            codes,
                        )
                        subscribed_codes = codes
                if subscription_id is None:
                    await asyncio.sleep(5)
                    continue
                batch = await asyncio.to_thread(
                    collector.poll_level2_subscription,
                    subscription_id,
                )
                if batch is not None:
                    await asyncio.to_thread(uploader.send, batch)
                    await asyncio.to_thread(uploader.flush)
            except (httpx.HTTPError, PluginApiError, OSError, RuntimeError):
                if subscription_id is not None:
                    try:
                        await asyncio.to_thread(
                            collector.cancel_level2_subscription,
                            subscription_id,
                        )
                    except (httpx.HTTPError, PluginApiError, OSError, RuntimeError):
                        pass
                subscription_id = None
                subscribed_codes = ()
                await asyncio.sleep(5)
    finally:
        if subscription_id is not None:
            try:
                await asyncio.to_thread(
                    collector.cancel_level2_subscription,
                    subscription_id,
                )
            except (httpx.HTTPError, PluginApiError, OSError, RuntimeError):
                pass


async def run_scheduled_plan(runner: PlanTaskRunner) -> None:
    while True:
        try:
            await asyncio.to_thread(runner.tick, datetime.now(SHANGHAI_TZ))
        except (httpx.HTTPError, PluginApiError, OSError, RuntimeError):
            pass
        await asyncio.sleep(1)


def main() -> int:
    args = build_parser().parse_args()
    settings = CollectorSettings()
    if args.command == "health":
        plugin = TonghuasunClient(
            base_url=str(settings.plugin_base_url),
            token=settings.plugin_token,
        )
        response = plugin.health()
        print(json.dumps({"ok": True, "traceId": response.trace_id}))
        return 0

    uploader = BatchUploader(settings, spool=Spool(settings.spool_path))
    plugin = TonghuasunClient(
        base_url=str(settings.plugin_base_url),
        token=settings.plugin_token,
    )
    if args.command == "market":
        result = collect_market_once(
            settings,
            plugin,
            uploader,
            codes=args.codes,
            include_candles=args.candles,
            include_auction=args.auction,
            include_level2=args.level2,
            trade_date=args.trade_date,
            candle_limit=args.candle_limit,
        )
        uploader.flush()
        states = {
            batch.batch_id: batch.dataset
            for batch in result.batches
        }
        print(json.dumps({
            "acceptedDatasets": [states[item] for item in result.accepted_batch_ids],
            "queuedDatasets": [states[item] for item in result.queued_batch_ids],
        }))
        return 0
    if args.command == "once":
        result = collect_catalog_once(settings, plugin, uploader)
        uploader.flush()
        print(
            json.dumps(
                {
                    "complete": result.complete,
                    "partitions": {
                        name: {
                            "complete": partition.complete,
                            "recordCount": len(partition.records),
                            "errors": partition.errors,
                        }
                        for name, partition in result.partitions.items()
                    },
                },
                ensure_ascii=False,
            )
        )
        return 0
    if args.command == "run":
        planner = SubscriptionPlanner(max_codes=100)
        cloud_subscriptions = CloudSubscriptionProvider(
            planner=planner,
            plan_fetcher=uploader.fetch_plan,
        )
        scheduled_market = MarketDataCollector(
            plugin,
            collector_id=settings.collector_id,
            plugin_version=settings.plugin_version,
            clock=lambda: datetime.now(timezone.utc),
        )

        def subscriptions():
            cloud_plan = cloud_subscriptions()
            return planner.plan(
                exits=[*args.exit_codes],
                positions=[*args.position_codes],
                candidates=[*args.codes, *cloud_plan.codes],
            )

        def backfill(codes) -> bool:
            if not codes:
                return True
            result = collect_market_once(
                settings, plugin, uploader, codes=list(codes),
                clock=lambda: datetime.now(timezone.utc),
            )
            uploader.flush()
            return all(
                uploader.spool.get(batch.batch_id) is None
                for batch in result.batches
            )

        def collect_level2(code: str) -> None:
            collect_market_once(
                settings,
                plugin,
                uploader,
                codes=[code],
                include_snapshot=False,
                include_level2=True,
                level2_modes=("cancels", "trades"),
                trade_date=datetime.now(SHANGHAI_TZ).date(),
                clock=lambda: datetime.now(timezone.utc),
            )
            uploader.flush()

        def collect_scheduled_catalog() -> None:
            result = collect_catalog_once(settings, plugin, uploader)
            if not result.complete:
                raise RuntimeError("plugin catalog collection is incomplete")
            uploader.flush()

        def collect_scheduled_snapshot(codes) -> None:
            collect_market_once(
                settings,
                plugin,
                uploader,
                codes=list(codes),
                clock=lambda: datetime.now(timezone.utc),
            )
            uploader.flush()

        def collect_scheduled_candle(code: str, limit: int) -> None:
            collect_market_once(
                settings,
                plugin,
                uploader,
                codes=[code],
                include_snapshot=False,
                include_candles=True,
                candle_limit=limit,
                clock=lambda: datetime.now(timezone.utc),
            )
            uploader.flush()

        def collect_scheduled_minute_candle(code: str, limit: int) -> None:
            collect_market_once(
                settings,
                plugin,
                uploader,
                codes=[code],
                include_snapshot=False,
                include_candles=True,
                candle_limit=limit,
                candle_period=2,
                clock=lambda: datetime.now(timezone.utc),
            )
            uploader.flush()

        def collect_scheduled_classifications(codes) -> None:
            for batch in scheduled_market.collect_classifications(codes):
                uploader.send(batch)
            uploader.flush()

        def collect_scheduled_rankings(codes) -> None:
            uploader.send(scheduled_market.collect_rankings(codes, limit=100))
            uploader.flush()

        def collect_scheduled_news(keyword: str) -> None:
            uploader.send(scheduled_market.collect_news(keyword, limit=100))
            uploader.flush()

        def collect_scheduled_auction(codes) -> None:
            collect_market_once(
                settings,
                plugin,
                uploader,
                codes=list(codes),
                include_snapshot=False,
                include_auction=True,
                trade_date=datetime.now(SHANGHAI_TZ).date(),
                clock=lambda: datetime.now(timezone.utc),
            )
            uploader.flush()

        realtime = RealtimeCollector(
            base_url=str(settings.plugin_base_url), token=settings.plugin_token,
            collector_id=settings.collector_id,
            plugin_version=settings.plugin_version, uploader=uploader,
            subscription_provider=subscriptions, rest_backfill=backfill,
        )
        level2_collector = scheduled_market
        scheduled = PlanTaskRunner(
            plan_provider=cloud_subscriptions,
            collect_catalog=collect_scheduled_catalog,
            collect_snapshot=collect_scheduled_snapshot,
            collect_candle=collect_scheduled_candle,
            collect_minute_candle=collect_scheduled_minute_candle,
            collect_classifications=collect_scheduled_classifications,
            collect_rankings=collect_scheduled_rankings,
            collect_news=collect_scheduled_news,
            collect_auction=collect_scheduled_auction,
        )
        async def run_streams() -> None:
            await asyncio.gather(
                realtime.stream(),
                run_level2_subscription(
                    cloud_subscriptions,
                    level2_collector,
                    uploader,
                ),
                run_level2_direct_polling(cloud_subscriptions, collect_level2),
                run_scheduled_plan(scheduled),
            )

        asyncio.run(run_streams())
        return 0
    next_catalog_at = 0.0
    while True:
        current = time.monotonic()
        if current >= next_catalog_at:
            collect_catalog_once(settings, plugin, uploader)
            next_catalog_at = current + 3600
        uploader.flush()
        time.sleep(1)


if __name__ == "__main__":
    raise SystemExit(main())
