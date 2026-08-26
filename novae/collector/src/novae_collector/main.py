import argparse
import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import re
import time

from novae_collector.catalog import CatalogCollector, CatalogSyncResult
from novae_collector.config import CollectorSettings
from novae_collector.market_data import MarketDataCollector
from novae_collector.models import CollectorBatch
from novae_collector.realtime import (
    CloudSubscriptionProvider,
    RealtimeCollector,
    SubscriptionPlanner,
)
from novae_collector.spool import Spool
from novae_collector.ths_client import TonghuasunClient
from novae_collector.uploader import BatchUploader


FULL_CODE_PATTERN = re.compile(r"^\d{6}\.(SH|SZ|BJ)$")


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
    parser.add_argument("--wencai", action="append", default=[])
    parser.add_argument("--candles", action="store_true")
    parser.add_argument("--auction", action="store_true")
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
    wencai_queries: list[str],
    include_candles: bool = False,
    include_auction: bool = False,
    candle_limit: int = 260,
    clock=None,
) -> MarketCollectionResult:
    """Execute explicit REST collection work and enqueue every resulting batch."""
    normalized_codes = list(
        dict.fromkeys(str(code).strip().upper() for code in codes if str(code).strip())
    )
    if any(FULL_CODE_PATTERN.fullmatch(code) is None for code in normalized_codes):
        raise ValueError("market codes must use the 600000.SH full-code format")
    normalized_queries = list(
        dict.fromkeys(query.strip() for query in wencai_queries if query.strip())
    )
    if not 1 <= candle_limit <= 800:
        raise ValueError("candle limit must be between 1 and 800")
    if not normalized_codes and not normalized_queries:
        raise ValueError("market collection requires codes or Wencai queries")
    collector = MarketDataCollector(
        plugin,
        collector_id=settings.collector_id,
        plugin_version=settings.plugin_version,
        clock=clock or (lambda: datetime.now(timezone.utc)),
    )
    batches = []
    if normalized_codes:
        batches.append(collector.collect_snapshot(normalized_codes))
        if include_candles:
            batches.extend(
                collector.collect_daily_candles(code, limit=candle_limit)
                for code in normalized_codes
            )
    batches.extend(
        collector.collect_wencai(query_text)
        for query_text in normalized_queries
    )
    if normalized_codes and include_auction:
        batches.append(collector.collect_auction(normalized_codes))
    accepted: list[str] = []
    queued: list[str] = []
    for batch in batches:
        target = accepted if uploader.send(batch) else queued
        target.append(batch.batch_id)
    return MarketCollectionResult(tuple(batches), tuple(accepted), tuple(queued))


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
            wencai_queries=args.wencai,
            include_candles=args.candles,
            include_auction=args.auction,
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
        collect_catalog_once(settings, plugin, uploader)
        planner = SubscriptionPlanner(max_codes=80)
        cloud_subscriptions = CloudSubscriptionProvider(
            client=uploader.client,
            planner=planner,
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
                return False
            result = collect_market_once(
                settings, plugin, uploader, codes=list(codes),
                wencai_queries=[], clock=lambda: datetime.now(timezone.utc),
            )
            uploader.flush()
            return all(
                uploader.spool.get(batch.batch_id) is None
                for batch in result.batches
            )

        realtime = RealtimeCollector(
            base_url=str(settings.plugin_base_url), token=settings.plugin_token,
            collector_id=settings.collector_id,
            plugin_version=settings.plugin_version, uploader=uploader,
            subscription_provider=subscriptions, rest_backfill=backfill,
        )
        asyncio.run(realtime.stream())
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
