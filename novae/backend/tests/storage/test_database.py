import sqlite3

import pytest

from novae_api.storage.database import Database
from novae_api.storage.schema import SCHEMA_VERSION

EXPECTED_TABLES = {
    "schema_meta",
    "jobs",
    "watchlists",
    "watchlist_items",
    "report_versions",
    "auth_sessions",
    "cache_meta",
}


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

        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """
                INSERT INTO watchlist_items (watchlist_id, code, name, added_at)
                VALUES ('missing', '600000', '浦发银行', '2026-07-12T10:00:00+08:00')
                """
            )

    assert EXPECTED_TABLES <= tables
    assert int(version) == SCHEMA_VERSION
