from dataclasses import dataclass

from novae_api.models.common import RiskGate


@dataclass(frozen=True, slots=True)
class RiskInputs:
    st_or_delisting: bool = False
    suspended: bool = False
    major_reduction: bool | None = None
    unlock_ratio: float | None = None
    regulatory_severe: bool | None = None
    dragon_tiger_anomaly: bool | None = None
    extreme_volatility: bool = False
    at_limit_up: bool = False
    risk_data_complete: bool = False

    def __post_init__(self) -> None:
        if self.unlock_ratio is not None and self.unlock_ratio < 0:
            raise ValueError("unlock_ratio cannot be negative")


@dataclass(frozen=True, slots=True)
class RiskAssessment:
    gate: RiskGate
    flags: list[str]
    data_complete: bool


def assess_risk(inputs: RiskInputs) -> RiskAssessment:
    blocking: list[str] = []
    caution: list[str] = []

    if inputs.st_or_delisting:
        blocking.append("ST或退市风险")
    if inputs.suspended:
        blocking.append("停牌")
    if inputs.major_reduction is True:
        blocking.append("重大减持")
    if inputs.regulatory_severe is True:
        blocking.append("重大监管风险")
    if inputs.unlock_ratio is not None:
        if inputs.unlock_ratio >= 20:
            blocking.append("大比例解禁")
        elif inputs.unlock_ratio >= 5:
            caution.append("近期解禁")

    if inputs.dragon_tiger_anomaly is True:
        caution.append("龙虎榜异常")
    if inputs.extreme_volatility:
        caution.append("极端波动")
    if inputs.at_limit_up:
        caution.append("不可追价")
    if not inputs.risk_data_complete:
        caution.append("风险数据未完整核验")

    if blocking:
        return RiskAssessment(
            gate=RiskGate.BLOCKED,
            flags=list(dict.fromkeys((*blocking, *caution))),
            data_complete=inputs.risk_data_complete,
        )
    if caution:
        return RiskAssessment(
            gate=RiskGate.CAUTION,
            flags=list(dict.fromkeys(caution)),
            data_complete=inputs.risk_data_complete,
        )
    return RiskAssessment(
        gate=RiskGate.PASSED,
        flags=[],
        data_complete=inputs.risk_data_complete,
    )

