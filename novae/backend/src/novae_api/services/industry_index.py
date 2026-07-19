from collections.abc import Mapping, Sequence

from novae_api.models.global_observation import (
    AiIndustryCategory,
    DataAvailability,
    DataStamp,
    IndustryConstituent,
    IndustryIndexDetail,
    IndustryMarketSummary,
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
    base_weights: Mapping[str, float],
) -> dict[str, float]:
    if not base_weights:
        return {}
    effective_cap = max(MAX_CONSTITUENT_WEIGHT, 1.0 / len(base_weights))
    remaining = dict(base_weights)
    remaining_target = 1.0
    allocated: dict[str, float] = {}
    while remaining and remaining_target > 1e-12:
        coefficient_total = sum(remaining.values())
        if coefficient_total <= 1e-12:
            break
        proposals = {
            key: remaining_target * base_weight / coefficient_total
            for key, base_weight in remaining.items()
        }
        capped = [
            key
            for key in remaining
            if proposals[key] > effective_cap + 1e-12
        ]
        if not capped:
            allocated.update(proposals)
            break
        for key in capped:
            allocated[key] = effective_cap
            remaining_target -= effective_cap
            remaining.pop(key)
    return allocated


def _constituent_weights(
    industry: IndustryDefinition,
    category: str,
) -> dict[str, float]:
    targets = _market_targets(industry, category)
    base_weights: dict[str, float] = {}
    for market, target in targets.items():
        market_constituents = [
            item for item in industry.constituents if item.instrument.market is market
        ]
        coefficient_total = sum(
            1.0 if item.role == "core" else 0.5
            for item in market_constituents
        )
        for item in market_constituents:
            base_weights[instrument_key(item.instrument)] = (
                target
                * (1.0 if item.role == "core" else 0.5)
                / coefficient_total
            )
    return _allocate_with_cap(base_weights)


