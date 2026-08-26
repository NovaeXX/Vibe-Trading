import argparse
from datetime import date, datetime
import sys
from typing import Any, Callable

from novae_api.config import get_settings
from novae_api.services.quant_runtime import create_quant_runtime
from novae_api.services.trading_calendar import ChinaTradingCalendar, SHANGHAI_TZ


PHASE_METHODS = {
    "open": "run_open",
    "close": "run_close",
    "day-end": "run_day_end",
}


def execute_phase(
    phase: str,
    trade_date: date,
    *,
    settings=None,
    calendar=None,
    runtime_factory: Callable[..., Any] = create_quant_runtime,
):
    """Run one idempotent simulation phase, or skip a mainland holiday."""
    current_settings = settings or get_settings()
    if not current_settings.quant_runtime_enabled:
        raise RuntimeError("quant runtime is not enabled")
    if not current_settings.quant_shadow_mode:
        raise RuntimeError("quant runtime must remain in shadow mode")
    if phase not in PHASE_METHODS:
        raise ValueError(f"unsupported quant phase: {phase}")
    trading_calendar = calendar or ChinaTradingCalendar()
    if not trading_calendar.is_trading_day(trade_date):
        return None
    runtime = runtime_factory(
        database_path=current_settings.database_path,
        strategy_version=current_settings.quant_strategy_version,
        shadow_mode=current_settings.quant_shadow_mode,
    )
    return getattr(runtime, PHASE_METHODS[phase])(trade_date)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="novae-quant-phase")
    parser.add_argument("phase", choices=tuple(PHASE_METHODS))
    parser.add_argument(
        "--trade-date",
        type=date.fromisoformat,
        default=None,
        help="A股交易日，格式 YYYY-MM-DD；默认使用上海当天日期",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    trade_date = args.trade_date or datetime.now(SHANGHAI_TZ).date()
    try:
        result = execute_phase(args.phase, trade_date)
    except Exception as error:
        message = str(error).strip() or error.__class__.__name__
        print(f"NOVAE 量化阶段失败：{message}", file=sys.stderr)
        return 1
    if result is None:
        print(f"NOVAE 量化阶段跳过：{trade_date.isoformat()} 不是A股交易日")
        return 0
    print(result.model_dump_json(by_alias=True))
    return 2 if result.degraded else 0


if __name__ == "__main__":
    raise SystemExit(main())
