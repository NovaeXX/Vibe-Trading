from typing import Literal

from pydantic import Field

from novae_api.models.common import ContractModel


class SignalSnapshot(ContractModel):
    code: str = Field(pattern=r"^\d{6}$")
    exchange: Literal["SH", "SZ"]
    name: str = Field(min_length=1, max_length=80)
    industry: str | None = None
    price: float | None = Field(default=None, gt=0)
    pct: float | None = None
    main_net_inflow: float | None = None
    main_net_ratio: float | None = None

    @property
    def qualified(self) -> str:
        return f"{self.code}.{self.exchange}"
