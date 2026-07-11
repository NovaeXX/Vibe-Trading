import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Generic, TypeVar

from pydantic import TypeAdapter

from novae_api.models.common import MarketPhase
from novae_api.providers.base import ProviderResult
from novae_api.storage.database import Database

DataT = TypeVar("DataT")
JSON_ADAPTER = TypeAdapter(Any)


@dataclass(frozen=True, slots=True)
class PersistedProviderResult(Generic[DataT]):
    result: ProviderResult[DataT]
    updated_at: datetime
    expires_at: datetime | None


def _aware_time(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("cached datetime must include timezone")
    return parsed


class CacheStore:
    def __init__(self, database: Database) -> None:
        self._database = database

    def put(
        self,
        cache_key: str,
        result: ProviderResult[Any],
        *,
        trade_date: date,
        market_phase: MarketPhase,
        updated_at: datetime,
        ttl_seconds: int,
    ) -> None:
        expires_at = updated_at + timedelta(seconds=ttl_seconds)
        payload = JSON_ADAPTER.dump_python(result.data, mode="json")
        with self._database.transaction(immediate=True) as connection:
            connection.execute(
                """
                INSERT INTO cache_meta (
                    cache_key, source, as_of, trade_date, market_phase, expires_at,
                    state, warnings_json, updated_at, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, 'cached', ?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET
                    source = excluded.source,
                    as_of = excluded.as_of,
                    trade_date = excluded.trade_date,
                    market_phase = excluded.market_phase,
                    expires_at = excluded.expires_at,
                    state = excluded.state,
                    warnings_json = excluded.warnings_json,
                    updated_at = excluded.updated_at,
                    payload_json = excluded.payload_json
                """,
                (
                    cache_key,
                    result.source,
                    result.as_of.isoformat(),
                    trade_date.isoformat(),
                    market_phase.value,
                    expires_at.isoformat(),
                    json.dumps(result.warnings, ensure_ascii=False),
                    updated_at.isoformat(),
                    json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
                ),
            )

    def get(
        self,
        cache_key: str,
        parser: Callable[[Any], DataT],
    ) -> PersistedProviderResult[DataT] | None:
        with self._database.connection() as connection:
            row = connection.execute(
                """
                SELECT source, as_of, expires_at, warnings_json, updated_at, payload_json
                FROM cache_meta
                WHERE cache_key = ?
                """,
                (cache_key,),
            ).fetchone()
        if row is None or row["payload_json"] is None:
            return None
        try:
            data = parser(json.loads(row["payload_json"]))
            warnings = tuple(json.loads(row["warnings_json"]))
            result = ProviderResult(
                source=row["source"],
                as_of=_aware_time(row["as_of"]),
                data=data,
                warnings=warnings,
            )
            return PersistedProviderResult(
                result=result,
                updated_at=_aware_time(row["updated_at"]),
                expires_at=(
                    _aware_time(row["expires_at"]) if row["expires_at"] else None
                ),
            )
        except (TypeError, ValueError, json.JSONDecodeError):
            return None
