from datetime import date, datetime, timezone

from novae_api.models.market import WencaiSnapshot
from novae_api.models.quant_strategy import (
    QuantCandidate,
    QuantCandidateRun,
    StrategyAccountKind,
)
from novae_api.storage.database import Database
from novae_api.storage.quant_candidates import QuantCandidateStore


NOW = datetime(2026, 8, 25, 7, 10, tzinfo=timezone.utc)


def test_first_frozen_run_wins_for_same_version_and_signal_date(tmp_path) -> None:
    database = Database(tmp_path / "novae.db")
    database.initialize()
    store = QuantCandidateStore(database)
    run = QuantCandidateRun(
        id="run-20260825-v1",
        signal_date=date(2026, 8, 25),
        security_master_snapshot_id="aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
        bar_content_sha256="a" * 64,
        wencai_snapshot_id="wencai-20260825",
        wencai_state="available",
        inputs={"marketRegime": 0.7},
        created_at=NOW,
    )
    candidate = QuantCandidate(
        id="candidate-1",
        account=StrategyAccountKind.RSI,
        signal_date=run.signal_date,
        full_code="600000.SH",
        name="浦发银行",
        score=75,
        amount=300_000_000,
        signal_atr=0.5,
        reasons=["RSI 恢复"],
        wencai_enhanced=True,
        input_snapshot_id=run.id,
        created_at=NOW,
    )
    wencai = WencaiSnapshot(
        query_text="非ST且日成交额大于2亿",
        signal_date=run.signal_date,
        rows=[{"security": {"fullCode": "600000.SH"}}],
        source="tonghuasun_plugin",
        source_timestamp=NOW,
        freshness="fresh",
    )

    first = store.freeze(run, [candidate], wencai=wencai)
    changed = run.model_copy(update={"id": "run-changed", "bar_content_sha256": "b" * 64})
    second = store.freeze(changed, [], wencai=None)

    assert first == [candidate]
    assert second == [candidate]
    assert store.run_for(run.signal_date) == run
