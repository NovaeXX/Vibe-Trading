"""A-stock-data primary loader for China A-share OHLCV.

This loader is a thin runtime adapter around the upstream a-stock-data source
priority: prefer 通达信/mootdx and Tencent for quote bars, then fall through to
Eastmoney and the project's other A-share loaders. It keeps one user-facing
source name (``a_stock_data``) while reusing the existing normalized loader
contracts and throttled provider clients.
"""

from __future__ import annotations

import logging
from typing import Dict, List, Optional

import pandas as pd

from backtest.loaders.base import validate_date_range
from backtest.loaders.registry import LOADER_REGISTRY, register

logger = logging.getLogger(__name__)

_A_STOCK_PRIORITY = (
    "mootdx",
    "tencent",
    "eastmoney",
    "baostock",
    "akshare",
    "tushare",
    "local",
)


def _is_a_share(code: str) -> bool:
    upper = code.upper()
    return upper.endswith((".SZ", ".SH", ".BJ")) or (len(code) == 6 and code.isdigit())


@register
class DataLoader:
    """A-share OHLCV loader following a-stock-data source priority."""

    name = "a_stock_data"
    markets = {"a_share"}
    requires_auth = False

    def is_available(self) -> bool:
        """Available when at least one configured A-share provider is available."""
        return any(True for _ in self._available_provider_classes())

    def fetch(
        self,
        codes: List[str],
        start_date: str,
        end_date: str,
        *,
        interval: str = "1D",
        fields: Optional[List[str]] = None,
    ) -> Dict[str, pd.DataFrame]:
        validate_date_range(start_date, end_date)

        remaining = [code for code in codes if _is_a_share(code)]
        result: Dict[str, pd.DataFrame] = {}
        if not remaining:
            return result

        for provider_name, provider_cls in self._available_provider_classes():
            try:
                loader = provider_cls()
                fetched = loader.fetch(
                    remaining,
                    start_date,
                    end_date,
                    interval=interval,
                    fields=fields,
                )
            except Exception as exc:  # noqa: BLE001 - one provider should not stop fallback
                logger.warning("a_stock_data provider %s failed: %s", provider_name, exc)
                continue

            for code in list(remaining):
                df = fetched.get(code) if isinstance(fetched, dict) else None
                if df is not None and not df.empty:
                    result[code] = df
                    remaining.remove(code)
            if not remaining:
                break

        if remaining:
            logger.warning("a_stock_data unresolved symbols after fallback: %s", remaining)
        return result

    def _available_provider_classes(self):
        for provider_name in _A_STOCK_PRIORITY:
            provider_cls = LOADER_REGISTRY.get(provider_name)
            if provider_cls is None or provider_cls is DataLoader:
                continue
            try:
                loader = provider_cls()
            except Exception as exc:
                logger.debug("a_stock_data provider %s could not construct: %s", provider_name, exc)
                continue
            try:
                if loader.is_available():
                    yield provider_name, provider_cls
            except Exception as exc:  # noqa: BLE001 - keep fallback chain alive
                logger.debug("a_stock_data provider %s availability failed: %s", provider_name, exc)
