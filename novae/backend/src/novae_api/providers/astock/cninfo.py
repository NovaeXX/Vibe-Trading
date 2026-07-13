from datetime import date, datetime, timezone
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

import httpx
from pydantic import Field, field_validator

from novae_api.models.common import ContractModel, require_timezone
from novae_api.models.universe import StockMaster
from novae_api.providers.astock.symbols import AStockSymbol, normalize_symbol
from novae_api.providers.base import ProviderError, ProviderResult, SourceTimeout, SourceUnavailable

CNINFO_ORG_MAP_URL = "https://www.cninfo.com.cn/new/data/szse_stock.json"
CNINFO_ANNOUNCEMENT_URL = "https://www.cninfo.com.cn/new/hisAnnouncement/query"
CNINFO_DETAIL_URL = "https://www.cninfo.com.cn/new/disclosure/detail?annoId={announcement_id}"
CNINFO_PDF_BASE_URL = "https://static.cninfo.com.cn/"
SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 Chrome/126.0 Safari/537.36"
)


class Announcement(ContractModel):
    id: str = Field(min_length=1)
    code: str = Field(min_length=6, max_length=6)
    title: str = Field(min_length=1)
    category: str | None = None
    published_at: datetime
    url: str = Field(min_length=1)
    pdf_url: str | None = None

    _validate_published_at = field_validator("published_at")(require_timezone)


def _published_at(value) -> datetime | None:
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(value / 1_000, tz=SHANGHAI_TZ)
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(value, str) and value.strip():
        try:
            parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=SHANGHAI_TZ)
        return parsed
    return None


def _listing_date(item: dict) -> date | None:
    for key in ("listingDate", "listDate", "ssrq"):
        raw = str(item.get(key) or "").strip()
        if not raw:
            continue
        compact = raw.replace("-", "").replace("/", "")
        try:
            return datetime.strptime(compact, "%Y%m%d").date()
        except ValueError:
            continue
    return None


class CninfoProvider:
    name = "cninfo"

    def __init__(self, *, client: httpx.Client | None = None, timeout: float = 15.0) -> None:
        self._client = client or httpx.Client(
            headers={"User-Agent": USER_AGENT},
            timeout=timeout,
            follow_redirects=True,
        )
        self._owns_client = client is None
        self._timeout = timeout
        self._org_ids: dict[str, str] | None = None
        self._stock_universe: ProviderResult[list[StockMaster]] | None = None

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def _load_org_ids(self) -> dict[str, str]:
        if self._org_ids is not None:
            return self._org_ids
        try:
            universe = self.fetch_stock_universe()
            self._org_ids = {
                security.code: security.org_id
                for security in universe.data
                if security.org_id is not None
            }
        except ProviderError:
            self._org_ids = {}
        return self._org_ids

    def fetch_stock_universe(self) -> ProviderResult[list[StockMaster]]:
        if self._stock_universe is not None:
            return self._stock_universe
        try:
            response = self._client.get(CNINFO_ORG_MAP_URL, timeout=self._timeout)
            response.raise_for_status()
            payload = response.json()
        except httpx.TimeoutException as error:
            raise SourceTimeout("cninfo stock universe request timed out") from error
        except (httpx.HTTPError, ValueError) as error:
            raise SourceUnavailable(f"cninfo stock universe request failed: {error}") from error

        securities: list[StockMaster] = []
        warnings: list[str] = []
        for item in payload.get("stockList") or []:
            if not isinstance(item, dict):
                continue
            code = str(item.get("code") or "").strip()
            name = str(item.get("zwjc") or item.get("name") or "").strip()
            org_id = str(item.get("orgId") or "").strip() or None
            try:
                symbol = normalize_symbol(code)
            except ValueError:
                warnings.append("cninfo skipped invalid stock code")
                continue
            if not name:
                warnings.append(f"cninfo skipped unnamed stock: {code}")
                continue
            securities.append(
                StockMaster(
                    code=symbol.code,
                    exchange=symbol.exchange.value,
                    name=name,
                    board=symbol.board.value,
                    kind=symbol.kind.value,
                    list_date=_listing_date(item),
                    org_id=org_id,
                )
            )

        if not securities:
            raise SourceUnavailable("cninfo returned no usable stock universe")
        self._org_ids = {
            security.code: security.org_id
            for security in securities
            if security.org_id is not None
        }
        self._stock_universe = ProviderResult(
            source=self.name,
            as_of=datetime.now(timezone.utc),
            data=securities,
            warnings=tuple(dict.fromkeys(warnings)),
        )
        return self._stock_universe

    def _org_id(self, symbol: AStockSymbol) -> str:
        mapped = self._load_org_ids().get(symbol.code)
        if mapped:
            return mapped
        if symbol.exchange.value == "SH":
            return f"gssh0{symbol.code}"
        if symbol.exchange.value == "BJ":
            return f"gsbj0{symbol.code}"
        return f"gssz0{symbol.code}"

    def fetch_announcements(
        self,
        symbol: AStockSymbol,
        *,
        page_size: int = 30,
    ) -> ProviderResult[list[Announcement]]:
        if not 1 <= page_size <= 100:
            raise ValueError("page_size must be between 1 and 100")
        payload = {
            "stock": f"{symbol.code},{self._org_id(symbol)}",
            "tabName": "fulltext",
            "pageSize": str(page_size),
            "pageNum": "1",
            "column": "",
            "category": "",
            "plate": "",
            "seDate": "",
            "searchkey": "",
            "secid": "",
            "sortName": "",
            "sortType": "",
            "isHLtitle": "true",
        }
        headers = {
            "Content-Type": "application/x-www-form-urlencoded",
            "Referer": "https://www.cninfo.com.cn/new/disclosure",
            "Origin": "https://www.cninfo.com.cn",
        }
        try:
            response = self._client.post(
                CNINFO_ANNOUNCEMENT_URL,
                data=payload,
                headers=headers,
                timeout=self._timeout,
            )
            response.raise_for_status()
            body = response.json()
        except httpx.TimeoutException as error:
            raise SourceTimeout("cninfo announcement request timed out") from error
        except (httpx.HTTPError, ValueError) as error:
            raise SourceUnavailable(f"cninfo announcement request failed: {error}") from error

        rows: list[Announcement] = []
        warnings: list[str] = []
        for item in body.get("announcements") or []:
            if not isinstance(item, dict):
                continue
            announcement_id = str(item.get("announcementId") or "").strip()
            title = str(item.get("announcementTitle") or "").strip()
            published_at = _published_at(item.get("announcementTime"))
            if not announcement_id or not title or published_at is None:
                warnings.append("cninfo skipped malformed announcement")
                continue
            rows.append(
                Announcement(
                    id=announcement_id,
                    code=symbol.code,
                    title=title,
                    category=str(item.get("announcementTypeName") or "").strip() or None,
                    published_at=published_at,
                    url=CNINFO_DETAIL_URL.format(announcement_id=announcement_id),
                    pdf_url=(
                        urljoin(
                            CNINFO_PDF_BASE_URL,
                            str(item.get("adjunctUrl") or "").strip().lstrip("/"),
                        )
                        if str(item.get("adjunctUrl") or "").strip()
                        else None
                    ),
                )
            )
        return ProviderResult(
            source=self.name,
            as_of=datetime.now(timezone.utc),
            data=rows,
            warnings=tuple(warnings),
        )
