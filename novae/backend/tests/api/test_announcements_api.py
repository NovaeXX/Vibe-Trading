from datetime import datetime, timezone

from fastapi.testclient import TestClient

from novae_api.main import app
from novae_api.providers.astock.cninfo import Announcement
from novae_api.providers.base import ProviderResult
from novae_api.services.announcement_content import AnnouncementContent

NOW = datetime(2026, 7, 10, 8, tzinfo=timezone.utc)


def announcement() -> Announcement:
    return Announcement(
        id="risk-1",
        code="600000",
        title="股东减持计划公告",
        published_at=NOW,
        url="https://www.cninfo.com.cn/new/disclosure/detail?annoId=risk-1",
        pdf_url="https://static.cninfo.com.cn/finalpage/risk-1.PDF",
    )


class StubAnnouncementService:
    def list_for_stock(self, symbol, *, page_size: int):
        assert symbol.qualified == "600000.SH"
        assert page_size == 10
        return ProviderResult(
            source="cninfo",
            as_of=NOW,
            data=[announcement()],
        )

    def read(self, announcement_id: str):
        if announcement_id != "risk-1":
            raise KeyError(announcement_id)
        return AnnouncementContent(
            announcement_id=announcement_id,
            status="ready",
            text="公告全文",
            source_url="https://static.cninfo.com.cn/finalpage/risk-1.PDF",
            parsed_at=NOW,
        )


def test_stock_announcements_and_full_text_use_separate_endpoints() -> None:
    app.state.announcement_service = StubAnnouncementService()
    client = TestClient(app)
    try:
        listing = client.get("/api/novae/v1/stocks/600000/announcements?limit=10")
        detail = client.get("/api/novae/v1/announcements/risk-1")
    finally:
        del app.state.announcement_service

    assert listing.status_code == 200
    assert listing.json()["announcements"][0]["id"] == "risk-1"
    assert listing.json()["source"] == "cninfo"
    assert detail.status_code == 200
    assert detail.json()["status"] == "ready"
    assert detail.json()["text"] == "公告全文"


def test_unknown_announcement_returns_not_found() -> None:
    app.state.announcement_service = StubAnnouncementService()
    try:
        response = TestClient(app).get("/api/novae/v1/announcements/unknown")
    finally:
        del app.state.announcement_service

    assert response.status_code == 404
    assert response.json()["detail"] == "请先读取该股票的公告列表"
