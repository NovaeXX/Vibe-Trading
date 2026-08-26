import { readJson, writeJson, type ApiRequest } from "./apiClient";
import type { MarketQuote, RiskGate } from "./api";

export type AuctionFormalState =
  | "triggered"
  | "confirm_open"
  | "weak"
  | "blocked"
  | "untradeable"
  | "incomplete";

export type AuctionExecutionState = "pending_order" | "allow" | "wait" | "cancel" | "untradeable";
export type AuctionMarketPhase =
  | "auction_preview"
  | "auction_final"
  | "open_execution"
  | "early_intraday"
  | "intraday"
  | "closed";
export type AuctionViewMode = "observation" | "preview" | "formal" | "review";
export type AuctionObservationTier = "core" | "reserve";
export type AuctionTradeState = "open" | "exit_pending" | "closed";
export type AuctionTradeEventKind = "entry" | "hold" | "exit_pending" | "exit";
export type AuctionDragonTigerState =
  | "verified_not_listed"
  | "verified_listed"
  | "unverified";

export interface FinalAuctionSnapshot {
  trade_date: string;
  source_timestamp: string;
  price: number;
  previous_close: number;
  limit_up: number;
  volume: number | null;
  amount: number | null;
  source: string;
}

export interface AuctionScoreBreakdown {
  market_sentiment: number | null;
  sector_strength: number | null;
  previous_board: number | null;
  final_auction: number | null;
  popularity_fund: number | null;
  total: number;
  inputs: Record<string, unknown>;
  missing_reasons: Record<string, string>;
  coverage_pct?: number;
  critical_missing_reasons?: Record<string, string>;
  auxiliary_missing_reasons?: Record<string, string>;
}

export interface AuctionSignal {
  id: string;
  trade_date: string;
  code: string;
  exchange: "SH" | "SZ";
  name: string;
  strategy_version: string;
  score: number;
  formal_state: AuctionFormalState;
  breakdown: AuctionScoreBreakdown;
  final_auction: FinalAuctionSnapshot | null;
  risk_gate: RiskGate;
  risk_flags: string[];
  created_at: string;
}

export interface AuctionRow {
  signal: AuctionSignal;
  execution_state: AuctionExecutionState | null;
  execution_reason: string | null;
  quote: MarketQuote | null;
  trade?: AuctionSimulatedTrade | null;
}

