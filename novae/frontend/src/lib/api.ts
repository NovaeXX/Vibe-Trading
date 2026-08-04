import { loadConnectionSettings } from "./connectionSettings";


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
export type RiskGate = "passed" | "caution" | "blocked";
export type JobStatus = "queued" | "running" | "succeeded" | "failed";
export type EntryState =
  | "ready"
  | "near_entry"
  | "wait_pullback"
  | "not_participating"
  | "wait_confirmation"
  | "do_not_chase"
  | "blocked"
  | "insufficient_data";
export type GrowthStage =
  | "accelerating"
  | "expanding"
  | "mature"
  | "repair"
  | "insufficient_data";

export type MarketCode = "A" | "US" | "KR" | "JP";
export type DataAvailability = "live" | "delayed" | "stale" | "unavailable";

export interface InstrumentId {
  market: MarketCode;
  symbol: string;
}

export interface DataStamp {
  source: string;
  as_of: string | null;
  availability: DataAvailability;
  delay_minutes: number | null;
  message: string | null;
}

export interface ObservationValue {
  id: string;
  name: string;
  value: number | null;
  change_pct: number | null;
  market?: MarketCode | null;
  unit: string | null;
  stamp: DataStamp;
}

export interface IndustryMarketSummary extends ObservationValue {
  market: MarketCode;
  method: "official" | "novae_basket";
  coverage_pct: number;
}

export interface IndustryIndexSummary extends ObservationValue {
  category: string;
  method: "official" | "novae_basket";
  markets: MarketCode[];
  coverage_pct: number;
  missing_markets: MarketCode[];
  market_summaries?: IndustryMarketSummary[];
}

export interface IndustryConstituent {
  instrument: InstrumentId;
  name: string;
  role: "core" | "secondary";
  price: number | null;
  change_pct: number | null;
  weight: number | null;
  stamp: DataStamp;
}

export interface IndustryIndexDetail {
  summary: IndustryIndexSummary;
  constituents: IndustryConstituent[];
}

export interface AiIndustryCategory {
  id: string;
  name: string;
  industries: IndustryIndexSummary[];
}

export interface DataWarning {
  scope: string;
  code: string;
  message: string;
}

export interface GlobalObservationPayload {
  generated_at: string;
  macro_factors: ObservationValue[];
  global_industries: IndustryIndexSummary[];
  ai_chain_index: IndustryIndexSummary | null;
  ai_categories: AiIndustryCategory[];
  warnings: DataWarning[];
}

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

export interface JobState {
  id: string;
  kind: string;
  status: JobStatus;
  started_at: string | null;
  finished_at: string | null;
  error: string | null;
  created_at: string;
  updated_at: string;
}

export interface TechnicalSnapshot {
  ma5: number;
  ma10: number;
  ma20: number;
  ma60?: number | null;
  ma200?: number | null;
  atr14: number;
  atr_percent?: number | null;
  atr_lower?: number | null;
  atr_upper?: number | null;
  rsi14?: number | null;
  rsi_state?: "extreme_oversold" | "recovering" | "pullback" | "strong" | "overheated" | null;
  bull_confirmation_sessions_ago?: number | null;
  trend_state?: "bull" | "bear" | "range" | null;
  support: number;
  resistance: number;
  trend_score: number;
  fibonacci_score?: number | null;
  fibonacci_state?: "breakout" | "shallow_pullback" | "golden_pullback" | "deep_pullback" | "bear_rebound" | "invalidated" | null;
  fibonacci_swing_low?: number | null;
  fibonacci_swing_high?: number | null;
  fibonacci_23_6?: number | null;
  fibonacci_38_2?: number | null;
  fibonacci_50?: number | null;
  fibonacci_61_8?: number | null;
  fibonacci_78_6?: number | null;
  as_of?: string | null;
}

export interface OpportunityScoreSnapshot {
  base_value_score: number;
  intraday_opportunity_score: number | null;
  intraday_adjustment: number;
  current_opportunity_score: number;
  intraday_coverage_pct: number;
}

export interface MarketHeatSnapshot {
  score: number | null;
  state: "panic" | "weak" | "neutral" | "active" | "hot" | "unavailable";
  components: Record<string, number | null>;
  coverage_pct: number;
  degraded: boolean;
  reason: string | null;
}

