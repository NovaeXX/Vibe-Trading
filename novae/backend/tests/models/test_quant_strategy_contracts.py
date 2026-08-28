from datetime import date, datetime, timezone

import pytest
from pydantic import ValidationError

from novae_api.models.quant_strategy import QuantCandidate, StrategyAccountKind


def candidate(**updates) -> QuantCandidate:
    values = {
        "id": "candidate-600000-rsi",
        "account": StrategyAccountKind.RSI,
        "signal_date": date(2026, 8, 25),
        "full_code": "600000.SH",
        "name": "浦发银行",
        "score": 75,
        "amount": 300_000_000,
        "signal_atr": 0.42,
        "reasons": ["RSI 从弱势区恢复"],
        "input_snapshot_id": "run-20260825-v1",
        "created_at": datetime(2026, 8, 25, 7, 10, tzinfo=timezone.utc),
    }
    values.update(updates)
    return QuantCandidate(**values)


def test_candidate_contract_keeps_a_share_identity_and_account() -> None:
    row = candidate()

    assert row.strategy_version == "a-stock-enhanced-v2.0.0"
    assert row.account is StrategyAccountKind.RSI
    assert row.full_code == "600000.SH"


def test_candidate_rejects_naive_creation_time() -> None:
    with pytest.raises(ValidationError):
        candidate(created_at=datetime(2026, 8, 25, 15, 10))
