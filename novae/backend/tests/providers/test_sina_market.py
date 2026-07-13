import json
from datetime import date, datetime, timezone

import httpx

from novae_api.models.market import BoardKind, MarketSentiment
from novae_api.providers.astock.router import AStockMarketRouter
from novae_api.providers.astock.sina import SinaMarketProvider
from novae_api.providers.base import ProviderResult, SourceUnavailable


def _sina_body(variable: str, payload: dict[str, str]) -> bytes:
    source = f"var {variable} = {json.dumps(payload, ensure_ascii=False)};"
    return source.encode("gbk")


def test_sina_market_parses_and_sorts_board_rows() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["param"] == "industry"
        return httpx.Response(
            200,
            content=_sina_body(
                "S_Finance_bankuai_industry",
                {
                    "hangye_ZA01": (
                        "hangye_ZA01,农业,16,7.87,-0.10,-1.33,"
                        "361510431,2051418210,sz002772,3.22,13.13,0.41,众兴菌业"
                    ),
                    "hangye_ZA03": (
                        "hangye_ZA03,半导体,88,31.20,0.80,2.56,"
                        "861510431,9051418210,sh688981,6.20,92.10,5.30,中芯国际"
                    ),
                },
            ),
            headers={"Content-Type": "text/html; charset=gbk"},
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = SinaMarketProvider(client=client).fetch_boards(
            BoardKind.INDUSTRY,
            limit=1,
        )

    assert result.source == "sina"
    assert len(result.data) == 1
    assert result.data[0].rank == 1
    assert result.data[0].name == "半导体"
    assert result.data[0].pct == 2.56
    assert result.data[0].leader == "中芯国际"
    assert result.data[0].leader_pct == 6.2


def test_market_router_falls_back_and_keeps_primary_failure_warning() -> None:
    now = datetime(2026, 7, 14, tzinfo=timezone.utc)

    class BrokenEastmoney:
        name = "eastmoney"

        def fetch_boards(self, kind: BoardKind, *, limit: int):
            raise SourceUnavailable("upstream disconnected")

        def fetch_sentiment(self, trade_date: date):
            return ProviderResult(
                source=self.name,
                as_of=now,
                data=MarketSentiment(trade_date=trade_date),
            )

    class WorkingSina:
        name = "sina"

        def fetch_boards(self, kind: BoardKind, *, limit: int):
            return ProviderResult(source=self.name, as_of=now, data=[kind.value])

    eastmoney = BrokenEastmoney()
    router = AStockMarketRouter(
        board_providers=[eastmoney, WorkingSina()],
        sentiment_provider=eastmoney,
    )

    boards = router.fetch_boards(BoardKind.CONCEPT, limit=12)
    sentiment = router.fetch_sentiment(date(2026, 7, 13))

    assert boards.source == "sina"
    assert boards.data == ["concept"]
    assert boards.warnings == ("eastmoney: upstream disconnected",)
    assert sentiment.source == "eastmoney"