export interface HistoricalPerformance {
  sample_count: number;
  reliability?: "insufficient" | "provisional" | "reliable";
  minimum_required?: number;
  win_rate_1d: number | null;
  win_rate_3d: number | null;
  win_rate_5d: number | null;
  avg_return_1d: number | null;
  avg_return_3d: number | null;
  avg_return_5d: number | null;
  note: string;
}

export interface EntryPlan {
  state: EntryState;
  setup?: "trend_pullback" | "volume_breakout" | "range_stabilization" | null;
  entry_low: number | null;
  entry_high: number | null;
  target_low: number | null;
  target_high: number | null;
  stop_loss: number | null;
  trailing_stop?: number | null;
  risk_reward_ratio: number | null;
  break_even_win_rate?: number | null;
  confirmation_price?: number | null;
  minimum_volume_ratio?: number | null;
  missing_conditions?: string[];
  trigger: string;
  rationale: string;
}

export interface RadarRow {
  rank: number;
  code: string;
  exchange: "SH" | "SZ";
  name: string;
  score: number;
  opportunity?: OpportunityScoreSnapshot | null;
  confidence: number;
  timing_score: number | null;
  risk_gate: RiskGate;
  risk_flags: string[];
  risk_data_complete: boolean;
  dimension_scores: Record<string, number | null>;
  contributions: Record<string, number>;
  missing_dimensions: string[];
  quote: MarketQuote;
  sector: string | null;
  catalyst_labels: string[];
  historical: HistoricalPerformance;
  technical: TechnicalSnapshot | null;
  entry_plan: EntryPlan;
  rank_change: number | null;
  dragon_tiger: DragonTigerSummary | null;
  unlock: UnlockSummary | null;
  announcements: AnnouncementRiskSummary[];
}

export interface DragonTigerSummary {
  latest_date: string;
  appearances_20d: number;
  net_buy: number;
  turnover: number | null;
  reasons: string[];
  institutional_net: number | null;
  anomaly: boolean;
}

export interface UnlockSummary {
  next_date: string;
  ratio: number;
  max_ratio_date: string;
  shares: number | null;
  stock_type: string | null;
}

export interface AnnouncementRiskSummary {
  id: string;
  title: string;
  published_at: string;
  category: string | null;
  url: string;
  pdf_url: string | null;
  risk_level: "info" | "caution" | "blocked";
  parse_status: "metadata" | "ready" | "unparseable" | "failed";
}

export interface DimensionQuality {
  available_count: number;
  total_count: number;
  coverage_pct: number;
  source: string;
  as_of: string | null;
  degraded: boolean;
  reason: string | null;
}

export interface RadarDataQuality {
  dimensions: Record<string, DimensionQuality>;
  complete_dimensions: string[];
  missing_dimensions: string[];
  stale_dimensions: string[];
}

export interface RadarRankingPayload {
  meta: DataMeta;
  score_version: string;
  shadow_strategy_version?: string | null;
  universe_count: number;
  eligible_count: number;
  candidate_count: number;
  blocked_count: number;
  market_heat?: MarketHeatSnapshot | null;
  data_quality: RadarDataQuality;
  rows: RadarRow[];
}

export type AuctionFormalState =
  | "triggered"
  | "confirm_open"
  | "weak"
  | "blocked"
  | "untradeable"
  | "incomplete";

export type AuctionExecutionState = "allow" | "wait" | "cancel" | "untradeable";
export type AuctionMarketPhase =
  | "auction_preview"
  | "auction_final"
  | "open_execution"
  | "intraday"
  | "closed";
export type AuctionViewMode = "observation" | "preview" | "formal";
export type AuctionObservationTier = "core" | "reserve";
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
  volume: number;
  amount: number;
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
  /** Defaults to 100 for Task 4 backend responses; optional for older snapshots. */
  coverage_pct?: number;
  /** Defaults to an empty object in Task 4 backend responses. */
  critical_missing_reasons?: Record<string, string>;
  /** Defaults to an empty object in Task 4 backend responses. */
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
  previous_limit_days?: number | null;
  first_seal?: string | null;
  seal_fund?: number | null;
  break_times?: number | null;
  amount?: number | null;
  float_cap?: number | null;
  turnover?: number | null;
  board_stat?: string | null;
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
  target_trade_date: string | null;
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

