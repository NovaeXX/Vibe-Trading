import type {
  IndustryIndexSummary,
  MarketCode,
  ObservationValue,
} from "./api";


export type ObservationMarket = "ALL" | MarketCode;

export const OBSERVATION_MARKET_KEY = "novae.observation.market";
export const OBSERVATION_MARKETS: ObservationMarket[] = ["ALL", "A", "US", "KR", "JP"];
export const observationMarketLabels: Record<ObservationMarket, string> = {
  ALL: "全部",
  A: "A股",
  US: "美股",
  KR: "韩股",
  JP: "日股",
};
const ALL_ONLY_FACTOR_IDS = new Set([
  "brent",
  "dollar-index",
  "gold",
  "silver",
  "treasury-2y",
  "treasury-10y",
]);

interface StorageReader {
  getItem(key: string): string | null;
}

interface StorageWriter extends StorageReader {
  setItem(key: string, value: string): void;
}

function sessionParts(now: Date, timeZone: string) {
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone,
    weekday: "short",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).formatToParts(now);
  const value = (type: Intl.DateTimeFormatPartTypes) =>
    parts.find((part) => part.type === type)?.value ?? "";
  return {
    weekday: value("weekday"),
    minutes: Number(value("hour")) * 60 + Number(value("minute")),
  };
}

function isWeekday(value: string): boolean {
  return value !== "Sat" && value !== "Sun";
}

function inSession(
  now: Date,
  timeZone: string,
  openMinutes: number,
  closeMinutes: number,
): boolean {
  const parts = sessionParts(now, timeZone);
  return isWeekday(parts.weekday)
    && parts.minutes >= openMinutes
    && parts.minutes <= closeMinutes;
}

export function resolveInitialObservationMarket(
  storage: StorageReader,
  now: Date,
): ObservationMarket {
  const stored = storage.getItem(OBSERVATION_MARKET_KEY);
  if (OBSERVATION_MARKETS.includes(stored as ObservationMarket)) {
    return stored as ObservationMarket;
  }
  if (inSession(now, "Asia/Shanghai", 9 * 60 + 30, 15 * 60)) return "A";
  if (inSession(now, "America/New_York", 9 * 60 + 30, 16 * 60)) return "US";
  return "ALL";
}

export function storeObservationMarket(
  storage: StorageWriter,
  market: ObservationMarket,
): void {
  storage.setItem(OBSERVATION_MARKET_KEY, market);
}

export function filterObservationsForMarket(
  values: ObservationValue[],
  market: ObservationMarket,
): ObservationValue[] {
  if (market === "ALL") return values;
  return values.filter((value) => {
    if (ALL_ONLY_FACTOR_IDS.has(value.id)) return false;
    if (value.id === "vix") return market === "US";
    return value.market === market;
  });
}

export function projectIndustryForMarket(
  industry: IndustryIndexSummary,
  market: ObservationMarket,
): IndustryIndexSummary | null {
  if (market === "ALL") return industry;
  const selected = industry.market_summaries?.find((item) => item.market === market);
  if (!selected) return null;
  return {
    ...industry,
    value: selected.value,
    change_pct: selected.change_pct,
    market: selected.market,
    unit: selected.unit,
    stamp: selected.stamp,
    method: selected.method,
    markets: [market],
    coverage_pct: selected.coverage_pct,
    missing_markets: selected.value == null ? [market] : [],
  };
}
