from collections.abc import Mapping, Sequence

from novae_api.models.global_observation import (
    DataAvailability,
    DataStamp,
    IndustryConstituent,
    IndustryIndexDetail,
    IndustryIndexSummary,
    ObservationValue,
)
from novae_api.models.instruments import MarketCode
from novae_api.providers.global_market.base import instrument_key
from novae_api.services.industry_catalog import CatalogConstituent, IndustryDefinition


BASE_INDEX_VALUE = 1000.0
MINIMUM_COVERAGE = 0.60
MAX_CONSTITUENT_WEIGHT = 0.15
STANDARD_MARKET_WEIGHTS = {
    MarketCode.US: 0.35,
    MarketCode.A: 0.30,
    MarketCode.KR: 0.20,
    MarketCode.JP: 0.15,
}
STORAGE_MARKET_WEIGHTS = {
    MarketCode.US: 0.35,
    MarketCode.A: 0.20,
    MarketCode.KR: 0.30,
    MarketCode.JP: 0.15,
}
STORAGE_INDUSTRY_IDS = {"storage", "dram", "nand", "hbm", "ssd"}
AVAILABILITY_PRIORITY = {
    DataAvailability.LIVE: 0,
    DataAvailability.DELAYED: 1,
    DataAvailability.STALE: 2,
    DataAvailability.UNAVAILABLE: 3,
}


def _market_targets(industry: IndustryDefinition, category: str) -> dict[MarketCode, float]:
    base = (
        STORAGE_MARKET_WEIGHTS
        if category == "存储系统" or industry.id in STORAGE_INDUSTRY_IDS
        else STANDARD_MARKET_WEIGHTS
    )
    total = sum(base[market] for market in industry.markets)
    return {market: base[market] / total for market in industry.markets}


def _allocate_with_cap(
    target: float,
    constituents: Sequence[CatalogConstituent],
) -> dict[str, float]:
    remaining = list(constituents)
    remaining_target = target
    allocated: dict[str, float] = {}
    while remaining and remaining_target > 1e-12:
        coefficient_total = sum(1.0 if item.role == "core" else 0.5 for item in remaining)
        proposals = {
            instrument_key(item.instrument): remaining_target
            * (1.0 if item.role == "core" else 0.5)
            / coefficient_total
            for item in remaining
        }
        capped = [
            item
            for item in remaining
            if proposals[instrument_key(item.instrument)] > MAX_CONSTITUENT_WEIGHT
        ]
        if not capped:
            allocated.update(proposals)
            break
        for item in capped:
            allocated[instrument_key(item.instrument)] = MAX_CONSTITUENT_WEIGHT
            remaining_target -= MAX_CONSTITUENT_WEIGHT
            remaining.remove(item)
    return allocated


def _constituent_weights(
    industry: IndustryDefinition,
    category: str,
) -> dict[str, float]:
    targets = _market_targets(industry, category)
    weights: dict[str, float] = {}
    for market, target in targets.items():
        market_constituents = [
            item for item in industry.constituents if item.instrument.market is market
        ]
        weights.update(_allocate_with_cap(target, market_constituents))
    return weights


def _missing_stamp() -> DataStamp:
    return DataStamp(
        source="industry_catalog",
        as_of=None,
        availability=DataAvailability.UNAVAILABLE,
        message="该标的行情暂不可用",
    )


def _constituent_rows(
    industry: IndustryDefinition,
    quotes: Mapping[str, ObservationValue],
    weights: Mapping[str, float],
) -> list[IndustryConstituent]:
    rows: list[IndustryConstituent] = []
    for item in industry.constituents:
        key = instrument_key(item.instrument)
        quote = quotes.get(key)
        rows.append(
            IndustryConstituent(
                instrument=item.instrument,
                name=item.name,
                role=item.role,
                price=quote.value if quote is not None else None,
                change_pct=quote.change_pct if quote is not None else None,
                weight=weights.get(key, 0),
                stamp=quote.stamp if quote is not None else _missing_stamp(),
            ),
        )
    return rows


def _usable(quote: ObservationValue | None) -> bool:
    return bool(
        quote is not None
        and quote.value is not None
        and quote.change_pct is not None
        and quote.stamp.availability is not DataAvailability.UNAVAILABLE
    )


class IndustryIndexEngine:
    def calculate(
        self,
        industry: IndustryDefinition,
        *,
        category: str,
        quotes: Mapping[str, ObservationValue],
        official: ObservationValue | None = None,
    ) -> IndustryIndexDetail:
        weights = _constituent_weights(industry, category)
        constituents = _constituent_rows(industry, quotes, weights)
        if (
            official is not None
            and official.value is not None
            and official.stamp.availability is not DataAvailability.UNAVAILABLE
        ):
            return IndustryIndexDetail(
                summary=IndustryIndexSummary(
                    id=industry.id,
                    name=industry.name,
                    value=official.value,
                    change_pct=official.change_pct,
                    unit=official.unit,
                    stamp=official.stamp,
                    category=category,
                    method="official",
                    markets=list(industry.markets),
                    coverage_pct=100,
                    missing_markets=[],
                ),
                constituents=constituents,
            )

        usable = {
            key: quote
            for key, quote in quotes.items()
            if key in weights and _usable(quote)
        }
        covered_weight = sum(weights[key] for key in usable)
        coverage_pct = min(100.0, covered_weight * 100)
        missing_markets = [
            market
            for market in industry.markets
            if not any(
                key in usable
                for key, weight in weights.items()
                if weight > 0 and key.startswith(f"{market.value}:")
            )
        ]
        enough_coverage = covered_weight + 1e-12 >= MINIMUM_COVERAGE
        change_pct = (
            sum(weights[key] * (quote.change_pct or 0) for key, quote in usable.items())
            if enough_coverage
            else None
        )
        value = (
            BASE_INDEX_VALUE * (1 + change_pct / 100)
            if change_pct is not None
            else None
        )
        stamp = self._basket_stamp(
            tuple(usable.values()),
            coverage_pct=coverage_pct,
            enough_coverage=enough_coverage,
        )
        return IndustryIndexDetail(
            summary=IndustryIndexSummary(
                id=industry.id,
                name=industry.name,
                value=value,
                change_pct=change_pct,
                unit="点",
                stamp=stamp,
                category=category,
                method="novae_basket",
                markets=list(industry.markets),
                coverage_pct=coverage_pct,
                missing_markets=missing_markets,
            ),
            constituents=constituents,
        )

    @staticmethod
    def _basket_stamp(
        quotes: Sequence[ObservationValue],
        *,
        coverage_pct: float,
        enough_coverage: bool,
    ) -> DataStamp:
        if not enough_coverage:
            availability = DataAvailability.UNAVAILABLE
        elif coverage_pct < 100 - 1e-9:
            availability = DataAvailability.STALE
        else:
            availability = max(
                (quote.stamp.availability for quote in quotes),
                key=AVAILABILITY_PRIORITY.__getitem__,
                default=DataAvailability.UNAVAILABLE,
            )
        timestamps = [quote.stamp.as_of for quote in quotes if quote.stamp.as_of is not None]
        delays = [
            quote.stamp.delay_minutes
            for quote in quotes
            if quote.stamp.delay_minutes is not None
        ]
        sources = sorted({quote.stamp.source for quote in quotes})
        return DataStamp(
            source="novae_basket" + (f":{'+'.join(sources)}" if sources else ""),
            as_of=min(timestamps) if timestamps else None,
            availability=availability,
            delay_minutes=max(delays) if delays else None,
            message=f"NOVAE 篮子指数；有效权重覆盖率 {coverage_pct:.1f}%",
        )
