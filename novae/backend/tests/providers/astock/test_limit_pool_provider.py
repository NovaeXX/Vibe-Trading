from datetime import date

from novae_api.models.auction import LimitPoolKind
from novae_api.providers.astock.limit_pool import EastmoneyLimitPoolProvider


class FakeEastmoneyClient:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def get_json(self, url: str, *, params: dict):
        endpoint = url.rsplit("/", 1)[-1]
        self.calls.append(endpoint)
        pools = {
            "getTopicZTPool": [
                {
                    "c": "600000",
                    "n": "浦发银行",
                    "p": 10420,
                    "zdp": 4.2,
                    "amount": 12500000,
                    "ltsz": 1000000000,
                    "hs": 3.1,
                    "lbc": 2,
                    "fbt": 92500,
                    "lbt": 145500,
                    "fund": 80000000,
                    "zbc": 1,
                    "hybk": "银行",
                    "zttj": {"days": 3, "ct": 2},
                }
            ],
            "getTopicZBPool": [
                {
                    "c": "000001",
                    "n": "平安银行",
                    "p": 10800,
                    "zdp": 7.8,
                    "zttj": {"days": 0, "ct": 0},
                }
            ],
            "getTopicDTPool": [],
            "getYesterdayZTPool": [],
        }
        return {"data": {"pool": pools[endpoint]}}


def test_limit_pool_maps_v36_fields_and_fetches_four_pools() -> None:
    client = FakeEastmoneyClient()
    provider = EastmoneyLimitPoolProvider(client=client)

    result = provider.fetch_snapshot(date(2026, 8, 3))

    assert client.calls == [
        "getTopicZTPool",
        "getTopicZBPool",
        "getTopicDTPool",
        "getYesterdayZTPool",
    ]
    assert len(result.data.limit_up) == 1
    row = result.data.limit_up[0]
    assert row.kind is LimitPoolKind.LIMIT_UP
    assert row.price == 10.42
    assert row.first_seal == "09:25:00"
    assert row.board_stat == "3天2板"
    assert result.data.broken[0].board_stat is None
