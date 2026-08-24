import argparse
import json
import time

from novae_collector.config import CollectorSettings
from novae_collector.spool import Spool
from novae_collector.ths_client import TonghuasunClient
from novae_collector.uploader import BatchUploader


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="novae-collector")
    parser.add_argument("command", choices=("run", "once", "health"))
    return parser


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
    if args.command == "once":
        uploader.flush()
        return 0
    while True:
        uploader.flush()
        time.sleep(1)


if __name__ == "__main__":
    raise SystemExit(main())