export interface AuctionOutcome {
  signal_id: string;
  executable: boolean;
  exclusion_reason: string | null;
  entry_timestamp: string | null;
  entry_price: number | null;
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
}

export interface Announcement {
  id: string;
  code: string;
  title: string;
  category: string | null;
  published_at: string;
  url: string;
  pdf_url: string | null;
}

export interface AnnouncementListResponse {
  source: string;
  as_of: string;
  announcements: Announcement[];
  warnings: string[];
}

export interface AnnouncementContent {
  announcement_id: string;
  status: "ready" | "unparseable" | "failed";
  text: string | null;
  source_url: string;
  parsed_at: string;
  error: string | null;
}

export interface AuthStatus {
  authorized: boolean;
  expires_at: string | null;
  scope: "owner" | "member" | null;
  personal_api_enabled: boolean;
}

export interface ServerWatchlistItem extends InstrumentId {
  code?: string;
  name: string;
  added_at: string;
}

export interface ServerWatchlist {
  market: MarketCode;
  name: string;
  items: ServerWatchlistItem[];
}

export interface ConnectRequest {
  credential: string;
  provider?: string;
  model?: string;
  base_url?: string;
}

export interface PortfolioPositionInput {
  market: MarketCode;
  symbol: string;
  name?: string | null;
  quantity: number;
  average_cost: number;
}

export interface PortfolioPositionUpdate {
  name?: string | null;
  quantity?: number;
  average_cost?: number;
}

export interface PortfolioPosition {
  id: string;
  market: MarketCode;
  symbol: string;
  code?: string | null;
  name: string;
  quantity: number;
  average_cost: number;
  latest_price?: number | null;
  market_value?: number | null;
  unrealized_pnl?: number | null;
  return_percent?: number | null;
  quote_available: boolean;
  quote_as_of?: string | null;
  created_at: string;
  updated_at: string;
}

export interface PortfolioPositionsResponse {
  items: PortfolioPosition[];
  quote_warning?: string | null;
}

export interface DecisionSnapshot {
  code: string;
  exchange: "SH" | "SZ";
  name: string;
  sector?: string | null;
  quote: MarketQuote;
  score: number | null;
  dimension_scores?: Record<string, number | null>;
  historical?: HistoricalPerformance;
  confidence: number;
  risk_gate: RiskGate;
  risk_flags: string[];
  technical?: TechnicalSnapshot | null;
  entry_plan: EntryPlan;
  generated_at: string;
  data_as_of: string;
  warnings: string[];
}

export interface DecisionSnapshotBatch {
  snapshots: DecisionSnapshot[];
  errors: Record<string, string>;
}

export type DecisionSnapshotLoader = (codes: string[]) => Promise<DecisionSnapshotBatch>;
export type DecisionSnapshotSingleLoader = (code: string) => Promise<DecisionSnapshot>;

export type DiagnosisDimensionCode =
  | "technical"
  | "news"
  | "fund_flow"
  | "financial"
  | "valuation";

export interface DiagnosisDimension {
  code: DiagnosisDimensionCode;
  name: string;
  score: number | null;
  conclusion: string;
  evidence: string[];
  as_of?: string | null;
  completeness_pct: number;
  sources: string[];
  unavailable_reason?: string | null;
}

export interface StockDiagnosis {
  code: string;
  exchange: "SH" | "SZ";
  name: string;
  current_price?: number | null;
  generated_at: string;
  data_as_of: string;
  overall_score?: number | null;
  conclusion: string;
  dimensions: DiagnosisDimension[];
  technical?: TechnicalSnapshot | null;
  entry_plan: EntryPlan;
  warnings: string[];
  cached: boolean;
  ai_summary?: string | null;
}

export type NewsCategory =
  | "policy_macro"
  | "industry_tech"
  | "company"
  | "capital_regulatory"
  | "commodity"
  | "index";
export type ImpactDirection = "bullish" | "bearish" | "neutral" | "unknown";
export type AnalysisStatus = "completed" | "facts_only";

