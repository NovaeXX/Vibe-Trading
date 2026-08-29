import sqlite3

import pytest
from pydantic import ValidationError

from novae_api.models.instruments import InstrumentId, MarketCode
from novae_api.storage.database import Database
from novae_api.storage.schema import (
    MIGRATIONS,
    SCHEMA_META_STATEMENT,
    SCHEMA_VERSION,
)
from novae_api.storage.watchlists import WatchlistStore

EXPECTED_TABLES = {
    "schema_meta",
    "jobs",
    "watchlists",
    "watchlist_items",
    "report_versions",
    "auth_sessions",
    "cache_meta",
    "portfolio_positions",
    "auction_signals",
    "auction_execution_events",
    "auction_outcomes",
    "auction_observations",
    "auction_observation_builds",
    "kline_collection_requests",
}


def database_at_version_two(tmp_path) -> Database:
    database = Database(tmp_path / "novae.db")
    with database.transaction(immediate=True) as connection:
        connection.execute(SCHEMA_META_STATEMENT)
        for version in (1, 2):
            for statement in MIGRATIONS[version]:
                connection.execute(statement)
        connection.execute(
            "INSERT INTO schema_meta (key, value) VALUES ('schema_version', '2')"
        )
        connection.execute(
            """
            INSERT INTO watchlists (id, owner_id, name, market, created_at, updated_at)
            VALUES ('watchlist-1', 'owner', 'default', 'A', '2026-07-12T10:00:00+08:00', '2026-07-12T10:00:00+08:00')
            """
        )
        connection.execute(
            """
            INSERT INTO watchlist_items (watchlist_id, code, name, added_at)
            VALUES ('watchlist-1', '600000', '浦发银行', '2026-07-12T10:00:00+08:00')
            """
        )
    return database


def test_instrument_id_keeps_market_and_symbol() -> None:
    instrument = InstrumentId(market=MarketCode.US, symbol="BRK.B")

    assert instrument.market is MarketCode.US
    assert instrument.symbol == "BRK.B"


@pytest.mark.parametrize(
    "market,symbol",
    [
        (MarketCode.A, ""),
        (MarketCode.A, "X" * 25),
        ("EU", "SAP"),
    ],
)
def test_instrument_id_rejects_invalid_values(market, symbol) -> None:
    with pytest.raises(ValidationError):
        InstrumentId(market=market, symbol=symbol)


def test_watchlist_store_maps_a_share_code_to_symbol(tmp_path) -> None:
    database = Database(tmp_path / "novae.db")
    database.initialize()
    store = WatchlistStore(database)

    item = store.add("owner", code="600000", name="浦发银行")

    with database.connection() as connection:
        row = connection.execute(
            "SELECT market, symbol FROM watchlist_items"
        ).fetchone()

    assert item.code == "600000"
    assert row is not None
    assert dict(row) == {"market": "A", "symbol": "600000"}


def test_database_initialization_enables_safety_pragmas(tmp_path) -> None:
    database = Database(tmp_path / "novae.db")
    database.initialize()

    with database.connection() as connection:
        journal_mode = connection.execute("PRAGMA journal_mode").fetchone()[0]
        foreign_keys = connection.execute("PRAGMA foreign_keys").fetchone()[0]
        busy_timeout = connection.execute("PRAGMA busy_timeout").fetchone()[0]

    assert journal_mode.lower() == "wal"
    assert foreign_keys == 1
    assert busy_timeout >= 5_000


def test_schema_migration_is_idempotent_and_enforces_foreign_keys(tmp_path) -> None:
    database = Database(tmp_path / "novae.db")
    database.initialize()
    database.initialize()

    with database.connection() as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        version = connection.execute(
            "SELECT value FROM schema_meta WHERE key = 'schema_version'"
        ).fetchone()[0]
        report_columns = {
            row[1]
            for row in connection.execute("PRAGMA table_info(report_versions)")
        }
        portfolio_columns = {
            row[1]
            for row in connection.execute("PRAGMA table_info(portfolio_positions)")
        }

        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """
                INSERT INTO watchlist_items (watchlist_id, market, symbol, name, added_at)
                VALUES ('missing', 'A', '600000', '浦发银行', '2026-07-12T10:00:00+08:00')
                """
            )

    assert EXPECTED_TABLES <= tables
    assert int(version) == SCHEMA_VERSION
    assert "content_json" in report_columns
    assert {
        "owner_id",
        "market",
        "symbol",
        "quantity",
        "average_cost",
    } <= portfolio_columns


