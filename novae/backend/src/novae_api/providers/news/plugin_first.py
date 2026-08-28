from datetime import datetime, timezone
import hashlib
from typing import Any

from novae_api.models.collector import CollectorDataset
from novae_api.providers.base import ProviderError, ProviderResult, SourceUnavailable
from novae_api.providers.news.base import NewsItem


def _aware(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        parsed = value
    else:
        raw = str(value or "").strip()
        if not raw:
            return None
        try:
            numeric = float(raw)
        except ValueError:
            numeric = None
        if numeric is not None and numeric >= 1_000_000_000:
            if numeric > 100_000_000_000:
                numeric /= 1_000
            try:
                return datetime.fromtimestamp(numeric, tz=timezone.utc)
            except (OverflowError, OSError, ValueError):
                return None
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed


def _text(*values: Any) -> str:
    return next(
        (value.strip() for value in values if isinstance(value, str) and value.strip()),
        "",
    )


class PluginFirstNewsProvider:
    """Merge collected Tonghuashun news first with the existing cloud feed."""

    def __init__(self, batches, *, fallback=None) -> None:
        self._batches = batches
        self._fallback = fallback

    def _plugin_items(self, start: datetime, end: datetime) -> list[NewsItem]:
        rows: list[NewsItem] = []
        seen: set[str] = set()
        for batch in self._batches.recent(CollectorDataset.NEWS, limit=200):
            for item in batch.items:
                values = item.get("values")
                values = values if isinstance(values, dict) else {}
                provenance = item.get("provenance")
                provenance = provenance if isinstance(provenance, dict) else {}
                published_at = next((
                    parsed for parsed in (
                        _aware(item.get("timestampUtc")),
                        _aware(item.get("publishedAt")),
                        _aware(item.get("publishTime")),
                        _aware(values.get("date_time")),
                        _aware(values.get("publishedAt")),
                        _aware(values.get("publishTime")),
                        _aware(provenance.get("sourceTimestamp")),
                    ) if parsed is not None
                ), None)
                if published_at is None or not start <= published_at <= end:
                    continue
                title = _text(
                    item.get("title"), values.get("title"),
                    values.get("headline"), values.get("newsTitle"),
                )
                content = _text(
                    item.get("content"), values.get("content"),
                    values.get("summary"), values.get("text"),
                )
                if not title and not content:
                    continue
                raw_id = _text(
                    item.get("id"), values.get("id"), values.get("newsId")
                )
                identity = raw_id or hashlib.sha256(
                    f"{published_at.isoformat()}|{title}|{content}".encode("utf-8")
                ).hexdigest()
                if identity in seen:
                    continue
                seen.add(identity)
                rows.append(NewsItem(
                    id=f"ths-{identity}",
                    title=title,
                    content=content,
                    published_at=published_at,
                    important=bool(
                        values.get("important")
                        or values.get("isImportant")
                        or item.get("important")
                    ),
                    classifications=("tonghuashun",),
                    source="tonghuasun_plugin",
                ))
        rows.sort(key=lambda item: item.published_at, reverse=True)
        return rows

    def fetch_window(
        self, start: datetime, end: datetime
    ) -> ProviderResult[list[NewsItem]]:
        plugin = self._plugin_items(start, end)
        fallback_rows: list[NewsItem] = []
        fallback_source = ""
        warnings: list[str] = []
        if self._fallback is not None:
            try:
                fallback = self._fallback.fetch_window(start, end)
            except ProviderError as error:
                warnings.append(f"fallback news: {error}")
            else:
                fallback_source = fallback.source
                fallback_rows = list(fallback.data)
                warnings.extend(fallback.warnings)
        merged: dict[str, NewsItem] = {
            item.fingerprint: item for item in fallback_rows
        }
        for item in plugin:
            merged[item.fingerprint] = item
        rows = sorted(
            merged.values(), key=lambda item: item.published_at, reverse=True
        )
        if not rows and warnings:
            raise SourceUnavailable(warnings[0])
        source = (
            f"tonghuasun_plugin+{fallback_source}"
            if plugin and fallback_source
            else "tonghuasun_plugin" if plugin else fallback_source or "none"
        )
        return ProviderResult(
            source=source,
            as_of=max((item.published_at for item in rows), default=end),
            data=rows,
            warnings=tuple(dict.fromkeys(warnings)),
        )

    def ensure_translated(self, news_ids) -> tuple[str, ...]:
        if self._fallback is None:
            return ()
        return self._fallback.ensure_translated(news_ids)
