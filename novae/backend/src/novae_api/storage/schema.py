SCHEMA_VERSION = 15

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
    7: (
        """
        CREATE TABLE auction_signals (
            id TEXT PRIMARY KEY,
            trade_date TEXT NOT NULL,
            code TEXT NOT NULL,
            exchange TEXT NOT NULL CHECK (exchange IN ('SH', 'SZ')),
            name TEXT NOT NULL,
            strategy_version TEXT NOT NULL,
            score REAL NOT NULL CHECK (score >= 0 AND score <= 100),
            formal_state TEXT NOT NULL CHECK (
                formal_state IN (
                    'triggered', 'confirm_open', 'weak', 'blocked',
                    'untradeable', 'incomplete'
                )
            ),
            breakdown_json TEXT NOT NULL,
            final_auction_json TEXT NOT NULL,
            risk_gate TEXT NOT NULL CHECK (risk_gate IN ('passed', 'caution', 'blocked')),
            risk_flags_json TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL,
            UNIQUE(trade_date, code, strategy_version)
        )
        """,
        """
        CREATE INDEX ix_auction_signals_version_date
        ON auction_signals(strategy_version, trade_date DESC, score DESC)
        """,
        """
        CREATE TABLE auction_execution_events (
            id TEXT PRIMARY KEY,
            signal_id TEXT NOT NULL REFERENCES auction_signals(id) ON DELETE CASCADE,
            state TEXT NOT NULL CHECK (state IN ('allow', 'wait', 'cancel', 'untradeable')),
            source_timestamp TEXT NOT NULL,
            reference_price REAL CHECK (reference_price IS NULL OR reference_price > 0),
            reason TEXT NOT NULL,
            payload_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL
        )
        """,
        """
        CREATE INDEX ix_auction_execution_signal_time
        ON auction_execution_events(signal_id, source_timestamp ASC)
        """,
        """
        CREATE TABLE auction_outcomes (
            signal_id TEXT PRIMARY KEY REFERENCES auction_signals(id) ON DELETE CASCADE,
            executable INTEGER NOT NULL CHECK (executable IN (0, 1)),
            exclusion_reason TEXT,
            entry_timestamp TEXT,
            entry_price REAL CHECK (entry_price IS NULL OR entry_price > 0),
            return_1d REAL,
            return_3d REAL,
            return_5d REAL,
            max_favorable_1d REAL,
            max_adverse_1d REAL,
            next_day_limit_up INTEGER CHECK (next_day_limit_up IS NULL OR next_day_limit_up IN (0, 1)),
            completed_at TEXT NOT NULL
        )
        """,
    ),
    8: (
        "ALTER TABLE auction_outcomes ADD COLUMN baseline_open_price REAL",
        "ALTER TABLE auction_outcomes ADD COLUMN baseline_return_1d REAL",
        "ALTER TABLE auction_outcomes ADD COLUMN baseline_return_3d REAL",
        "ALTER TABLE auction_outcomes ADD COLUMN baseline_return_5d REAL",
    ),
    9: (
        """
        CREATE TABLE auction_observations (
            id TEXT NOT NULL,
            target_trade_date TEXT NOT NULL,
            source_trade_date TEXT NOT NULL,
            code TEXT NOT NULL,
            exchange TEXT NOT NULL CHECK (exchange IN ('SH', 'SZ')),
            strategy_version TEXT NOT NULL,
            candidate_json TEXT NOT NULL,
            score REAL NOT NULL CHECK (score >= 0 AND score <= 100),
            tier TEXT NOT NULL CHECK (tier IN ('core', 'reserve')),
            breakdown_json TEXT NOT NULL,
            risk_gate TEXT NOT NULL CHECK (risk_gate IN ('passed', 'caution', 'blocked')),
            risk_flags_json TEXT NOT NULL DEFAULT '[]',
            dragon_tiger_state TEXT NOT NULL CHECK (
                dragon_tiger_state IN ('verified_not_listed', 'verified_listed', 'unverified')
            ),
            evidence_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (target_trade_date, code, strategy_version)
        )
        """,
        """
        CREATE INDEX ix_auction_observations_date_version_tier_score
        ON auction_observations(target_trade_date, strategy_version, tier, score DESC, code ASC)
        """,
    ),
    10: (
        """
        CREATE INDEX ix_auction_observations_code_strategy_latest
        ON auction_observations(
            code,
            strategy_version,
            target_trade_date DESC,
            updated_at DESC
        )
        """,
    ),
    11: (
        "ALTER TABLE auction_outcomes ADD COLUMN exit_timestamp TEXT",
        "ALTER TABLE auction_outcomes ADD COLUMN exit_price REAL",
        "ALTER TABLE auction_outcomes ADD COLUMN exit_reason TEXT",
    ),
    12: (
        """
        CREATE TABLE auction_simulated_trades (
            id TEXT PRIMARY KEY,
            signal_id TEXT NOT NULL UNIQUE REFERENCES auction_signals(id) ON DELETE CASCADE,
            strategy_version TEXT NOT NULL,
            code TEXT NOT NULL,
            exchange TEXT NOT NULL CHECK (exchange IN ('SH', 'SZ')),
            name TEXT NOT NULL,
            state TEXT NOT NULL CHECK (state IN ('open', 'exit_pending', 'closed')),
            entry_timestamp TEXT NOT NULL,
            entry_price REAL NOT NULL CHECK (entry_price > 0),
            highest_price REAL NOT NULL CHECK (highest_price > 0),
            weakness_confirmations INTEGER NOT NULL DEFAULT 0 CHECK (
                weakness_confirmations >= 0 AND weakness_confirmations <= 2
            ),
            pending_exit_reason TEXT,
            exit_timestamp TEXT,
            exit_price REAL CHECK (exit_price IS NULL OR exit_price > 0),
            exit_reason TEXT,
            return_pct REAL,
            holding_trade_days INTEGER NOT NULL DEFAULT 0 CHECK (holding_trade_days >= 0),
            last_evaluated_at TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """,
        """
        CREATE INDEX ix_auction_trades_version_state_entry
        ON auction_simulated_trades(strategy_version, state, entry_timestamp DESC)
        """,
        """
        CREATE TABLE auction_trade_events (
            id TEXT PRIMARY KEY,
            trade_id TEXT NOT NULL REFERENCES auction_simulated_trades(id) ON DELETE CASCADE,
            kind TEXT NOT NULL CHECK (kind IN ('entry', 'hold', 'exit_pending', 'exit')),
            source_timestamp TEXT NOT NULL,
            reference_price REAL CHECK (reference_price IS NULL OR reference_price > 0),
            reason TEXT NOT NULL,
            evidence_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL,
            UNIQUE(trade_id, kind, source_timestamp, reason)
        )
        """,
        """
        CREATE INDEX ix_auction_trade_events_trade_time
        ON auction_trade_events(trade_id, source_timestamp ASC)
        """,
    ),
    13: (
        "ALTER TABLE auction_execution_events RENAME TO auction_execution_events_legacy",
        """
        CREATE TABLE auction_execution_events (
            id TEXT PRIMARY KEY,
            signal_id TEXT NOT NULL REFERENCES auction_signals(id) ON DELETE CASCADE,
            state TEXT NOT NULL CHECK (
                state IN ('pending_order', 'allow', 'wait', 'cancel', 'untradeable')
            ),
            source_timestamp TEXT NOT NULL,
            reference_price REAL CHECK (reference_price IS NULL OR reference_price > 0),
            reason TEXT NOT NULL,
            payload_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL
        )
        """,
        """
        INSERT INTO auction_execution_events (
            id, signal_id, state, source_timestamp, reference_price,
            reason, payload_json, created_at
        )
        SELECT
            id, signal_id, state, source_timestamp, reference_price,
            reason, payload_json, created_at
        FROM auction_execution_events_legacy
        """,
        "DROP TABLE auction_execution_events_legacy",
        """
        CREATE INDEX ix_auction_execution_signal_time
        ON auction_execution_events(signal_id, source_timestamp ASC)
        """,
    ),
    14: (
        """
        CREATE TABLE auction_observation_builds (
            target_trade_date TEXT NOT NULL,
            source_trade_date TEXT NOT NULL,
            strategy_version TEXT NOT NULL,
            result_count INTEGER NOT NULL CHECK (result_count >= 0),
            evidence_json TEXT NOT NULL DEFAULT '{}',
            completed_at TEXT NOT NULL,
            PRIMARY KEY (target_trade_date, strategy_version)
        )
        """,
    ),
    15: (
        "ALTER TABLE auction_simulated_trades ADD COLUMN mark_price REAL CHECK (mark_price IS NULL OR mark_price > 0)",
        "ALTER TABLE auction_simulated_trades ADD COLUMN mark_return_pct REAL",
        "ALTER TABLE auction_simulated_trades ADD COLUMN mark_timestamp TEXT",
        """
        UPDATE auction_simulated_trades
        SET mark_price = exit_price,
            mark_return_pct = return_pct,
            mark_timestamp = exit_timestamp
        WHERE state = 'closed'
        """,
    ),
}