export interface ImpactTarget {
  kind: "stock" | "industry" | "commodity" | "index";
  id: string;
  name: string;
  market: MarketCode | null;
  relation: "explicit" | "inferred";
}

export interface NewsEventAnalysis {
  event_id: string;
  title: string;
  category: NewsCategory;
  published_at: string;
  source_names: string[];
  content?: string | null;
  summary: string;
  targets: ImpactTarget[];
  direction: ImpactDirection;
  strength: "low" | "medium" | "high" | null;
  horizon: "intraday" | "short" | "medium" | "long" | null;
  evidence_event_ids: string[];
  caveat: string | null;
}

export interface DailyNewsReportContent {
  schema_version: "news-report-v1";
  generated_at: string;
  window_start: string;
  window_end: string;
  source_news_count: number;
  retained_event_count: number;
  status: AnalysisStatus;
  events: NewsEventAnalysis[];
  warnings: string[];
}

export interface ReportVersion {
  id: string;
  owner_id: string;
  report_type: string;
  content_hash: string;
  status: "queued" | "running" | "succeeded" | "failed";
  content_markdown: string | null;
  content: DailyNewsReportContent | null;
  data_as_of: string;
  created_at: string;
  metadata: Record<string, unknown>;
}

export interface DailyReportReadResponse {
  report: ReportVersion | null;
  refresh_job: JobState | null;
  message: string | null;
}

export interface ReportHistoryResponse {
  reports: ReportVersion[];
}

export interface RadarReadResponse {
  data: RadarRankingPayload | null;
  refresh_job: JobState | null;
  message: string | null;
}

export interface FundamentalProfile {
  report_period: string | null;
  financial_periods: number;
  revenue_yoy: number | null;
  net_profit_yoy: number | null;
  gross_margin: number | null;
  net_margin: number | null;
  debt_ratio: number | null;
  current_ratio: number | null;
  ocf_to_profit: number | null;
  roe: number | null;
  rd_ratio: number | null;
  pe_ttm: number | null;
  pb: number | null;
  market_cap: number | null;
  revenue: number | null;
  net_profit: number | null;
  operating_cash_flow: number | null;
  missing_fields: string[];
}

export interface PotentialRow {
  rank: number;
  code: string;
  exchange: "SH" | "SZ";
  name: string;
  score: number;
  confidence: number;
  growth_stage: GrowthStage;
  risk_gate: RiskGate;
  risk_flags: string[];
  dimension_scores: Record<string, number | null>;
  contributions: Record<string, number>;
  missing_dimensions: string[];
  quote: MarketQuote;
  fundamentals: FundamentalProfile;
  technical: TechnicalSnapshot | null;
  sector: string | null;
  catalyst_labels: string[];
  research_summary: string;
  rank_change: number | null;
}

export interface PotentialRankingPayload {
  meta: DataMeta;
  score_version: string;
  method_note: string;
  universe_count: number;
  eligible_count: number;
  candidate_count: number;
  deep_candidate_count: number;
  blocked_count: number;
  rows: PotentialRow[];
}

export interface PotentialReadResponse {
  data: PotentialRankingPayload | null;
  refresh_job: JobState | null;
  message: string | null;
}

export interface LiveQuoteBatch {
  meta: DataMeta;
  requested_count: number;
  quotes: MarketQuote[];
  missing_symbols: string[];
}

export interface SparklinePoint {
  timestamp: string;
  price: number;
}

export interface SparklineSeries {
  code: string;
  exchange: "SH" | "SZ";
  points: SparklinePoint[];
}

export interface SparklineBatch {
  meta: DataMeta;
  requested_count: number;
  series: SparklineSeries[];
  missing_symbols: string[];
}

export interface KlineBar {
  timestamp: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  amount: number | null;
}

export type KlineSignalKind =
  | "trend_stabilizing"
  | "bull_confirmed"
  | "pullback_warning"
  | "trend_weakening";

export interface KlineSignal {
  timestamp: string;
  kind: KlineSignalKind;
  price: number;
  position: "above" | "below";
}
export interface KlineSeries {
  meta: DataMeta;
  code: string;
  exchange: "SH" | "SZ";
  interval: "1m" | "1d";
  bars: KlineBar[];
  signals?: KlineSignal[];
}

