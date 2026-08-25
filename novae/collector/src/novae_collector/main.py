import argparse
from datetime import datetime, timezone
import json
import time

from novae_collector.catalog import CatalogCollector, CatalogSyncResult
from novae_collector.config import CollectorSettings
from novae_collector.spool import Spool
from novae_collector.ths_client import TonghuasunClient
from novae_collector.uploader import BatchUploader


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="novae-collector")
    parser.add_argument("command", choices=("run", "once", "health"))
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
