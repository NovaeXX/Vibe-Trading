from datetime import datetime
from zoneinfo import ZoneInfo

import httpx
import pytest

from novae_api.providers.base import SourceUnavailable
from novae_api.providers.news.novae_news import NovaeNewsProvider


SHANGHAI = ZoneInfo("Asia/Shanghai")


def test_novae_news_reads_pages_until_window_start_and_deduplicates_content() -> None:
    offsets: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        offset = int(request.url.params["offset"])
        offsets.append(offset)
        pages = {
            0: [
                {
                    "id": "news-3",
                    "title": "",
                    "content": "Original market update.",
                    "title_cn": "",
                    "content_cn": "市场最新消息。",
                    "publish_time": "2026-07-13T08:30:00.000Z",
                    "important": 1,
                    "classification": [
                        {
                            "id": 1,
                            "name": "Greater China",
                            "child": [{"id": 2, "name": "A Share"}],
                        }
                    ],
                },
                {
                    "id": "news-2",
                    "title": "Company update",
                    "content": "Listed company update.",
                    "title_cn": "公司动态",
                    "content_cn": "上市公司发布经营动态。",
                    "publish_time": "2026-07-13T07:20:00.000Z",
                    "important": 0,
                    "classification": [],
                },
            ],
            2: [
                {
                    "id": "news-2-copy",
                    "title": "Company update",
                    "content": "Listed company update.",
                    "title_cn": "公司动态",
                    "content_cn": "上市公司发布经营动态。",
                    "publish_time": "2026-07-13T07:19:59.000Z",
                    "important": 0,
                    "classification": [],
                },
                {
                    "id": "news-old",
                    "title": "Old item",
                    "content": "Before the requested window.",
                    "title_cn": "旧消息",
                    "content_cn": "早于日报窗口。",
                    "publish_time": "2026-07-10T06:59:00.000Z",
                    "important": 0,
                    "classification": [],
                },
            ],
        }
        return httpx.Response(
            200,
            json={"status": "ok", "data": pages.get(offset, []), "count": 2},
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        provider = NovaeNewsProvider(client=client, page_size=2, max_pages=10)
        result = provider.fetch_window(
            datetime(2026, 7, 10, 15, 0, tzinfo=SHANGHAI),
            datetime(2026, 7, 13, 17, 0, tzinfo=SHANGHAI),
        )

    assert offsets == [0, 2]
    assert [item.id for item in result.data] == ["news-3", "news-2"]
    assert result.data[0].headline == "市场最新消息。"
    assert result.data[0].text == "市场最新消息。"
    assert result.data[0].classifications == ("Greater China", "A Share")
    assert result.data[0].important is True
    assert result.as_of == datetime(2026, 7, 13, 8, 30, tzinfo=ZoneInfo("UTC"))


def test_novae_news_maps_upstream_failure_to_provider_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"status": "error"})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        provider = NovaeNewsProvider(client=client)
        with pytest.raises(SourceUnavailable, match="HTTP 503"):
            provider.fetch_window(
                datetime(2026, 7, 10, 15, 0, tzinfo=SHANGHAI),
                datetime(2026, 7, 13, 17, 0, tzinfo=SHANGHAI),
            )