export interface MarketOverviewRequest {
  force?: boolean;
  signal?: AbortSignal;
}

export type MarketOverviewLoader = (
  request?: MarketOverviewRequest,
) => Promise<MarketOverviewPayload>;

export type GlobalObservationLoader = (
  request?: MarketOverviewRequest,
) => Promise<GlobalObservationPayload>;

export type GlobalIndustryLoader = (
  industryId: string,
  category: string,
  request?: MarketOverviewRequest,
) => Promise<IndustryIndexDetail>;

export interface ApiRequest {
  signal?: AbortSignal;
}

export type RadarLoader = (request?: ApiRequest) => Promise<RadarReadResponse>;
export type PotentialLoader = (request?: ApiRequest) => Promise<PotentialReadResponse>;
export type AuctionLoader = (request?: ApiRequest) => Promise<AuctionRankingPayload>;
export type AuctionPerformanceLoader = (
  request?: ApiRequest,
) => Promise<AuctionPerformancePayload>;
export type AuctionDetailLoader = (
  code: string,
  request?: ApiRequest,
) => Promise<AuctionDetailPayload>;
export type AuctionObservationDetailLoader = (
  code: string,
  request?: ApiRequest,
) => Promise<AuctionObservationDetailPayload>;
export type AuctionRefreshLoader = () => Promise<AuctionRankingPayload>;
export type LiveQuoteLoader = (
  symbols: string[],
  request?: ApiRequest,
) => Promise<LiveQuoteBatch>;
export type SparklineLoader = (
  symbols: string[],
  request?: ApiRequest,
) => Promise<SparklineBatch>;
export type KlineLoader = (
  code: string,
  request?: ApiRequest,
) => Promise<KlineSeries>;
export type AnnouncementLoader = (
  announcementId: string,
  request?: ApiRequest,
) => Promise<AnnouncementContent>;
export type StockAnnouncementsLoader = (
  code: string,
  limit?: number,
  request?: ApiRequest,
) => Promise<AnnouncementListResponse>;
export type DiagnosisLoader = (
  code: string,
  options?: { forceRefresh?: boolean },
) => Promise<StockDiagnosis>;

