from datetime import date, datetime, timezone
import json

from novae_api.models.market import WencaiSnapshot
from novae_api.models.quant_strategy import (
    STRATEGY_VERSION,
    QuantCandidate,
    QuantCandidateRun,
)
from novae_api.storage.database import Database


class QuantCandidateStore:
    def __init__(self, database: Database) -> None:
        self.database = database

    def run_for(
        self, signal_date: date, *, strategy_version: str = STRATEGY_VERSION
    ) -> QuantCandidateRun | None:
        with self.database.connection() as connection:
            row = connection.execute(
                """
                SELECT payload_json FROM quant_candidate_runs
                WHERE strategy_version = ? AND signal_date = ?
                """,
                (strategy_version, signal_date.isoformat()),
            ).fetchone()
        return (
            QuantCandidateRun.model_validate_json(row["payload_json"])
            if row is not None else None
        )

    def candidate(self, candidate_id: str) -> QuantCandidate:
        """Read one frozen candidate by its immutable identifier."""
        with self.database.connection() as connection:
            row = connection.execute(
                "SELECT payload_json FROM quant_candidates WHERE id = ?",
                (candidate_id,),
            ).fetchone()
        if row is None:
            raise LookupError(candidate_id)
        return QuantCandidate.model_validate_json(row["payload_json"])

    def candidates_for(
        self, signal_date: date, *, strategy_version: str = STRATEGY_VERSION
    ) -> list[QuantCandidate] | None:
        run = self.run_for(signal_date, strategy_version=strategy_version)
        if run is None:
            return None
        with self.database.connection() as connection:
            rows = connection.execute(
                """
                SELECT payload_json FROM quant_candidates
                WHERE run_id = ?
                ORDER BY score DESC, amount DESC, full_code ASC, account ASC
                """,
                (run.id,),
            ).fetchall()
        return [
            QuantCandidate.model_validate_json(row["payload_json"])
            for row in rows
        ]

    def freeze(
        self,
        run: QuantCandidateRun,
        candidates: list[QuantCandidate],
        *,
        wencai: WencaiSnapshot | None,
        operation_claim=None,
    ) -> list[QuantCandidate]:
        with self.database.transaction(immediate=True) as connection:
            if operation_claim is not None:
                row = connection.execute(
                    """
                    SELECT 1 FROM quant_runtime_operations
                    WHERE strategy_version = ? AND phase = ? AND trade_date = ?
                      AND owner_id = ? AND lease_generation = ?
                      AND state = 'started' AND lease_until > ?
                    """,
                    (
                        operation_claim.strategy_version,
                        operation_claim.phase,
                        operation_claim.trade_date.isoformat(),
                        operation_claim.owner_id,
                        operation_claim.lease_generation,
                        datetime.now(timezone.utc).isoformat(),
                    ),
                ).fetchone()
                if row is None:
                    raise RuntimeError("stale candidate-freeze operation claim")
            existing = connection.execute(
                """
                SELECT id FROM quant_candidate_runs
                WHERE strategy_version = ? AND signal_date = ?
                """,
                (run.strategy_version, run.signal_date.isoformat()),
            ).fetchone()
            if existing is not None:
                rows = connection.execute(
                    """
                    SELECT payload_json FROM quant_candidates
                    WHERE run_id = ?
                    ORDER BY score DESC, amount DESC, full_code ASC, account ASC
                    """,
                    (existing["id"],),
                ).fetchall()
                return [
                    QuantCandidate.model_validate_json(row["payload_json"])
                    for row in rows
                ]

            if wencai is not None:
                if run.wencai_snapshot_id is None:
                    raise ValueError("Wencai payload requires a snapshot ID")
                connection.execute(
                    """
                    INSERT INTO wencai_snapshots (
                        id, query_text, signal_date, source_timestamp,
                        freshness, payload_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        run.wencai_snapshot_id,
                        wencai.query_text,
                        wencai.signal_date.isoformat(),
                        wencai.source_timestamp.isoformat(),
                        wencai.freshness,
                        wencai.model_dump_json(),
                        run.created_at.isoformat(),
                    ),
                )
            connection.execute(
                """
                INSERT INTO quant_candidate_runs (
                    id, strategy_version, signal_date,
                    security_master_snapshot_id, bar_content_sha256,
                    wencai_snapshot_id, wencai_state, inputs_json,
                    payload_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run.id,
                    run.strategy_version,
                    run.signal_date.isoformat(),
                    run.security_master_snapshot_id,
                    run.bar_content_sha256,
                    run.wencai_snapshot_id,
                    run.wencai_state,
                    json.dumps(run.inputs, ensure_ascii=False, sort_keys=True),
                    run.model_dump_json(),
                    run.created_at.isoformat(),
                ),
            )
            for candidate in candidates:
                if (
                    candidate.input_snapshot_id != run.id
                    or candidate.signal_date != run.signal_date
                    or candidate.strategy_version != run.strategy_version
                ):
                    raise ValueError("candidate does not belong to frozen run")
                connection.execute(
                    """
                    INSERT INTO quant_candidates (
                        id, run_id, strategy_version, account, signal_date,
                        full_code, score, amount, payload_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        candidate.id,
                        run.id,
                        candidate.strategy_version,
                        candidate.account.value,
                        candidate.signal_date.isoformat(),
                        candidate.full_code,
                        candidate.score,
                        candidate.amount,
                        candidate.model_dump_json(),
                        candidate.created_at.isoformat(),
                    ),
                )
        return candidates
