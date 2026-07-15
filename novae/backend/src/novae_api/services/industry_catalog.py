import json
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from novae_api.models.instruments import InstrumentId, MarketCode


EXPECTED_AI_CATEGORY_NAMES = (
    "算力芯片",
    "存储系统",
    "高速互联",
    "服务器与网络",
    "半导体制造",
    "核心元件",
    "数据中心基础设施",
    "算力服务",
)
MARKET_ORDER = (MarketCode.US, MarketCode.A, MarketCode.KR, MarketCode.JP)
DEFAULT_CATALOG_PATH = Path(__file__).resolve().parents[1] / "data" / "industry_catalog.v1.json"


class CatalogValidationError(ValueError):
    pass


@dataclass(frozen=True)
class CatalogConstituent:
    instrument: InstrumentId
    name: str
    role: Literal["core", "secondary"]


@dataclass(frozen=True)
class IndustryDefinition:
    id: str
    name: str
    constituents: tuple[CatalogConstituent, ...]
    official_indices: dict[MarketCode, str]

    @property
    def markets(self) -> tuple[MarketCode, ...]:
        available = {item.instrument.market for item in self.constituents}
        return tuple(market for market in MARKET_ORDER if market in available)


@dataclass(frozen=True)
class AiCategoryDefinition:
    id: str
    name: str
    industries: tuple[IndustryDefinition, ...]


@dataclass(frozen=True)
class IndustryCatalog:
    version: str
    global_industries: tuple[IndustryDefinition, ...]
    ai_categories: tuple[AiCategoryDefinition, ...]


def _required_text(raw: object, field: str, context: str) -> str:
    if not isinstance(raw, dict):
        raise CatalogValidationError(f"invalid object at {context}")
    value = raw.get(field)
    if not isinstance(value, str) or not value.strip():
        if field == "name":
            raise CatalogValidationError(f"missing Chinese name at {context}")
        raise CatalogValidationError(f"missing {field} at {context}")
    return value.strip()


def _parse_market(value: object, context: str) -> MarketCode:
    try:
        return MarketCode(value)
    except (TypeError, ValueError) as exc:
        raise CatalogValidationError(f"invalid market {value!r} at {context}") from exc


def _parse_constituents(raw: object, industry_id: str) -> tuple[CatalogConstituent, ...]:
    if not isinstance(raw, list) or not raw:
        raise CatalogValidationError(f"empty industry {industry_id}")
    parsed: list[CatalogConstituent] = []
    seen: set[tuple[MarketCode, str]] = set()
    for index, item in enumerate(raw):
        context = f"industry {industry_id} constituent {index}"
        market = _parse_market(item.get("market") if isinstance(item, dict) else None, context)
        symbol = _required_text(item, "symbol", context).upper()
        name = _required_text(item, "name", context)
        role = _required_text(item, "role", context)
        if role not in {"core", "secondary"}:
            raise CatalogValidationError(f"invalid role {role!r} at {context}")
        key = (market, symbol)
        if key in seen:
            raise CatalogValidationError(f"duplicate constituent {market.value}:{symbol} in {industry_id}")
        seen.add(key)
        parsed.append(
            CatalogConstituent(
                instrument=InstrumentId(market=market, symbol=symbol),
                name=name,
                role=role,
            ),
        )
    return tuple(parsed)


def _parse_official_indices(raw: object, industry_id: str) -> dict[MarketCode, str]:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise CatalogValidationError(f"invalid official_indices in {industry_id}")
    parsed: dict[MarketCode, str] = {}
    for market_value, symbol_value in raw.items():
        market = _parse_market(market_value, f"industry {industry_id} official index")
        if not isinstance(symbol_value, str) or not symbol_value.strip():
            raise CatalogValidationError(f"missing official index symbol in {industry_id}")
        parsed[market] = symbol_value.strip().upper()
    return parsed


def _parse_industries(raw: object) -> dict[str, IndustryDefinition]:
    if not isinstance(raw, list) or not raw:
        raise CatalogValidationError("industry catalog is empty")
    industries: dict[str, IndustryDefinition] = {}
    for index, item in enumerate(raw):
        context = f"industry {index}"
        industry_id = _required_text(item, "id", context)
        if industry_id in industries:
            raise CatalogValidationError(f"duplicate industry id {industry_id}")
        industries[industry_id] = IndustryDefinition(
            id=industry_id,
            name=_required_text(item, "name", context),
            constituents=_parse_constituents(
                item.get("constituents") if isinstance(item, dict) else None,
                industry_id,
            ),
            official_indices=_parse_official_indices(
                item.get("official_indices") if isinstance(item, dict) else None,
                industry_id,
            ),
        )
    return industries


def _resolve_industries(raw: object, industries: dict[str, IndustryDefinition], context: str) -> tuple[IndustryDefinition, ...]:
    if not isinstance(raw, list):
        raise CatalogValidationError(f"invalid industry references at {context}")
    resolved: list[IndustryDefinition] = []
    seen: set[str] = set()
    for value in raw:
        if not isinstance(value, str) or value not in industries:
            raise CatalogValidationError(f"unknown industry {value!r} at {context}")
        if value in seen:
            raise CatalogValidationError(f"duplicate industry reference {value} at {context}")
        seen.add(value)
        resolved.append(industries[value])
    return tuple(resolved)


def load_industry_catalog(path: str | Path | None = None) -> IndustryCatalog:
    catalog_path = Path(path) if path is not None else DEFAULT_CATALOG_PATH
    try:
        raw = json.loads(catalog_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CatalogValidationError(f"unable to read industry catalog: {catalog_path}") from exc
    if not isinstance(raw, dict):
        raise CatalogValidationError("industry catalog root must be an object")

    version = _required_text(raw, "version", "catalog")
    industries = _parse_industries(raw.get("industries"))
    global_industries = _resolve_industries(
        raw.get("global_industry_ids"),
        industries,
        "global industries",
    )

    categories_raw = raw.get("ai_categories")
    if not isinstance(categories_raw, list) or not categories_raw:
        raise CatalogValidationError("AI categories are empty")
    categories: list[AiCategoryDefinition] = []
    category_ids: set[str] = set()
    for index, item in enumerate(categories_raw):
        context = f"AI category {index}"
        category_id = _required_text(item, "id", context)
        if category_id in category_ids:
            raise CatalogValidationError(f"duplicate category id {category_id}")
        category_ids.add(category_id)
        category = AiCategoryDefinition(
            id=category_id,
            name=_required_text(item, "name", context),
            industries=_resolve_industries(
                item.get("industry_ids") if isinstance(item, dict) else None,
                industries,
                context,
            ),
        )
        if not category.industries:
            raise CatalogValidationError(f"empty category {category_id}")
        categories.append(category)

    if path is None and tuple(category.name for category in categories) != EXPECTED_AI_CATEGORY_NAMES:
        raise CatalogValidationError("default catalog must contain the eight AI categories in the product order")

    return IndustryCatalog(
        version=version,
        global_industries=global_industries,
        ai_categories=tuple(categories),
    )