def _single_market_weights(
    industry: IndustryDefinition,
    market: MarketCode,
) -> dict[str, float]:
    base_weights = {
        instrument_key(item.instrument): 1.0 if item.role == "core" else 0.5
        for item in industry.constituents
        if item.instrument.market is market
    }
    return _allocate_with_cap(base_weights)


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
    def aggregate_ai_chain(
        self,
        categories: Sequence[AiIndustryCategory],
    ) -> IndustryIndexSummary:
        change_pct, coverage_pct, stamp = self._aggregate_categories(categories)
        markets = [
            market
            for market in MarketCode
            if any(
                summary.market is market
                for category in categories
                for industry in category.industries
                for summary in industry.market_summaries
            )
        ]
        market_summaries: list[IndustryMarketSummary] = []
        for market in markets:
            market_change, market_coverage, market_stamp = self._aggregate_categories(
                categories,
                market=market,
            )
            market_summaries.append(
                IndustryMarketSummary(
                    id=f"ai-chain:{market.value}",
                    name="AI 产业链综合",
                    value=(
                        BASE_INDEX_VALUE * (1 + market_change / 100)
                        if market_change is not None
                        else None
                    ),
                    change_pct=market_change,
                    unit="点",
                    stamp=market_stamp,
                    market=market,
                    method="novae_basket",
                    coverage_pct=market_coverage,
                ),
            )
        return IndustryIndexSummary(
            id="ai-chain",
            name="AI 产业链综合",
            value=(
                BASE_INDEX_VALUE * (1 + change_pct / 100)
                if change_pct is not None
                else None
            ),
            change_pct=change_pct,
            unit="点",
            stamp=stamp,
            category="AI 产业链",
            method="novae_basket",
            markets=markets,
            coverage_pct=coverage_pct,
            missing_markets=[
                summary.market
                for summary in market_summaries
                if summary.value is None
            ],
            market_summaries=market_summaries,
        )

    def _aggregate_categories(
        self,
        categories: Sequence[AiIndustryCategory],
        *,
        market: MarketCode | None = None,
    ) -> tuple[float | None, float, DataStamp]:
        category_rows: list[list[ObservationValue]] = []
        for category in categories:
            if market is None:
                rows: list[ObservationValue] = list(category.industries)
            else:
                rows = [
                    summary
                    for industry in category.industries
                    for summary in industry.market_summaries
                    if summary.market is market
                ]
            if rows:
                category_rows.append(rows)

        weighted: list[tuple[ObservationValue, float]] = []
        category_count = len(category_rows)
        for rows in category_rows:
            item_weight = 1 / category_count / len(rows)
            weighted.extend((row, item_weight) for row in rows)
        usable = [
            (row, weight)
            for row, weight in weighted
            if _usable(row)
        ]
        covered_weight = sum(weight for _, weight in usable)
        coverage_pct = min(100.0, covered_weight * 100)
        enough_coverage = covered_weight + 1e-12 >= MINIMUM_COVERAGE
        change_pct = (
            sum((row.change_pct or 0) * weight for row, weight in usable)
            / covered_weight
            if enough_coverage and covered_weight > 0
            else None
        )
        return (
            round(change_pct, 4) if change_pct is not None else None,
            round(coverage_pct, 1),
            self._aggregate_stamp(
                [row for row, _ in usable],
                coverage_pct=coverage_pct,
                enough_coverage=enough_coverage,
            ),
        )

    @staticmethod
    def _aggregate_stamp(
        rows: Sequence[ObservationValue],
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
                (row.stamp.availability for row in rows),
                key=AVAILABILITY_PRIORITY.__getitem__,
                default=DataAvailability.UNAVAILABLE,
            )
        timestamps = [row.stamp.as_of for row in rows if row.stamp.as_of is not None]
        delays = [
            row.stamp.delay_minutes
            for row in rows
            if row.stamp.delay_minutes is not None
        ]
        return DataStamp(
            source="novae_ai_chain",
            as_of=min(timestamps) if timestamps else None,
            availability=availability,
            delay_minutes=max(delays) if delays else None,
            message=(
                "八类产业等权，类内子指数等权；"
                f"有效权重覆盖率 {coverage_pct:.1f}%"
            ),
        )

    def calculate(
        self,
        industry: IndustryDefinition,
        *,
        category: str,
        quotes: Mapping[str, ObservationValue],
        official: ObservationValue | None = None,
        official_by_market: Mapping[MarketCode, ObservationValue] | None = None,
    ) -> IndustryIndexDetail:
        weights = _constituent_weights(industry, category)
        constituents = _constituent_rows(industry, quotes, weights)
        market_summaries = self._market_summaries(
            industry,
            quotes=quotes,
            official_by_market=official_by_market or {},
        )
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
                    market_summaries=market_summaries,
                ),
                constituents=constituents,
            )

        usable = {
            key: quote
            for key, quote in quotes.items()
            if key in weights and _usable(quote)
        }
        covered_weight = sum(weights[key] for key in usable)
        nominal_weight = sum(weights.values())
        weights_complete = nominal_weight >= 1 - 1e-9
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
        enough_coverage = (
            weights_complete
            and covered_weight + 1e-12 >= MINIMUM_COVERAGE
        )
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
            weights_complete=weights_complete,
            nominal_weight=nominal_weight,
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
                market_summaries=market_summaries,
            ),
            constituents=constituents,
        )

    def _market_summaries(
        self,
        industry: IndustryDefinition,
        *,
        quotes: Mapping[str, ObservationValue],
        official_by_market: Mapping[MarketCode, ObservationValue],
    ) -> list[IndustryMarketSummary]:
        summaries: list[IndustryMarketSummary] = []
        for market in industry.markets:
            official = official_by_market.get(market)
            if (
                official is not None
                and official.value is not None
                and official.stamp.availability is not DataAvailability.UNAVAILABLE
            ):
                summaries.append(
                    IndustryMarketSummary(
                        id=f"{industry.id}:{market.value}",
                        name=industry.name,
                        value=official.value,
                        change_pct=official.change_pct,
                        unit=official.unit,
                        stamp=official.stamp,
                        market=market,
                        method="official",
                        coverage_pct=100,
                    ),
                )
                continue

            weights = _single_market_weights(industry, market)
            usable = {
                key: quote
                for key, quote in quotes.items()
                if key in weights and _usable(quote)
            }
            covered_weight = sum(weights[key] for key in usable)
            nominal_weight = sum(weights.values())
            weights_complete = nominal_weight >= 1 - 1e-9
            coverage_pct = min(100.0, covered_weight * 100)
            enough_coverage = (
                weights_complete
                and covered_weight + 1e-12 >= MINIMUM_COVERAGE
            )
            change_pct = (
                sum(
                    weights[key] * (quote.change_pct or 0)
                    for key, quote in usable.items()
                )
                if enough_coverage
                else None
            )
            value = (
                BASE_INDEX_VALUE * (1 + change_pct / 100)
                if change_pct is not None
                else None
            )
            summaries.append(
                IndustryMarketSummary(
                    id=f"{industry.id}:{market.value}",
                    name=industry.name,
                    value=value,
                    change_pct=change_pct,
                    unit="点",
                    stamp=self._basket_stamp(
                        tuple(usable.values()),
                        coverage_pct=coverage_pct,
                        enough_coverage=enough_coverage,
                        weights_complete=weights_complete,
                        nominal_weight=nominal_weight,
                    ),
                    market=market,
                    method="novae_basket",
                    coverage_pct=coverage_pct,
                ),
            )
        return summaries

    @staticmethod
    def _basket_stamp(
        quotes: Sequence[ObservationValue],
        *,
        coverage_pct: float,
        enough_coverage: bool,
        weights_complete: bool,
        nominal_weight: float,
    ) -> DataStamp:
        if not weights_complete or not enough_coverage:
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
        message = (
            f"NOVAE 篮子指数；权重无法完整分配（已分配 {nominal_weight * 100:.1f}%）"
            if not weights_complete
            else f"NOVAE 篮子指数；有效权重覆盖率 {coverage_pct:.1f}%"
        )
        return DataStamp(
            source="novae_basket" + (f":{'+'.join(sources)}" if sources else ""),
            as_of=min(timestamps) if timestamps else None,
            availability=availability,
            delay_minutes=max(delays) if delays else None,
            message=message,
        )