export interface AuctionSimulatedTrade {
  id: string;
  signal_id: string;
  strategy_version: string;
  code: string;
  exchange: "SH" | "SZ";
  name: string;
  state: AuctionTradeState;
  entry_timestamp: string;
  entry_price: number;
  highest_price: number;
  mark_price: number | null;
  mark_return_pct: number | null;
  mark_timestamp: string | null;
  weakness_confirmations: number;
  pending_exit_reason: string | null;
  exit_timestamp: string | null;
  exit_price: number | null;
  exit_reason: string | null;
  return_pct: number | null;
  holding_trade_days: number;
  last_evaluated_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface AuctionReviewRow extends AuctionRow {
  trade: AuctionSimulatedTrade | null;
}

export interface AuctionCandidate {
  code: string;
  exchange: "SH" | "SZ";
  name: string;
  priority: number;
  sources: string[];
  industry?: string | null;
  reason?: string | null;
  hot_rank?: number | null;
  popularity_rank?: number | null;
  popularity_score?: number | null;
  popularity_rank_change?: number | null;
  popularity_change_pct?: number | null;
  popularity_source?: string | null;
  previous_limit_days?: number | null;
  first_seal?: string | null;
  seal_fund?: number | null;
  break_times?: number | null;
  amount?: number | null;
  float_cap?: number | null;
  turnover?: number | null;
  board_stat?: string | null;
  popularity_tag?: string | null;
}

export interface AuctionObservationBreakdown {
  board_acceptance: number | null;
  sector_theme: number | null;
  popularity_fund: number | null;
  market_sentiment: number | null;
  dragon_tiger_adjustment: number;
  total: number;
  coverage_pct: number;
  missing_reasons: Record<string, string>;
}

export interface AuctionObservation {
  id: string;
  target_trade_date: string;
  source_trade_date: string;
  strategy_version: string;
  candidate: AuctionCandidate;
  score: number;
  tier: AuctionObservationTier;
  breakdown: AuctionObservationBreakdown;
  risk_gate: RiskGate;
  risk_flags: string[];
  dragon_tiger_state: AuctionDragonTigerState;
  evidence: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface AuctionObservationRow {
  observation: AuctionObservation;
  quote: MarketQuote | null;
}

export interface AuctionRankingData {
  strategy_version: string;
  phase: AuctionMarketPhase;
  view_mode: AuctionViewMode;
  stale_from_phase?: AuctionMarketPhase;
  target_trade_date: string | null;
  review_trade_date: string | null;
  review_rows: AuctionReviewRow[];
  trade_rows: AuctionSimulatedTrade[];
  observation_rows: AuctionObservationRow[];
  rows: AuctionRow[];
  warnings: string[];
}

export interface AuctionRankingPayload {
  data: AuctionRankingData;
  updated_at: string | null;
  phase: AuctionMarketPhase;
  recommended_poll_ms: number;
  degraded: boolean;
  last_error: string | null;
}

export interface AuctionExecutionEvent {
  id: string;
  signal_id: string;
  state: AuctionExecutionState;
  source_timestamp: string;
  reference_price: number | null;
  reason: string;
  payload: Record<string, unknown>;
  created_at: string;
}

export interface AuctionTradeEvent {
  id: string;
  trade_id: string;
  kind: AuctionTradeEventKind;
  source_timestamp: string;
  reference_price: number | null;
  reason: string;
  evidence: Record<string, unknown>;
  created_at: string;
}

export interface AuctionOutcome {
  signal_id: string;
  executable: boolean;
  exclusion_reason: string | null;
  entry_timestamp: string | null;
  entry_price: number | null;
  exit_timestamp: string | null;
  exit_price: number | null;
  exit_reason: string | null;
  baseline_open_price: number | null;
  return_1d: number | null;
  return_3d: number | null;
  return_5d: number | null;
  baseline_return_1d: number | null;
  baseline_return_3d: number | null;
  baseline_return_5d: number | null;
  max_favorable_1d: number | null;
  max_adverse_1d: number | null;
  next_day_limit_up: boolean | null;
  completed_at: string;
}

export interface AuctionDetailPayload {
  signal: AuctionSignal;
  execution_events: AuctionExecutionEvent[];
  outcome: AuctionOutcome | null;
  simulated_trade?: AuctionSimulatedTrade | null;
  trade_events?: AuctionTradeEvent[];
}

export interface AuctionObservationDetailPayload {
  observation: AuctionObservation;
}

export interface AuctionPerformancePayload {
  strategy_version: string;
  formal_signal_count: number;
  triggered_signal_count: number;
  execution_sample_count: number;
  baseline_sample_count: number;
  covered_trade_days: number;
  ready: boolean;
  minimum_samples: number;
  minimum_trade_days: number;
  win_rate_1d: number | null;
  win_rate_3d: number | null;
  win_rate_5d: number | null;
  baseline_win_rate_1d: number | null;
  average_return_1d: number | null;
  median_return_1d: number | null;
  average_return_3d: number | null;
  average_return_5d: number | null;
  average_max_favorable_1d: number | null;
  average_max_adverse_1d: number | null;
  daily_equal_weight_win_rate: number | null;
  next_day_limit_up_rate: number | null;
  execution_coverage_pct: number | null;
  cancel_count: number;
  untradeable_count: number;
  missed_opportunity_rate: number | null;
  maximum_drawdown_pct: number | null;
  completed_trade_count: number;
  closed_trades: AuctionSimulatedTrade[];
  open_trade_count: number;
  open_trades: AuctionSimulatedTrade[];
  trade_win_rate: number | null;
  average_trade_return: number | null;
  average_open_return: number | null;
  trade_maximum_drawdown_pct: number | null;
}

export type AuctionLoader = (request?: ApiRequest) => Promise<AuctionRankingPayload>;
export type AuctionPerformanceLoader = (
  request?: ApiRequest,
) => Promise<AuctionPerformancePayload>;
export type AuctionDetailLoader = (
  code: string,
  request?: ApiRequest,
  signalId?: string,
) => Promise<AuctionDetailPayload>;
export type AuctionObservationDetailLoader = (
  code: string,
  request?: ApiRequest,
) => Promise<AuctionObservationDetailPayload>;
export type AuctionRefreshLoader = () => Promise<AuctionRankingPayload>;

export interface AuctionPhaseMismatchWarning {
  event: "auction_phase_mismatch";
  top_level_phase: AuctionMarketPhase;
  data_phase: AuctionMarketPhase;
}

export const auctionApiLogger = {
  warn(event: AuctionPhaseMismatchWarning): void {
    console.warn("[novae auction api]", event);
  },
};

const auctionMarketPhases: AuctionMarketPhase[] = [
  "auction_preview",
  "auction_final",
  "open_execution",
  "early_intraday",
  "intraday",
  "closed",
];

const auctionViewModes: AuctionViewMode[] = ["observation", "preview", "formal", "review"];

function isAuctionMarketPhase(value: unknown): value is AuctionMarketPhase {
  return typeof value === "string" && auctionMarketPhases.includes(value as AuctionMarketPhase);
}

function isAuctionViewMode(value: unknown): value is AuctionViewMode {
  return typeof value === "string" && auctionViewModes.includes(value as AuctionViewMode);
}

function defaultAuctionViewMode(phase: AuctionMarketPhase): AuctionViewMode {
  if (phase === "closed") return "review";
  if (phase === "auction_preview") return "preview";
  return "formal";
}

function normalizeAuctionRanking(
  payload: Partial<AuctionRankingPayload> & {
    data?: Partial<AuctionRankingData> | null;
  },
): AuctionRankingPayload {
  const rawTopLevelPhase = isAuctionMarketPhase(payload.phase) ? payload.phase : null;
  const rawDataPhase = isAuctionMarketPhase(payload.data?.phase) ? payload.data.phase : null;
  if (rawTopLevelPhase !== null && rawDataPhase !== null && rawDataPhase !== rawTopLevelPhase) {
    auctionApiLogger.warn({
      event: "auction_phase_mismatch",
      top_level_phase: rawTopLevelPhase,
      data_phase: rawDataPhase,
    });
  }
  const phase = rawDataPhase ?? rawTopLevelPhase ?? "closed";
  return {
    data: {
      strategy_version: payload.data?.strategy_version ?? "",
      phase,
      view_mode: isAuctionViewMode(payload.data?.view_mode)
        ? payload.data.view_mode
        : defaultAuctionViewMode(phase),
      stale_from_phase: isAuctionMarketPhase(payload.data?.stale_from_phase)
        ? payload.data.stale_from_phase
        : undefined,
      target_trade_date: typeof payload.data?.target_trade_date === "string"
        ? payload.data.target_trade_date
        : null,
      review_trade_date: typeof payload.data?.review_trade_date === "string"
        ? payload.data.review_trade_date
        : null,
      review_rows: Array.isArray(payload.data?.review_rows)
        ? payload.data.review_rows
        : [],
      trade_rows: Array.isArray(payload.data?.trade_rows)
        ? payload.data.trade_rows
        : [],
      observation_rows: Array.isArray(payload.data?.observation_rows)
        ? payload.data.observation_rows
        : [],
      rows: Array.isArray(payload.data?.rows) ? payload.data.rows : [],
      warnings: Array.isArray(payload.data?.warnings) ? payload.data.warnings : [],
    },
    updated_at: payload.updated_at ?? null,
    phase,
    recommended_poll_ms: Math.max(1_000, payload.recommended_poll_ms ?? 1_000),
    degraded: payload.degraded ?? false,
    last_error: payload.last_error ?? null,
  };
}

export async function getAuctionRanking(
  request: ApiRequest = {},
): Promise<AuctionRankingPayload> {
  const payload = await readJson<Partial<AuctionRankingPayload>>(
    "/api/novae/v1/radar/auction",
    "竞价策略请求失败",
    request,
  );
  return normalizeAuctionRanking(payload);
}

export function getAuctionPerformance(
  request: ApiRequest = {},
): Promise<AuctionPerformancePayload> {
  return readJson(
    "/api/novae/v1/radar/auction/performance",
    "竞价策略表现请求失败",
    request,
  );
}

export function getAuctionDetail(
  code: string,
  request: ApiRequest = {},
  signalId?: string,
): Promise<AuctionDetailPayload> {
  const query = signalId ? `?signal_id=${encodeURIComponent(signalId)}` : "";
  return readJson(
    `/api/novae/v1/radar/auction/${encodeURIComponent(code)}${query}`,
    "竞价策略详情请求失败",
    request,
  );
}

export function getAuctionObservationDetail(
  code: string,
  request: ApiRequest = {},
): Promise<AuctionObservationDetailPayload> {
  return readJson(
    `/api/novae/v1/radar/auction/observations/${encodeURIComponent(code)}`,
    "竞价观察详情请求失败",
    request,
  );
}

export async function refreshAuction(): Promise<AuctionRankingPayload> {
  const payload = await writeJson<Partial<AuctionRankingPayload>>(
    "/api/novae/v1/radar/auction/refresh",
    "POST",
    "竞价策略刷新失败",
  );
  return normalizeAuctionRanking(payload);
}
