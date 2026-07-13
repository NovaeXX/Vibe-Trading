import json
import re
from collections.abc import Callable
from datetime import date, datetime, timezone
from io import BytesIO
from pathlib import Path
from typing import Literal

import httpx
from pydantic import Field, field_validator
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from novae_api.models.common import ContractModel, require_timezone
from novae_api.providers.astock.cninfo import Announcement, CninfoProvider, USER_AGENT
from novae_api.providers.astock.symbols import AStockSymbol
from novae_api.providers.base import ProviderResult

MAX_PDF_BYTES = 15 * 1024 * 1024
SAFE_ANNOUNCEMENT_ID = re.compile(r"^[A-Za-z0-9_-]+$")


class AnnouncementContent(ContractModel):
    announcement_id: str = Field(min_length=1)
    status: Literal["ready", "unparseable", "failed"]
    text: str | None = None
    source_url: str = Field(min_length=1)
    parsed_at: datetime
    error: str | None = None

    _validate_parsed_at = field_validator("parsed_at")(require_timezone)


class _PdfTooLarge(ValueError):
    pass


class AnnouncementContentService:
    def __init__(
        self,
        *,
        cache_dir: Path,
        client: httpx.Client | None = None,
        timeout: float = 20.0,
        max_pdf_bytes: int = MAX_PDF_BYTES,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        if max_pdf_bytes < 1:
            raise ValueError("max_pdf_bytes must be positive")
        self._cache_dir = Path(cache_dir)
        self._client = client or httpx.Client(
            headers={"User-Agent": USER_AGENT},
            timeout=timeout,
            follow_redirects=True,
        )
        self._owns_client = client is None
        self._timeout = timeout
        self._max_pdf_bytes = max_pdf_bytes
        self._now = now or (lambda: datetime.now(timezone.utc))

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def read(self, announcement: Announcement) -> AnnouncementContent:
        cached = self._read_cache(announcement.id)
        if cached is not None:
            return cached
        if not announcement.pdf_url:
            return self._failure(announcement, "该公告未提供 PDF 原文地址")

        try:
            payload = self._download(announcement.pdf_url)
        except _PdfTooLarge:
            return self._failure(
                announcement,
                f"公告 PDF 超过 {self._max_pdf_bytes} 字节限制",
            )
        except httpx.TimeoutException:
            return self._failure(announcement, "公告 PDF 下载超时")
        except httpx.HTTPError as error:
            return self._failure(
                announcement,
                f"公告 PDF 下载失败: {error.__class__.__name__}",
            )

        try:
            reader = PdfReader(BytesIO(payload))
            text = "\n".join(page.extract_text() or "" for page in reader.pages).strip()
        except (PdfReadError, ValueError, OSError):
            return self._failure(announcement, "公告 PDF 文件无法读取")

        if not text:
            result = AnnouncementContent(
                announcement_id=announcement.id,
                status="unparseable",
                text=None,
                source_url=announcement.pdf_url,
                parsed_at=self._now(),
                error="该公告未包含可提取文字，可能是扫描版 PDF",
            )
        else:
            result = AnnouncementContent(
                announcement_id=announcement.id,
                status="ready",
                text=text,
                source_url=announcement.pdf_url,
                parsed_at=self._now(),
            )
        self._write_cache(result)
        return result

    def _download(self, url: str) -> bytes:
        with self._client.stream(
            "GET",
            url,
            headers={"Referer": "https://www.cninfo.com.cn/"},
            timeout=self._timeout,
        ) as response:
            response.raise_for_status()
            content_length = response.headers.get("Content-Length")
            if content_length:
                try:
                    declared_size = int(content_length)
                except ValueError:
                    declared_size = None
                if (
                    declared_size is not None
                    and declared_size > self._max_pdf_bytes
                ):
                    raise _PdfTooLarge
            payload = bytearray()
            for chunk in response.iter_bytes():
                payload.extend(chunk)
                if len(payload) > self._max_pdf_bytes:
                    raise _PdfTooLarge
        return bytes(payload)

    def _cache_path(self, announcement_id: str) -> Path | None:
        if not SAFE_ANNOUNCEMENT_ID.fullmatch(announcement_id):
            return None
        return self._cache_dir / f"{announcement_id}.json"

    def _read_cache(self, announcement_id: str) -> AnnouncementContent | None:
        path = self._cache_path(announcement_id)
        if path is None or not path.is_file():
            return None
        try:
            return AnnouncementContent.model_validate_json(
                path.read_text(encoding="utf-8")
            )
        except (OSError, ValueError, json.JSONDecodeError):
            return None

    def _write_cache(self, content: AnnouncementContent) -> None:
        path = self._cache_path(content.announcement_id)
        if path is None:
            return
        self._cache_dir.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(content.model_dump_json(), encoding="utf-8")
        temporary.replace(path)

    def _failure(
        self,
        announcement: Announcement,
        error: str,
    ) -> AnnouncementContent:
        return AnnouncementContent(
            announcement_id=announcement.id,
            status="failed",
            text=None,
            source_url=announcement.pdf_url or announcement.url,
            parsed_at=self._now(),
            error=error,
        )


class AnnouncementService:
    def __init__(
        self,
        *,
        provider: CninfoProvider,
        content: AnnouncementContentService,
    ) -> None:
        self._provider = provider
        self._content = content
        self._announcements: dict[str, Announcement] = {}

    def close(self) -> None:
        self._provider.close()
        self._content.close()

    def list_for_stock(
        self,
        symbol: AStockSymbol,
        *,
        page_size: int = 30,
    ) -> ProviderResult[list[Announcement]]:
        result = self._provider.fetch_announcements(symbol, page_size=page_size)
        self._register(result.data)
        return result

    def list_risks(
        self,
        symbols: list[AStockSymbol],
        *,
        start_date: date,
        end_date: date,
    ) -> ProviderResult[dict[str, list[Announcement]]]:
        result = self._provider.fetch_risk_announcements(
            symbols,
            start_date=start_date,
            end_date=end_date,
        )
        for rows in result.data.values():
            self._register(rows)
        return result

    def read(self, announcement_id: str) -> AnnouncementContent:
        announcement = self._announcements.get(announcement_id)
        if announcement is None:
            raise KeyError(announcement_id)
        return self._content.read(announcement)

    def _register(self, announcements: list[Announcement]) -> None:
        for announcement in announcements:
            self._announcements[announcement.id] = announcement
