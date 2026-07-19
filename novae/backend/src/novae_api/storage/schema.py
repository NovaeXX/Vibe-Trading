SCHEMA_VERSION = 6

SCHEMA_META_STATEMENT = """
CREATE TABLE IF NOT EXISTS schema_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
)
"""

MIGRATIONS: dict[int, tuple[str, ...]] = {
    1: (
        """
        CREATE TABLE IF NOT EXISTS jobs (
            id TEXT PRIMARY KEY,
            kind TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'succeeded', 'failed')),
            started_at TEXT,
            finished_at TEXT,
            error TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """,
        """
        CREATE UNIQUE INDEX IF NOT EXISTS uq_jobs_running_kind
        ON jobs(kind)
        WHERE status = 'running'
        """,
        """
        CREATE INDEX IF NOT EXISTS ix_jobs_kind_created_at
        ON jobs(kind, created_at DESC)
        """,
        """
        CREATE TABLE IF NOT EXISTS watchlists (
            id TEXT PRIMARY KEY,
            owner_id TEXT NOT NULL,
            name TEXT NOT NULL,
            market TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(owner_id, market, name)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS watchlist_items (
            watchlist_id TEXT NOT NULL REFERENCES watchlists(id) ON DELETE CASCADE,
            code TEXT NOT NULL,
            name TEXT NOT NULL,
            added_at TEXT NOT NULL,
            PRIMARY KEY (watchlist_id, code)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS report_versions (
            id TEXT PRIMARY KEY,
            owner_id TEXT NOT NULL,
            report_type TEXT NOT NULL,
            content_hash TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'succeeded', 'failed')),
            content_markdown TEXT,
            data_as_of TEXT NOT NULL,
            metadata_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL,
            UNIQUE(owner_id, report_type, content_hash)
        )
        """,
        """
        CREATE INDEX IF NOT EXISTS ix_report_versions_owner_created_at
        ON report_versions(owner_id, created_at DESC)
        """,
        """
        CREATE TABLE IF NOT EXISTS auth_sessions (
            id_hash TEXT PRIMARY KEY,
            owner_id TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            created_at TEXT NOT NULL,
            last_seen_at TEXT NOT NULL
        )
        """,
        """
        CREATE INDEX IF NOT EXISTS ix_auth_sessions_expires_at
        ON auth_sessions(expires_at)
        """,
        """
        CREATE TABLE IF NOT EXISTS cache_meta (
            cache_key TEXT PRIMARY KEY,
            source TEXT NOT NULL,
            as_of TEXT NOT NULL,
            trade_date TEXT NOT NULL,
            market_phase TEXT NOT NULL,
            expires_at TEXT,
            state TEXT NOT NULL,
            warnings_json TEXT NOT NULL DEFAULT '[]',
            updated_at TEXT NOT NULL
        )
        """,
    ),
    2: (
        """
        ALTER TABLE cache_meta
        ADD COLUMN payload_json TEXT
        """,
    ),
    3: (
        "ALTER TABLE auth_sessions ADD COLUMN scope TEXT NOT NULL DEFAULT 'owner'",
    ),
    4: (
        """
        CREATE TABLE watchlist_items_v4 (
            watchlist_id TEXT NOT NULL REFERENCES watchlists(id) ON DELETE CASCADE,
            market TEXT NOT NULL CHECK (market IN ('A', 'US', 'KR', 'JP')),
            symbol TEXT NOT NULL,
            name TEXT NOT NULL,
            added_at TEXT NOT NULL,
            PRIMARY KEY (watchlist_id, market, symbol)
        )
        """,
        """
        INSERT INTO watchlist_items_v4 (watchlist_id, market, symbol, name, added_at)
        SELECT watchlist_id, 'A', code, name, added_at FROM watchlist_items
        """,
        "DROP TABLE watchlist_items",
        "ALTER TABLE watchlist_items_v4 RENAME TO watchlist_items",
    ),
    5: (
        "ALTER TABLE report_versions ADD COLUMN content_json TEXT",
    ),
    6: (
        """
        CREATE TABLE portfolio_positions (
            id TEXT PRIMARY KEY,
            owner_id TEXT NOT NULL,
            market TEXT NOT NULL CHECK (market IN ('A', 'US', 'KR', 'JP')),
            symbol TEXT NOT NULL,
            name TEXT NOT NULL,
            quantity REAL NOT NULL CHECK (quantity > 0),
            average_cost REAL NOT NULL CHECK (average_cost > 0),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(owner_id, market, symbol)
        )
        """,
        """
        CREATE INDEX ix_portfolio_positions_owner_updated
        ON portfolio_positions(owner_id, updated_at DESC)
        """,
    ),
}
