import json
import sqlite3
from datetime import date, datetime, timezone
from typing import Any

from novae_api.models.auction import (
    AuctionDragonTigerState,
    AuctionObservation,
    AuctionObservationBreakdown,
    AuctionObservationTier,
)
from novae_api.models.common import RiskGate
from novae_api.storage.database import Database


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _storage_time(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("auction datetime must include timezone")
    return value.astimezone(timezone.utc).isoformat()


def _row_to_observation(row: sqlite3.Row) -> AuctionObservation:
    return AuctionObservation(
        id=row["id"],
        target_trade_date=date.fromisoformat(row["target_trade_date"]),
        source_trade_date=date.fromisoformat(row["source_trade_date"]),
        strategy_version=row["strategy_version"],
        candidate=json.loads(row["candidate_json"]),
        score=float(row["score"]),
        tier=AuctionObservationTier(row["tier"]),
        breakdown=AuctionObservationBreakdown.model_validate(
            json.loads(row["breakdown_json"])
        ),
        risk_gate=RiskGate(row["risk_gate"]),
        risk_flags=json.loads(row["risk_flags_json"]),
        dragon_tiger_state=AuctionDragonTigerState(row["dragon_tiger_state"]),
        evidence=json.loads(row["evidence_json"]),
        created_at=datetime.fromisoformat(row["created_at"]),
        updated_at=datetime.fromisoformat(row["updated_at"]),
    )


class AuctionObservationStore:
    """Persist and query next-session auction observation candidates."""

    def __init__(self, database: Database) -> None:
        """Initialize the store.

        Args:
            database: Initialized NOVAE SQLite database wrapper.
        """

        self._database = database

    def upsert_many(self, rows: list[AuctionObservation]) -> list[AuctionObservation]:
        """Persist observation rows using their date, code, and strategy identity.

        Args:
            rows: Observation rows to insert or update atomically.

        Returns:
            The normalized rows read back from storage.
        """

        stored: list[AuctionObservation] = []
        with self._database.transaction(immediate=True) as connection:
            for observation in rows:
                normalized_breakdown = observation.breakdown.model_copy(
                    update={"total": observation.score}
                )
                connection.execute(
                    """
                    INSERT INTO auction_observations (
                        id, target_trade_date, source_trade_date, code, exchange,
                        strategy_version, candidate_json, score, tier, breakdown_json,
                        risk_gate, risk_flags_json, dragon_tiger_state, evidence_json,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(target_trade_date, code, strategy_version) DO UPDATE SET
                        source_trade_date = excluded.source_trade_date,
                        exchange = excluded.exchange,
                        candidate_json = excluded.candidate_json,
                        score = excluded.score,
                        tier = excluded.tier,
                        breakdown_json = excluded.breakdown_json,
                        risk_gate = excluded.risk_gate,
                        risk_flags_json = excluded.risk_flags_json,
                        dragon_tiger_state = excluded.dragon_tiger_state,
                        evidence_json = excluded.evidence_json,
                        updated_at = excluded.updated_at
                    """,
                    (
                        observation.id,
                        observation.target_trade_date.isoformat(),
                        observation.source_trade_date.isoformat(),
                        observation.candidate.code,
                        observation.candidate.exchange,
                        observation.strategy_version,
                        _json(observation.candidate.model_dump(mode="json")),
                        observation.score,
                        observation.tier.value,
                        _json(normalized_breakdown.model_dump(mode="json")),
                        observation.risk_gate.value,
                        _json(observation.risk_flags),
                        observation.dragon_tiger_state.value,
                        _json(observation.evidence),
                        _storage_time(observation.created_at),
                        _storage_time(observation.updated_at),
                    ),
                )
                row = connection.execute(
                    """
                    SELECT * FROM auction_observations
                    WHERE target_trade_date = ? AND code = ? AND strategy_version = ?
                    """,
                    (
                        observation.target_trade_date.isoformat(),
                        observation.candidate.code,
                        observation.strategy_version,
                    ),
                ).fetchone()
                stored.append(_row_to_observation(row))
        return stored

    def has_completed_build(
        self,
        target_trade_date: date,
        strategy_version: str,
    ) -> bool:
        """Return whether this date and strategy has finished building, even if empty."""
        with self._database.connection() as connection:
            row = connection.execute(
                """
                SELECT 1 FROM auction_observation_builds
                WHERE target_trade_date = ? AND strategy_version = ?
                """,
                (target_trade_date.isoformat(), strategy_version),
            ).fetchone()
        return row is not None

    def record_completed_build(
        self,
        *,
        target_trade_date: date,
        source_trade_date: date,
        strategy_version: str,
        result_count: int,
        evidence: dict[str, Any],
        completed_at: datetime,
    ) -> None:
        """Persist a successful observation build, including a valid empty result."""
        with self._database.transaction(immediate=True) as connection:
            connection.execute(
                """
                INSERT INTO auction_observation_builds (
                    target_trade_date, source_trade_date, strategy_version,
                    result_count, evidence_json, completed_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(target_trade_date, strategy_version) DO UPDATE SET
                    source_trade_date = excluded.source_trade_date,
                    result_count = excluded.result_count,
                    evidence_json = excluded.evidence_json,
                    completed_at = excluded.completed_at
                """,
                (
                    target_trade_date.isoformat(),
                    source_trade_date.isoformat(),
                    strategy_version,
                    result_count,
                    _json(evidence),
                    _storage_time(completed_at),
                ),
            )

    def get_build_evidence(
        self,
        target_trade_date: date,
        strategy_version: str,
    ) -> dict[str, Any] | None:
        """Return persisted build evidence for diagnostics."""
        with self._database.connection() as connection:
            row = connection.execute(
                """
                SELECT evidence_json FROM auction_observation_builds
                WHERE target_trade_date = ? AND strategy_version = ?
                """,
                (target_trade_date.isoformat(), strategy_version),
            ).fetchone()
        return json.loads(row["evidence_json"]) if row is not None else None

    def list_for_date(
        self,
        target_trade_date: date,
        strategy_version: str,
    ) -> list[AuctionObservation]:
        """List a strategy's observation pool for one target trading date.

        Args:
            target_trade_date: Trading date for which the pool was prepared.
            strategy_version: Strategy identifier used to isolate result versions.

        Returns:
            Core rows followed by reserve rows, each ordered by descending score.
        """

        with self._database.connection() as connection:
            rows = connection.execute(
                """
                SELECT * FROM auction_observations
                WHERE target_trade_date = ? AND strategy_version = ?
                ORDER BY CASE tier WHEN 'core' THEN 0 ELSE 1 END, score DESC, code ASC
                """,
                (target_trade_date.isoformat(), strategy_version),
            ).fetchall()
        return [_row_to_observation(row) for row in rows]

    def find_latest_for_code(
        self,
        code: str,
        strategy_version: str,
    ) -> AuctionObservation | None:
        """Return the newest persisted observation for a code and strategy.

        Args:
            code: Six-digit A-share security code.
            strategy_version: Strategy identifier used to isolate result versions.

        Returns:
            The newest matching observation, or ``None`` when no row exists.
        """
        with self._database.connection() as connection:
            row = connection.execute(
                """
                SELECT * FROM auction_observations
                WHERE code = ? AND strategy_version = ?
                ORDER BY target_trade_date DESC, updated_at DESC
                LIMIT 1
                """,
                (code, strategy_version),
            ).fetchone()
        return _row_to_observation(row) if row is not None else None