export class ApiError extends Error {
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

async function readJson<Response>(
  url: string,
  failureLabel: string,
  request: ApiRequest = {},
): Promise<Response> {
  const response = await fetch(url, {
    headers: { Accept: "application/json" },
    cache: "no-store",
    signal: request.signal,
    credentials: "same-origin",
  });
  if (!response.ok) {
    throw new ApiError(`${failureLabel}（${response.status}）`, response.status);
  }
  return (await response.json()) as Response;
}

async function writeJson<Response>(
  url: string,
  method: "POST" | "PATCH" | "DELETE",
  failureLabel: string,
  body?: unknown,
): Promise<Response> {
  const response = await fetch(url, {
    method,
    headers: body === undefined
      ? { Accept: "application/json" }
      : { Accept: "application/json", "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
    credentials: "same-origin",
  });
  if (!response.ok) {
    throw new ApiError(`${failureLabel}（${response.status}）`, response.status);
  }
  return response.status === 204 ? (undefined as Response) : (await response.json()) as Response;
}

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

export async function getGlobalObservation(
  request: MarketOverviewRequest = {},
): Promise<GlobalObservationPayload> {
  const query = request.force ? "?refresh=true" : "";
  return readJson(
    `/api/novae/v1/global-observation${query}`,
    "全球市场数据请求失败",
    request,
  );
}

export async function getGlobalIndustry(
  industryId: string,
  category: string,
  request: MarketOverviewRequest = {},
): Promise<IndustryIndexDetail> {
  const params = new URLSearchParams({ category });
  if (request.force) params.set("refresh", "true");
  return readJson(
    `/api/novae/v1/global-observation/industries/${encodeURIComponent(industryId)}?${params.toString()}`,
    "产业成分数据请求失败",
    request,
  );
}

export function getRadarRanking(request: ApiRequest = {}): Promise<RadarReadResponse> {
  return readJson("/api/novae/v1/radar", "实时雷达请求失败", request);
}

export interface AuctionPhaseMismatchWarning {
  event: "auction_phase_mismatch";
  top_level_phase: AuctionMarketPhase;
  data_phase: AuctionMarketPhase;
}

/** Structured browser diagnostics for contract drift between runtime envelope and data. */
export const auctionApiLogger = {
  warn(event: AuctionPhaseMismatchWarning): void {
    console.warn("[novae auction api]", event);
  },
};

const auctionMarketPhases: AuctionMarketPhase[] = [
  "auction_preview",
  "auction_final",
  "open_execution",
  "intraday",
  "closed",
];

const auctionViewModes: AuctionViewMode[] = ["observation", "preview", "formal"];

function isAuctionMarketPhase(value: unknown): value is AuctionMarketPhase {
  return typeof value === "string" && auctionMarketPhases.includes(value as AuctionMarketPhase);
}

function isAuctionViewMode(value: unknown): value is AuctionViewMode {
  return typeof value === "string" && auctionViewModes.includes(value as AuctionViewMode);
}

function defaultAuctionViewMode(phase: AuctionMarketPhase): AuctionViewMode {
  if (phase === "closed") return "observation";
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
  if (
    rawTopLevelPhase !== null
    && rawDataPhase !== null
    && rawDataPhase !== rawTopLevelPhase
  ) {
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
      target_trade_date: typeof payload.data?.target_trade_date === "string"
        ? payload.data.target_trade_date
        : null,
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
): Promise<AuctionDetailPayload> {
  return readJson(
    `/api/novae/v1/radar/auction/${encodeURIComponent(code)}`,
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

export function getPotentialRanking(
  request: ApiRequest = {},
): Promise<PotentialReadResponse> {
  return readJson("/api/novae/v1/potential", "高倍潜力请求失败", request);
}

export function getLiveQuotes(
  symbols: string[],
  request: ApiRequest = {},
): Promise<LiveQuoteBatch> {
  const query = encodeURIComponent(symbols.join(","));
  return readJson(`/api/novae/v1/quotes?symbols=${query}`, "实时行情请求失败", request);
}

export function getSparklines(
  symbols: string[],
  request: ApiRequest = {},
): Promise<SparklineBatch> {
  const query = encodeURIComponent(symbols.join(","));
  return readJson(`/api/novae/v1/sparklines?symbols=${query}`, "分时走势请求失败", request);
}

export function getStockKline(
  code: string,
  request: ApiRequest = {},
): Promise<KlineSeries> {
  return readJson(
    `/api/novae/v1/stocks/${encodeURIComponent(code)}/kline?interval=1d&limit=260`,
    "K 线请求失败",
    request,
  );
}

export function getStockAnnouncements(
  code: string,
  limit = 20,
  request: ApiRequest = {},
): Promise<AnnouncementListResponse> {
  return readJson(
    `/api/novae/v1/stocks/${encodeURIComponent(code)}/announcements?limit=${limit}`,
    "公告列表请求失败",
    request,
  );
}

export function getAnnouncementContent(
  announcementId: string,
  request: ApiRequest = {},
): Promise<AnnouncementContent> {
  return readJson(
    `/api/novae/v1/announcements/${encodeURIComponent(announcementId)}`,
    "公告全文请求失败",
    request,
  );
}

export function getAuthStatus(request: ApiRequest = {}): Promise<AuthStatus> {
  return readJson("/api/novae/v1/auth/session", "授权状态请求失败", request);
}

export function createAuthSession(credential: string): Promise<AuthStatus> {
  return writeJson(
    "/api/novae/v1/auth/session",
    "POST",
    "授权失败",
    { credential },
  );
}

export function connect(request: ConnectRequest): Promise<AuthStatus> {
  return writeJson("/api/novae/v1/auth/connect", "POST", "连接失败", request);
}

export function deleteAuthSession(): Promise<void> {
  return writeJson("/api/novae/v1/auth/session", "DELETE", "退出授权失败");
}

export function getServerWatchlist(request: ApiRequest = {}): Promise<ServerWatchlist> {
  return readJson("/api/novae/v1/watchlists", "服务器自选读取失败", request);
}

export function addServerWatchlistItem(item: InstrumentId & { name: string }): Promise<ServerWatchlistItem> {
  return writeJson(
    "/api/novae/v1/watchlists/items",
    "POST",
    "自选股同步失败",
    item,
  );
}

export function removeServerWatchlistItem({ market, symbol }: InstrumentId): Promise<void> {
  return writeJson(
    `/api/novae/v1/watchlists/items/${encodeURIComponent(market)}/${encodeURIComponent(symbol)}`,
    "DELETE",
    "取消自选同步失败",
  );
}

export function getLatestDailyReport(request: ApiRequest = {}): Promise<DailyReportReadResponse> {
  return readJson("/api/novae/v1/reports/daily/latest", "每日日报读取失败", request);
}

export function getPortfolioPositions(
  request: ApiRequest = {},
): Promise<PortfolioPositionsResponse> {
  return readJson("/api/novae/v1/portfolios/positions", "持仓读取失败", request);
}

export function createPortfolioPosition(
  position: PortfolioPositionInput,
): Promise<PortfolioPosition> {
  return writeJson(
    "/api/novae/v1/portfolios/positions",
    "POST",
    "持仓添加失败",
    position,
  );
}

export function updatePortfolioPosition(
  market: MarketCode,
  symbol: string,
  update: PortfolioPositionUpdate,
): Promise<PortfolioPosition> {
  return writeJson(
    `/api/novae/v1/portfolios/positions/${encodeURIComponent(market)}/${encodeURIComponent(symbol)}`,
    "PATCH",
    "持仓更新失败",
    update,
  );
}

export function deletePortfolioPosition(
  market: MarketCode,
  symbol: string,
): Promise<void> {
  return writeJson(
    `/api/novae/v1/portfolios/positions/${encodeURIComponent(market)}/${encodeURIComponent(symbol)}`,
    "DELETE",
    "持仓删除失败",
  );
}

export function getStockDecision(code: string): Promise<DecisionSnapshot> {
  return readJson(
    "/api/novae/v1/stocks/" + encodeURIComponent(code) + "/decision",
    "股票决策快照读取失败",
  );
}

export function getStockDecisions(codes: string[]): Promise<DecisionSnapshotBatch> {
  return writeJson(
    "/api/novae/v1/stocks/decisions",
    "POST",
    "自选股决策快照读取失败",
    { codes },
  );
}

export function diagnoseStock(
  code: string,
  options: { forceRefresh?: boolean } = {},
): Promise<StockDiagnosis> {
  const query = options.forceRefresh ? "?force_refresh=true" : "";
  return writeJson(
    `/api/novae/v1/stocks/${encodeURIComponent(code)}/diagnosis${query}`,
    "POST",
    "诊股失败",
  );
}

function dailyReportRequestBody() {
  const settings = loadConnectionSettings();
  if (!settings) return undefined;
  return {
    analysis: {
      kind: "personal_api" as const,
      provider: settings.provider,
      model: settings.model,
      base_url: settings.baseUrl,
      api_key: settings.apiKey,
    },
  };
}

export function generateDailyReport(): Promise<JobState> {
  return writeJson(
    "/api/novae/v1/reports/daily/generate",
    "POST",
    "每日日报生成失败",
    dailyReportRequestBody(),
  );
}

export function ensureDailyReport(): Promise<DailyReportReadResponse> {
  return writeJson(
    "/api/novae/v1/reports/daily/ensure",
    "POST",
    "每日日报自动更新失败",
    dailyReportRequestBody(),
  );
}

export function getDailyReportStatus(request: ApiRequest = {}): Promise<JobState> {
  return readJson("/api/novae/v1/reports/daily/status", "日报状态读取失败", request);
}

export function getDailyReportHistory(query?: string): Promise<ReportHistoryResponse> {
  const params = new URLSearchParams({ limit: "100" });
  if (query?.trim()) params.set("query", query.trim());
  return readJson(`/api/novae/v1/reports/daily/history?${params.toString()}`, "报告历史读取失败");
}

export function getReportDetail(reportId: string): Promise<ReportVersion> {
  return readJson(`/api/novae/v1/reports/${encodeURIComponent(reportId)}`, "报告正文读取失败");
}
