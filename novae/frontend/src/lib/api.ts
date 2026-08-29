import { readJson, type ApiRequest } from "./apiClient";

export { ApiError, type ApiRequest } from "./apiClient";
export * from "./auctionApi";
export * from "./apiRequests";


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
  dimension_statuses?: Record<string, string>;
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
  important_event_summaries: string[];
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
export type KlineInterval = "1m" | "5m" | "15m" | "30m" | "60m" | "1d" | "1w" | "1M";
export interface KlineSeries {
  meta: DataMeta;
  code: string;
  exchange: "SH" | "SZ";
  interval: KlineInterval;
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

export type QuantAccountKind = "rsi" | "market_stabilization" | "composite_69";
export type QuantIntentState = "pending" | "filled" | "blocked" | "expired" | "deferred_exit";
export type QuantSourceState = "healthy" | "degraded" | "unavailable";
export type QuantMoney = string | number;

export interface QuantAccountSummary {
  account: QuantAccountKind;
  cash: QuantMoney;
  initialCash: QuantMoney;
  equity: QuantMoney | null;
  positionCount: number;
  maxPositions: number;
  dailyEntryCount: number;
  maxDailyEntries: number;
  industryPositionCounts: Record<string, number>;
}

export interface QuantCandidate {
  id: string;
  account: QuantAccountKind;
  signalDate: string;
  fullCode: string;
  name: string;
  industry: string | null;
  score: number;
  amount: number;
  signalAtr: number;
  reasons: string[];
  wencaiEnhanced: boolean;
  createdAt: string;
}

export interface QuantIntent {
  id: string;
  candidateId: string;
  lotId: string | null;
  account: QuantAccountKind;
  fullCode: string;
  side: "buy" | "sell";
  state: QuantIntentState;
  requestedQuantity: number;
  triggerAt: string;
  reason: string;
  updatedAt: string;
}

export interface QuantPosition {
  id: string;
  candidateId: string;
  account: QuantAccountKind;
  fullCode: string;
  quantity: number;
  sellableQuantity: number;
  entryTradeDate: string;
  entryPrice: QuantMoney;
  stopPrice: QuantMoney;
  targetPrice: QuantMoney;
  holdingSessions: number;
}

export interface QuantFill {
  id: string;
  intentId: string;
  lotId: string;
  account: QuantAccountKind;
  fullCode: string;
  side: "buy" | "sell";
  quantity: number;
  price: QuantMoney;
  fee: QuantMoney;
  tradeDate: string;
  sourceTimestamp: string;
  provenance: Record<string, unknown>;
}

export interface QuantPerformance {
  netValue: QuantMoney;
  maxDrawdown: QuantMoney;
  realizedWinRate: QuantMoney;
  realizedTrades: number;
  pendingExitCount: number;
  pluginCoverage: QuantMoney;
  fallbackCoverage: QuantMoney;
  asOf: string | null;
}

export interface QuantSourceHealth {
  state: QuantSourceState;
  pluginLastBatchAt: string | null;
  wsLastEventAt: string | null;
  droppedCount: number;
  timestampRegressions: number;
  restBackfillRequired: boolean;
  fallbackActive: boolean;
  securityMasterSnapshotId: string | null;
  level2State: "available" | "stale" | "unavailable";
  level2LastBatchAt: string | null;
}

export interface QuantDashboard {
  simulation: true;
  strategyVersion: string;
  accounts: QuantAccountSummary[];
  candidates: QuantCandidate[];
  buyIntents: QuantIntent[];
  positions: QuantPosition[];
  pendingExits: QuantIntent[];
  trades: QuantFill[];
  performance: QuantPerformance;
  sourceHealth: QuantSourceHealth;
  updatedAt: string;
}

export type QuantDashboardLoader = (request?: ApiRequest) => Promise<QuantDashboard>;

export type RadarLoader = (request?: ApiRequest) => Promise<RadarReadResponse>;
export type PotentialLoader = (request?: ApiRequest) => Promise<PotentialReadResponse>;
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
  request?: ApiRequest & { interval?: KlineInterval; limit?: number },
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

export function getQuantDashboard(
  request: ApiRequest = {},
): Promise<QuantDashboard> {
  return readJson("/api/novae/v1/quant", "量化模拟数据读取失败", request);
}