def test_schema_migrates_version_eight_without_changing_auction_signals(tmp_path) -> None:
    database = Database(tmp_path / "novae.db")
    with database.transaction(immediate=True) as connection:
        connection.execute(SCHEMA_META_STATEMENT)
        for version in range(1, 9):
            for statement in MIGRATIONS[version]:
                connection.execute(statement)
        connection.execute(
            "INSERT INTO schema_meta (key, value) VALUES ('schema_version', '8')"
        )
        connection.execute(
            """
            INSERT INTO auction_signals (
                id, trade_date, code, exchange, name, strategy_version,
                score, formal_state, breakdown_json, final_auction_json,
                risk_gate, risk_flags_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "signal-1", "2026-08-04", "600000", "SH", "SPDB",
                "auction-board-v1.0.0", 74, "triggered", "{}", "null",
                "passed", "[]", "2026-08-04T08:00:00+00:00",
            ),
        )

    database.initialize()

    with database.connection() as connection:
        version = connection.execute(
            "SELECT value FROM schema_meta WHERE key = 'schema_version'"
        ).fetchone()[0]
        observation_table = connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'auction_observations'"
        ).fetchone()
        observation_lookup_index = connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'index' "
            "AND name = 'ix_auction_observations_code_strategy_latest'"
        ).fetchone()
        trade_table = connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' "
            "AND name = 'auction_simulated_trades'"
        ).fetchone()
        trade_event_table = connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' "
            "AND name = 'auction_trade_events'"
        ).fetchone()
        trade_state_index = connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'index' "
            "AND name = 'ix_auction_trades_version_state_entry'"
        ).fetchone()
        query_plan = connection.execute(
            "EXPLAIN QUERY PLAN "
            "SELECT * FROM auction_observations "
            "WHERE code = '600000' AND strategy_version = 'auction-board-v1.1.0' "
            "ORDER BY target_trade_date DESC, updated_at DESC LIMIT 1"
        ).fetchall()
        signal = connection.execute(
            "SELECT id, score FROM auction_signals WHERE id = 'signal-1'"
        ).fetchone()

    assert version == str(SCHEMA_VERSION)
    assert observation_table is not None
    assert observation_lookup_index is not None
    assert trade_table is not None
    assert trade_event_table is not None
    assert trade_state_index is not None
    assert "ix_auction_observations_code_strategy_latest" in " ".join(
        row[3] for row in query_plan
    )
    assert dict(signal) == {"id": "signal-1", "score": 74.0}


def test_schema_migrates_a_share_watchlist_items_to_market_symbol(tmp_path) -> None:
    database = database_at_version_two(tmp_path)
    database.initialize()

    with database.connection() as connection:
        row = connection.execute(
            "SELECT market, symbol, name FROM watchlist_items"
        ).fetchone()

    assert row is not None
    assert dict(row) == {"market": "A", "symbol": "600000", "name": "浦发银行"}


def test_schema_migration_preserves_execution_events_and_accepts_pending_orders(tmp_path) -> None:
    database = Database(tmp_path / "novae.db")
    with database.transaction(immediate=True) as connection:
        connection.execute(SCHEMA_META_STATEMENT)
        for version in range(1, 13):
            for statement in MIGRATIONS[version]:
                connection.execute(statement)
        connection.execute(
            "INSERT INTO schema_meta (key, value) VALUES ('schema_version', '12')"
        )
        connection.execute(
            """
            INSERT INTO auction_signals (
                id, trade_date, code, exchange, name, strategy_version,
                score, formal_state, breakdown_json, final_auction_json,
                risk_gate, risk_flags_json, created_at
            ) VALUES (
                'signal-1', '2026-08-12', '600000', 'SH', '浦发银行',
                'auction-board-v1.5.0', 76, 'triggered', '{}', 'null',
                'passed', '[]', '2026-08-12T01:25:00+00:00'
            )
            """
        )
        connection.execute(
            """
            INSERT INTO auction_execution_events (
                id, signal_id, state, source_timestamp, reference_price,
                reason, payload_json, created_at
            ) VALUES (
                'allow-1', 'signal-1', 'allow', '2026-08-12T01:30:00+00:00',
                10.2, '开盘确认', '{}', '2026-08-12T01:30:00+00:00'
            )
            """
        )

    database.initialize()

    with database.connection() as connection:
        preserved = connection.execute(
            "SELECT state, reference_price FROM auction_execution_events WHERE id = 'allow-1'"
        ).fetchone()
        connection.execute(
            """
            INSERT INTO auction_execution_events (
                id, signal_id, state, source_timestamp, reference_price,
                reason, payload_json, created_at
            ) VALUES (
                'pending-1', 'signal-1', 'pending_order', '2026-08-12T01:25:00+00:00',
                10.0, '模拟挂单', '{}', '2026-08-12T01:25:00+00:00'
            )
            """
        )

    assert dict(preserved) == {"state": "allow", "reference_price": 10.2}


def test_schema_migration_preserves_unknown_open_marks_and_backfills_closed_marks(tmp_path) -> None:
    database = Database(tmp_path / "novae.db")
    with database.transaction(immediate=True) as connection:
        connection.execute(SCHEMA_META_STATEMENT)
        for version in range(1, 15):
            for statement in MIGRATIONS[version]:
                connection.execute(statement)
        connection.execute(
            "INSERT INTO schema_meta (key, value) VALUES ('schema_version', '14')"
        )
        connection.executemany(
            """
            INSERT INTO auction_signals (
                id, trade_date, code, exchange, name, strategy_version,
                score, formal_state, breakdown_json, final_auction_json,
                risk_gate, risk_flags_json, created_at
            ) VALUES (?, '2026-08-14', ?, 'SH', ?, 'auction-board-v1.5.0',
                      80, 'triggered', '{}', 'null', 'passed', '[]',
                      '2026-08-14T01:25:00+00:00')
            """,
            (
                ("signal-open", "600001", "开放样本"),
                ("signal-closed", "600002", "卖出样本"),
            ),
        )
        connection.executemany(
            """
            INSERT INTO auction_simulated_trades (
                id, signal_id, strategy_version, code, exchange, name, state,
                entry_timestamp, entry_price, highest_price,
                exit_timestamp, exit_price, exit_reason, return_pct,
                created_at, updated_at
            ) VALUES (?, ?, 'auction-board-v1.5.0', ?, 'SH', ?, ?,
                      '2026-08-14T01:30:00+00:00', 10, 11,
                      ?, ?, ?, ?,
                      '2026-08-14T01:30:00+00:00', '2026-08-15T02:00:00+00:00')
            """,
            (
                ("trade-open", "signal-open", "600001", "开放样本", "open", None, None, None, None),
                ("trade-closed", "signal-closed", "600002", "卖出样本", "closed", "2026-08-15T02:00:00+00:00", 10.8, "止盈", 8.0),
            ),
        )

    database.initialize()

    with database.connection() as connection:
        rows = connection.execute(
            """
            SELECT id, mark_price, mark_return_pct, mark_timestamp
            FROM auction_simulated_trades
            ORDER BY id
            """
        ).fetchall()

    assert [dict(row) for row in rows] == [
        {
            "id": "trade-closed",
            "mark_price": 10.8,
            "mark_return_pct": 8.0,
            "mark_timestamp": "2026-08-15T02:00:00+00:00",
        },
        {
            "id": "trade-open",
            "mark_price": None,
            "mark_return_pct": None,
            "mark_timestamp": None,
        },
    ]


def test_schema_migration_adds_level2_without_losing_collector_batches(tmp_path) -> None:
    database = Database(tmp_path / "novae.db")
    with database.transaction(immediate=True) as connection:
        connection.execute(SCHEMA_META_STATEMENT)
        for version in range(1, 24):
            for statement in MIGRATIONS[version]:
                connection.execute(statement)
        connection.execute(
            "INSERT INTO schema_meta (key, value) VALUES ('schema_version', '23')"
        )
        connection.execute(
            """
            INSERT INTO collector_batches (
                batch_id, collector_id, dataset, captured_at, plugin_version,
                group_id, partition_name, part_index, part_count, trace_id,
                payload_sha256, payload_json, received_at
            ) VALUES (
                'old-collector-batch-1234', 'novae-windows-1', 'quote',
                '2026-08-27T07:00:00+00:00', '0.2.5', NULL, NULL, 0, 1,
                'trace-old', 'hash-old', '{}', '2026-08-27T07:00:01+00:00'
            )
            """
        )
        connection.execute(
            """
            INSERT INTO collector_batch_scopes (
                batch_id, dataset, scope_kind, scope_key
            ) VALUES ('old-collector-batch-1234', 'quote', 'symbol', '600000.SH')
            """
        )

    database.initialize()

    with database.connection() as connection:
        old_batch = connection.execute(
            "SELECT dataset FROM collector_batches WHERE batch_id = ?",
            ("old-collector-batch-1234",),
        ).fetchone()
        old_scope = connection.execute(
            "SELECT scope_key FROM collector_batch_scopes WHERE batch_id = ?",
            ("old-collector-batch-1234",),
        ).fetchone()
        connection.execute(
            """
            INSERT INTO collector_batches (
                batch_id, collector_id, dataset, captured_at, plugin_version,
                group_id, partition_name, part_index, part_count, trace_id,
                payload_sha256, payload_json, received_at
            ) VALUES (
                'new-level2-batch-1234', 'novae-windows-1', 'level2',
                '2026-08-28T01:25:00+00:00', '0.2.5', NULL, NULL, 0, 1,
                'trace-l2', 'hash-l2', '{}', '2026-08-28T01:25:01+00:00'
            )
            """
        )

    assert dict(old_batch) == {"dataset": "quote"}
    assert dict(old_scope) == {"scope_key": "600000.SH"}
