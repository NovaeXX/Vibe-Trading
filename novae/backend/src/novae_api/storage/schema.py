SCHEMA_VERSION = 26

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
    16: (
        """
        CREATE TABLE collector_nonces (
            collector_id TEXT NOT NULL,
            nonce TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            PRIMARY KEY (collector_id, nonce)
        )
        """,
        """
        CREATE TABLE collector_batches (
            batch_id TEXT PRIMARY KEY,
            collector_id TEXT NOT NULL,
            dataset TEXT NOT NULL CHECK (
                dataset IN ('security_master','quote','candle','wencai','auction','realtime')
            ),
            captured_at TEXT NOT NULL,
            plugin_version TEXT NOT NULL,
            group_id TEXT,
            partition_name TEXT,
            part_index INTEGER NOT NULL,
            part_count INTEGER NOT NULL,
            trace_id TEXT NOT NULL,
            payload_sha256 TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            received_at TEXT NOT NULL
        )
        """,
        """
        CREATE INDEX ix_collector_batches_dataset_captured
        ON collector_batches(dataset, captured_at DESC)
        """,
    ),
    17: (
        """
        CREATE TABLE security_master_snapshots (
            snapshot_id TEXT PRIMARY KEY,
            captured_at TEXT NOT NULL,
            source TEXT NOT NULL,
            plugin_version TEXT NOT NULL,
            complete INTEGER NOT NULL CHECK (complete IN (0, 1)),
            partition_report_json TEXT NOT NULL,
            record_count INTEGER NOT NULL,
            content_sha256 TEXT NOT NULL,
            published_at TEXT
        )
        """,
        """
        CREATE TABLE security_master_records (
            snapshot_id TEXT NOT NULL REFERENCES security_master_snapshots(snapshot_id) ON DELETE CASCADE,
            full_code TEXT NOT NULL,
            name TEXT NOT NULL,
            host_market_code TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            PRIMARY KEY (snapshot_id, full_code)
        )
        """,
        """
        CREATE INDEX ix_security_master_published
        ON security_master_snapshots(published_at DESC)
        """,
    ),
    18: (
        """
        CREATE TABLE collector_batch_scopes (
            batch_id TEXT NOT NULL REFERENCES collector_batches(batch_id) ON DELETE CASCADE,
            dataset TEXT NOT NULL,
            scope_kind TEXT NOT NULL CHECK (
                scope_kind IN ('symbol', 'query', 'query_date')
            ),
            scope_key TEXT NOT NULL,
            PRIMARY KEY (batch_id, scope_kind, scope_key)
        )
        """,
        """
        INSERT OR IGNORE INTO collector_batch_scopes (
            batch_id, dataset, scope_kind, scope_key
        )
        SELECT batch.batch_id, batch.dataset, 'symbol',
               trim(json_extract(item.value, '$.security.fullCode'))
        FROM collector_batches AS batch,
             json_each(batch.payload_json, '$.items') AS item
        WHERE trim(coalesce(
            json_extract(item.value, '$.security.fullCode'), ''
        )) != ''
        """,
        """
        INSERT OR IGNORE INTO collector_batch_scopes (
            batch_id, dataset, scope_kind, scope_key
        )
        SELECT batch.batch_id, batch.dataset, 'query',
               trim(json_extract(item.value, '$.queryText'))
        FROM collector_batches AS batch,
             json_each(batch.payload_json, '$.items') AS item
        WHERE batch.dataset = 'wencai'
          AND trim(coalesce(json_extract(item.value, '$.queryText'), '')) != ''
        """,
        """
        INSERT OR IGNORE INTO collector_batch_scopes (
            batch_id, dataset, scope_kind, scope_key
        )
        SELECT batch.batch_id, batch.dataset, 'query_date',
               date(batch.captured_at, '+8 hours') || '|' ||
               trim(json_extract(item.value, '$.queryText'))
        FROM collector_batches AS batch,
             json_each(batch.payload_json, '$.items') AS item
        WHERE batch.dataset = 'wencai'
          AND trim(coalesce(json_extract(item.value, '$.queryText'), '')) != ''
        """,
        """
        CREATE INDEX ix_collector_batch_scopes_lookup
        ON collector_batch_scopes(dataset, scope_kind, scope_key, batch_id)
        """,
    ),
    19: (
        """
        CREATE TABLE wencai_snapshots (
            id TEXT PRIMARY KEY,
            query_text TEXT NOT NULL,
            signal_date TEXT NOT NULL,
            source_timestamp TEXT NOT NULL,
            freshness TEXT NOT NULL CHECK (freshness IN ('fresh','stale','unknown')),
            payload_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE quant_candidate_runs (
            id TEXT PRIMARY KEY,
            strategy_version TEXT NOT NULL,
            signal_date TEXT NOT NULL,
            security_master_snapshot_id TEXT NOT NULL,
            bar_content_sha256 TEXT NOT NULL,
            wencai_snapshot_id TEXT REFERENCES wencai_snapshots(id),
            wencai_state TEXT NOT NULL CHECK (
                wencai_state IN ('available','unavailable','disabled')
            ),
            inputs_json TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(strategy_version, signal_date)
        )
        """,
        """
        CREATE TABLE quant_candidates (
            id TEXT PRIMARY KEY,
            run_id TEXT NOT NULL REFERENCES quant_candidate_runs(id),
            strategy_version TEXT NOT NULL,
            account TEXT NOT NULL CHECK (
                account IN ('rsi','market_stabilization','composite_69')
            ),
            signal_date TEXT NOT NULL,
            full_code TEXT NOT NULL,
            score REAL NOT NULL,
            amount REAL NOT NULL,
            payload_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(strategy_version, account, signal_date, full_code)
        )
        """,
        """
        CREATE INDEX ix_quant_candidates_run_rank
        ON quant_candidates(run_id, score DESC, amount DESC, full_code ASC)
        """,
    ),
    20: (
        """
        CREATE TABLE strategy_accounts (
            account TEXT NOT NULL,
            strategy_version TEXT NOT NULL,
            cash_cents INTEGER NOT NULL CHECK (cash_cents >= 0),
            initial_cash_cents INTEGER NOT NULL CHECK (initial_cash_cents > 0),
            config_json TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (account, strategy_version)
        )
        """,
        """
        CREATE TABLE simulation_intents (
            id TEXT PRIMARY KEY,
            candidate_id TEXT NOT NULL REFERENCES quant_candidates(id),
            lot_id TEXT,
            account TEXT NOT NULL,
            strategy_version TEXT NOT NULL,
            full_code TEXT NOT NULL,
            side TEXT NOT NULL CHECK (side IN ('buy','sell')),
            state TEXT NOT NULL CHECK (
                state IN ('pending','filled','blocked','expired','deferred_exit')
            ),
            requested_quantity INTEGER NOT NULL CHECK (requested_quantity > 0),
            trigger_at TEXT NOT NULL,
            reason TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (account, strategy_version)
                REFERENCES strategy_accounts(account, strategy_version)
        )
        """,
        """
        CREATE TABLE simulation_fills (
            id TEXT PRIMARY KEY,
            intent_id TEXT NOT NULL REFERENCES simulation_intents(id),
            lot_id TEXT NOT NULL REFERENCES simulation_lots(id)
                DEFERRABLE INITIALLY DEFERRED,
            account TEXT NOT NULL,
            strategy_version TEXT NOT NULL,
            full_code TEXT NOT NULL,
            side TEXT NOT NULL CHECK (side IN ('buy','sell')),
            quantity INTEGER NOT NULL CHECK (quantity > 0),
            price_micros INTEGER NOT NULL CHECK (price_micros > 0),
            fee_cents INTEGER NOT NULL CHECK (fee_cents >= 0),
            trade_date TEXT NOT NULL,
            source_timestamp TEXT NOT NULL,
            provenance_json TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            content_sha256 TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY (account, strategy_version)
                REFERENCES strategy_accounts(account, strategy_version)
        )
        """,
        """
        CREATE TABLE simulation_lots (
            id TEXT PRIMARY KEY,
            candidate_id TEXT NOT NULL REFERENCES quant_candidates(id),
            account TEXT NOT NULL,
            strategy_version TEXT NOT NULL,
            full_code TEXT NOT NULL,
            entry_fill_id TEXT NOT NULL UNIQUE REFERENCES simulation_fills(id),
            quantity INTEGER NOT NULL CHECK (quantity >= 0),
            sellable_quantity INTEGER NOT NULL CHECK (
                sellable_quantity >= 0 AND sellable_quantity <= quantity
            ),
            entry_trade_date TEXT NOT NULL,
            entry_price_micros INTEGER NOT NULL CHECK (entry_price_micros > 0),
            signal_atr_micros INTEGER NOT NULL CHECK (signal_atr_micros > 0),
            stop_price_micros INTEGER NOT NULL CHECK (stop_price_micros > 0),
            target_price_micros INTEGER NOT NULL CHECK (target_price_micros > 0),
            holding_sessions INTEGER NOT NULL CHECK (holding_sessions >= 0),
            payload_json TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (account, strategy_version)
                REFERENCES strategy_accounts(account, strategy_version)
        )
        """,
        """
        CREATE TABLE simulation_adjustments (
            id TEXT PRIMARY KEY,
            lot_id TEXT REFERENCES simulation_lots(id),
            source_event TEXT NOT NULL,
            old_quantity INTEGER,
            new_quantity INTEGER,
            old_reference_price_micros INTEGER,
            new_reference_price_micros INTEGER,
            cash_delta_cents INTEGER NOT NULL DEFAULT 0,
            payload_json TEXT NOT NULL,
            content_sha256 TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE simulation_daily_equity (
            account TEXT NOT NULL,
            strategy_version TEXT NOT NULL,
            trade_date TEXT NOT NULL,
            cash_cents INTEGER NOT NULL,
            market_value_cents INTEGER NOT NULL,
            equity_cents INTEGER NOT NULL,
            payload_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            PRIMARY KEY (account, strategy_version, trade_date),
            FOREIGN KEY (account, strategy_version)
                REFERENCES strategy_accounts(account, strategy_version)
        )
        """,
        """
        CREATE INDEX ix_simulation_intents_account_state
        ON simulation_intents(account, strategy_version, state, trigger_at)
        """,
        """
        CREATE INDEX ix_simulation_lots_account_open
        ON simulation_lots(account, strategy_version, quantity, full_code)
        """,
        """
        CREATE INDEX ix_simulation_fills_account_date
        ON simulation_fills(account, strategy_version, trade_date, side)
        """,
    ),
    21: (
        """
        UPDATE simulation_lots
        SET holding_sessions = 1,
            payload_json = json_set(payload_json, '$.holding_sessions', 1)
        WHERE holding_sessions = 0
        """,
    ),
    22: (
        """
        CREATE TABLE quant_runtime_operations (
            strategy_version TEXT NOT NULL,
            phase TEXT NOT NULL CHECK (
                phase IN ('close','open','realtime','day_end')
            ),
            trade_date TEXT NOT NULL,
            state TEXT NOT NULL CHECK (
                state IN ('started','completed','degraded')
            ),
            result_json TEXT,
            error_code TEXT,
            owner_id TEXT NOT NULL,
            lease_generation INTEGER NOT NULL CHECK (lease_generation > 0),
            lease_until TEXT NOT NULL,
            started_at TEXT NOT NULL,
            completed_at TEXT,
            PRIMARY KEY (strategy_version, phase, trade_date)
        )
        """,
        """
        CREATE TABLE simulation_lot_session_advances (
            lot_id TEXT NOT NULL REFERENCES simulation_lots(id),
            strategy_version TEXT NOT NULL,
            trade_date TEXT NOT NULL,
            created_at TEXT NOT NULL,
            PRIMARY KEY (lot_id, strategy_version, trade_date)
        )
        """,
    ),
    23: (
        """
        CREATE TABLE realtime_events (
            event_key TEXT PRIMARY KEY,
            full_code TEXT NOT NULL,
            source_timestamp TEXT NOT NULL,
            sequence_no TEXT,
            source_tick_id TEXT,
            payload_json TEXT NOT NULL,
            dispatched_at TEXT,
            received_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE realtime_feed_state (
            singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
            last_event_at TEXT,
            dropped_count INTEGER NOT NULL DEFAULT 0,
            timestamp_regressions INTEGER NOT NULL DEFAULT 0,
            backfill_required INTEGER NOT NULL DEFAULT 0,
            required_codes_json TEXT NOT NULL DEFAULT '[]',
            updated_at TEXT NOT NULL
        )
        """,
        """
        INSERT INTO realtime_feed_state (
            singleton, dropped_count, timestamp_regressions,
            backfill_required, updated_at
        ) VALUES (1, 0, 0, 0, '1970-01-01T00:00:00+00:00')
        """,
        """
        CREATE INDEX ix_realtime_events_symbol_time
        ON realtime_events(full_code, source_timestamp)
        """,
    ),
    24: (
        """
        CREATE TABLE collector_batches_v24 (
            batch_id TEXT PRIMARY KEY,
            collector_id TEXT NOT NULL,
            dataset TEXT NOT NULL CHECK (
                dataset IN (
                    'security_master','quote','candle','wencai','auction',
                    'realtime','level2'
                )
            ),
            captured_at TEXT NOT NULL,
            plugin_version TEXT NOT NULL,
            group_id TEXT,
            partition_name TEXT,
            part_index INTEGER NOT NULL,
            part_count INTEGER NOT NULL,
            trace_id TEXT NOT NULL,
            payload_sha256 TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            received_at TEXT NOT NULL
        )
        """,
        """
        INSERT INTO collector_batches_v24
        SELECT * FROM collector_batches
        """,
        """
        CREATE TABLE collector_batch_scopes_v24 (
            batch_id TEXT NOT NULL REFERENCES collector_batches_v24(batch_id)
                ON DELETE CASCADE,
            dataset TEXT NOT NULL,
            scope_kind TEXT NOT NULL CHECK (
                scope_kind IN ('symbol', 'query', 'query_date')
            ),
            scope_key TEXT NOT NULL,
            PRIMARY KEY (batch_id, scope_kind, scope_key)
        )
        """,
        """
        INSERT INTO collector_batch_scopes_v24
        SELECT * FROM collector_batch_scopes
        """,
        "DROP TABLE collector_batch_scopes",
        "DROP TABLE collector_batches",
        "ALTER TABLE collector_batches_v24 RENAME TO collector_batches",
        "ALTER TABLE collector_batch_scopes_v24 RENAME TO collector_batch_scopes",
        """
        CREATE INDEX ix_collector_batches_dataset_captured
        ON collector_batches(dataset, captured_at DESC)
        """,
        """
        CREATE INDEX ix_collector_batch_scopes_lookup
        ON collector_batch_scopes(dataset, scope_kind, scope_key, batch_id)
        """,
    ),
    25: (
        """
        CREATE TABLE collector_batch_scopes_v25 (
            batch_id TEXT NOT NULL REFERENCES collector_batches(batch_id)
                ON DELETE CASCADE,
            dataset TEXT NOT NULL,
            scope_kind TEXT NOT NULL CHECK (
                scope_kind IN (
                    'symbol', 'symbol_period', 'symbol_classification',
                    'query', 'query_date'
                )
            ),
            scope_key TEXT NOT NULL,
            PRIMARY KEY (batch_id, scope_kind, scope_key)
        )
        """,
        """
        INSERT INTO collector_batch_scopes_v25
        SELECT * FROM collector_batch_scopes
        """,
        """
        INSERT OR IGNORE INTO collector_batch_scopes_v25 (
            batch_id, dataset, scope_kind, scope_key
        )
        SELECT batch.batch_id, 'candle', 'symbol_period',
               json_extract(item.value, '$.security.fullCode') || '|' ||
               COALESCE(json_extract(item.value, '$.period'), 7)
        FROM collector_batches AS batch,
             json_each(batch.payload_json, '$.items') AS item
        WHERE batch.dataset = 'candle'
          AND json_extract(item.value, '$.security.fullCode') IS NOT NULL
        """,
        "DROP TABLE collector_batch_scopes",
        "ALTER TABLE collector_batch_scopes_v25 RENAME TO collector_batch_scopes",
        """
        CREATE INDEX ix_collector_batch_scopes_lookup
        ON collector_batch_scopes(dataset, scope_kind, scope_key, batch_id)
        """,
        """
        CREATE TABLE kline_collection_requests (
            full_code TEXT NOT NULL,
            period INTEGER NOT NULL CHECK (period BETWEEN 2 AND 9),
            requested_at TEXT NOT NULL,
            PRIMARY KEY (full_code, period)
        )
        """,
        """
        CREATE INDEX ix_kline_collection_requests_recent
        ON kline_collection_requests(period, requested_at DESC)
        """,
    ),
    26: (
        """
        CREATE TABLE collector_batches_v26 (
            batch_id TEXT PRIMARY KEY,
            collector_id TEXT NOT NULL,
            dataset TEXT NOT NULL CHECK (
                dataset IN (
                    'security_master','quote','candle','wencai','auction',
                    'realtime','level2','classification','ranking','news'
                )
            ),
            captured_at TEXT NOT NULL,
            plugin_version TEXT NOT NULL,
            group_id TEXT,
            partition_name TEXT,
            part_index INTEGER NOT NULL,
            part_count INTEGER NOT NULL,
            trace_id TEXT NOT NULL,
            payload_sha256 TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            received_at TEXT NOT NULL
        )
        """,
        """
        INSERT INTO collector_batches_v26
        SELECT * FROM collector_batches
        """,
        """
        CREATE TABLE collector_batch_scopes_v26 (
            batch_id TEXT NOT NULL REFERENCES collector_batches_v26(batch_id)
                ON DELETE CASCADE,
            dataset TEXT NOT NULL,
            scope_kind TEXT NOT NULL CHECK (
                scope_kind IN (
                    'symbol', 'symbol_period', 'symbol_classification',
                    'query', 'query_date'
                )
            ),
            scope_key TEXT NOT NULL,
            PRIMARY KEY (batch_id, scope_kind, scope_key)
        )
        """,
        """
        INSERT INTO collector_batch_scopes_v26
        SELECT * FROM collector_batch_scopes
        """,
        "DROP TABLE collector_batch_scopes",
        "DROP TABLE collector_batches",
        "ALTER TABLE collector_batches_v26 RENAME TO collector_batches",
        "ALTER TABLE collector_batch_scopes_v26 RENAME TO collector_batch_scopes",
        """
        CREATE INDEX ix_collector_batches_dataset_captured
        ON collector_batches(dataset, captured_at DESC)
        """,
        """
        CREATE INDEX ix_collector_batch_scopes_lookup
        ON collector_batch_scopes(dataset, scope_kind, scope_key, batch_id)
        """,
    ),
}
