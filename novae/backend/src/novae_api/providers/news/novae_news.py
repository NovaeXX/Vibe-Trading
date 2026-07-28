from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any

import httpx

from novae_api.providers.base import (
    MalformedProviderResponse,
    ProviderResult,
    SourceTimeout,
    SourceUnavailable,
)
from novae_api.providers.news.base import NewsItem


def _parse_timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    normalized = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(timezone.utc)


def _classifications(value: Any) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    names: list[str] = []
    for category in value:
        if not isinstance(category, dict):
            continue
        name = str(category.get("name") or "").strip()
        if name:
            names.append(name)
        children = category.get("child")
        if not isinstance(children, list):
            continue
        for child in children:
            if not isinstance(child, dict):
                continue
            child_name = str(child.get("name") or "").strip()
            if child_name:
                names.append(child_name)
    return tuple(dict.fromkeys(names))


class NovaeNewsProvider:
    name = "novae-news"

    def __init__(
        self,
        *,
        base_url: str = "http://127.0.0.1:8000",
        client: httpx.Client | None = None,
        page_size: int = 100,
        max_pages: int = 50,
        timeout: float = 10.0,
    ) -> None:
        if not 1 <= page_size <= 500:
            raise ValueError("news page_size must be between 1 and 500")
        if max_pages < 1:
            raise ValueError("news max_pages must be positive")
        self._base_url = base_url.rstrip("/")
        self._client = client or httpx.Client(timeout=timeout)
        self._owns_client = client is None
        self._page_size = page_size
        self._max_pages = max_pages
        self._timeout = timeout

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def ensure_translated(self, news_ids: Iterable[str]) -> tuple[str, ...]:
        unique_ids = tuple(dict.fromkeys(
            value.strip() for value in news_ids if value.strip()
        ))[:60]
        if not unique_ids:
            return ()

        def translate(news_id: str) -> str | None:
            try:
                response = self._client.get(
                    f"{self._base_url}/api/translate",
                    params={"id": news_id},
                    timeout=self._timeout,
                )
                response.raise_for_status()
                payload = response.json()
            except (httpx.HTTPError, ValueError) as error:
                return f"新闻 {news_id} 翻译请求失败: {str(error)[:120]}"
            if not isinstance(payload, dict) or payload.get("status") != "ok":
                return f"新闻 {news_id} 翻译未完成"
            return None

        with ThreadPoolExecutor(
            max_workers=min(4, len(unique_ids)),
            thread_name_prefix="novae-news-translate",
        ) as executor:
            results = executor.map(translate, unique_ids)
            return tuple(warning for warning in results if warning is not None)

    def fetch_window(
        self,
        start: datetime,
        end: datetime,
    ) -> ProviderResult[list[NewsItem]]:
        if start.tzinfo is None or start.utcoffset() is None:
            raise ValueError("news window start must include timezone")
        if end.tzinfo is None or end.utcoffset() is None:
            raise ValueError("news window end must include timezone")
        if start > end:
            raise ValueError("news window start cannot be after end")

        start_utc = start.astimezone(timezone.utc)
        end_utc = end.astimezone(timezone.utc)
        rows: list[NewsItem] = []
        seen_ids: set[str] = set()
        seen_fingerprints: set[str] = set()
        warnings: list[str] = []
        observed_times: list[datetime] = []

        for page in range(self._max_pages):
            raw_rows = self._fetch_page(offset=page * self._page_size)
            if not raw_rows:
                break
            page_times: list[datetime] = []
            for raw in raw_rows:
                item = self._normalize_item(raw)
                if item is None:
                    warnings.append("忽略了时间或正文无效的新闻")
                    continue
                page_times.append(item.published_at)
                observed_times.append(item.published_at)
                if not start_utc <= item.published_at <= end_utc:
                    continue
                if item.id in seen_ids or item.fingerprint in seen_fingerprints:
                    continue
                seen_ids.add(item.id)
                seen_fingerprints.add(item.fingerprint)
                rows.append(item)

            if page_times and min(page_times) < start_utc:
                break
            if len(raw_rows) < self._page_size:
                break

        rows.sort(key=lambda item: item.published_at, reverse=True)
        as_of = (
            rows[0].published_at
            if rows
            else max(observed_times, default=end_utc)
        )
        return ProviderResult(
            source=self.name,
            as_of=as_of,
            data=rows,
            warnings=tuple(dict.fromkeys(warnings)),
        )

    def _fetch_page(self, *, offset: int) -> list[dict[str, Any]]:
        try:
            response = self._client.get(
                f"{self._base_url}/api/latest",
                params={"limit": self._page_size, "offset": offset},
                timeout=self._timeout,
            )
        except httpx.TimeoutException as error:
            raise SourceTimeout("NOVAE NEWS request timed out") from error
        except httpx.HTTPError as error:
            raise SourceUnavailable(f"NOVAE NEWS transport failed: {error}") from error
        if response.is_error:
            raise SourceUnavailable(
                f"NOVAE NEWS returned HTTP {response.status_code}"
            )
        try:
            payload = response.json()
        except ValueError as error:
            raise MalformedProviderResponse(
                "NOVAE NEWS returned invalid JSON"
            ) from error
        if not isinstance(payload, dict) or payload.get("status") != "ok":
            raise MalformedProviderResponse("NOVAE NEWS response status is invalid")
        data = payload.get("data")
        if not isinstance(data, list):
            raise MalformedProviderResponse("NOVAE NEWS data must be a list")
        return [row for row in data if isinstance(row, dict)]

    def _normalize_item(self, raw: dict[str, Any]) -> NewsItem | None:
        published_at = _parse_timestamp(raw.get("publish_time"))
        news_id = str(raw.get("id") or "").strip()
        if published_at is None or not news_id:
            return None
        values = {
            key: str(raw.get(key) or "").strip()
            for key in ("title", "content", "title_cn", "content_cn")
        }
        if not any(values.values()):
            return None
        return NewsItem(
            id=news_id,
            title=values["title"],
            content=values["content"],
            title_cn=values["title_cn"],
            content_cn=values["content_cn"],
            published_at=published_at,
            important=bool(raw.get("important")),
            classifications=_classifications(raw.get("classification")),
            source=self.name,
        )
