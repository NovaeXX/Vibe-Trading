from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
import hashlib
import re
from typing import Protocol

from novae_api.providers.base import ProviderResult


def _compact(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()


@dataclass(frozen=True, slots=True)
class NewsItem:
    id: str
    title: str
    content: str
    published_at: datetime
    important: bool
    title_cn: str = ""
    content_cn: str = ""
    classifications: tuple[str, ...] = ()
    source: str = "novae-news"

    def __post_init__(self) -> None:
        if not self.id.strip():
            raise ValueError("news id cannot be empty")
        if self.published_at.tzinfo is None or self.published_at.utcoffset() is None:
            raise ValueError("news published_at must include timezone")
        if not any(
            value.strip()
            for value in (self.title, self.content, self.title_cn, self.content_cn)
        ):
            raise ValueError("news item must contain title or content")

    @property
    def text(self) -> str:
        return _compact(
            self.content_cn or self.content or self.title_cn or self.title
        )

    @property
    def headline(self) -> str:
        explicit = _compact(self.title_cn or self.title)
        if explicit:
            return explicit
        text = self.text
        if len(text) <= 48:
            return text
        for punctuation in ("。", "！", "？", ".", "!", "?"):
            position = text.find(punctuation)
            if 8 <= position < 72:
                return text[: position + 1]
        return text[:48].rstrip() + "..."

    @property
    def fingerprint(self) -> str:
        normalized = "\n".join(
            (
                _compact(self.title_cn or self.title).casefold(),
                _compact(self.content_cn or self.content).casefold(),
            )
        )
        return hashlib.sha256(normalized.encode("utf-8")).hexdigest()

    @property
    def has_localized_content(self) -> bool:
        body = self.content_cn or self.content or self.title_cn or self.title
        return bool(re.search(r"[\u3400-\u9fff]", body))


class NewsProvider(Protocol):
    def fetch_window(
        self,
        start: datetime,
        end: datetime,
    ) -> ProviderResult[list[NewsItem]]: ...

    def ensure_translated(self, news_ids: Iterable[str]) -> tuple[str, ...]: ...
