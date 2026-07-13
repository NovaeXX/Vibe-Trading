from novae_api.models.common import RiskGate
from novae_api.scoring.risk_gate import RiskInputs, assess_risk


def test_major_reduction_blocks_even_when_composite_score_is_high() -> None:
    composite_score = 96
    assessment = assess_risk(
        RiskInputs(
            major_reduction=True,
            risk_data_complete=True,
        )
    )

    assert composite_score == 96
    assert assessment.gate is RiskGate.BLOCKED
    assert "重大减持" in assessment.flags


def test_limit_up_and_incomplete_risk_data_are_caution_not_passed() -> None:
    limit_up = assess_risk(RiskInputs(at_limit_up=True, risk_data_complete=True))
    incomplete = assess_risk(RiskInputs(risk_data_complete=False))

    assert limit_up.gate is RiskGate.CAUTION
    assert "不可追价" in limit_up.flags
    assert incomplete.gate is RiskGate.CAUTION
    assert "风险数据未完整核验" in incomplete.flags


def test_clean_complete_risk_data_passes() -> None:
    assessment = assess_risk(RiskInputs(risk_data_complete=True))

    assert assessment.gate is RiskGate.PASSED
    assert assessment.flags == []


def test_dragon_tiger_anomaly_is_caution_and_never_blocks_by_itself() -> None:
    assessment = assess_risk(
        RiskInputs(
            dragon_tiger_anomaly=True,
            risk_data_complete=True,
        )
    )

    assert assessment.gate is RiskGate.CAUTION
    assert assessment.flags == ["龙虎榜异常"]
