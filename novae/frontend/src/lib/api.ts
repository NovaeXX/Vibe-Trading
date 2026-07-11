export type MarketPhase =
  | "pre_market"
  | "intraday"
  | "lunch_break"
  | "after_close"
  | "holiday";

export type CacheState = "fresh" | "cached" | "stale" | "unavailable";
export type DataMode = "live" | "previous_close" | "official_close";
export type SectionState = "fresh" | "cached" | "stale" | "unavailable";
export type BoardKind = "industry" | "concept";

export interface DataMeta {
  source: string;
  as_of: string;
  trade_date: string;
  market_phase: MarketPhase;
  cache_state: CacheState;
  warnings: string[];
}

export interface MarketQuote {
  code: string;
  exchange: string | null;
  name: string;
  price: number | null;
  pct: number | null;
  volume: number | null;
  amount: number | null;
  turnover: number | null;
  previous_close?: number | null;
  open?: number | null;
  high?: number | null;
  low?: number | null;
  pe_ttm?: number | null;
  pe_static?: number | null;
  pb?: number | null;
  market_cap?: number | null;
  float_market_cap?: number | null;
  limit_up?: number | null;
  limit_down?: number | null;
  volume_ratio?: number | null;
  amplitude?: number | null;
  timestamp: string | null;
}

export interface BoardSnapshot {
  rank: number;
  kind: BoardKind;
  code: string;
  name: string;
  pct: number | null;
  up_count: number | null;
  down_count: number | null;
  leader: string | null;
  leader_pct: number | null;
}

export interface MarketSentiment {
  trade_date: string;
  limit_up_count: number | null;
  broken_limit_count: number | null;
  limit_down_count: number | null;
  break_rate: number | null;
  max_streak: number | null;
  streak_ladder: Record<string, number>;
}

export interface MarketOverviewPayload {
  meta: DataMeta;
  data_mode: DataMode;
  indices: MarketQuote[];
  industries: BoardSnapshot[];
  concepts: BoardSnapshot[];
  sentiment: MarketSentiment | null;
  sections: Record<"indices" | "industries" | "concepts" | "sentiment", SectionState>;
}

export interface MarketOverviewRequest {
  force?: boolean;
  signal?: AbortSignal;
}

export type MarketOverviewLoader = (
  request?: MarketOverviewRequest,
) => Promise<MarketOverviewPayload>;

export async function getMarketOverview(
  request: MarketOverviewRequest = {},
): Promise<MarketOverviewPayload> {
  const query = request.force ? "?refresh=true" : "";
  const response = await fetch(`/api/novae/v1/market/overview${query}`, {
    headers: { Accept: "application/json" },
    cache: "no-store",
    signal: request.signal,
  });
  if (!response.ok) {
    throw new Error(`市场数据请求失败（${response.status}）`);
  }
  return (await response.json()) as MarketOverviewPayload;
}
