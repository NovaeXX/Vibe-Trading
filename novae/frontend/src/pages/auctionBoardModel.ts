import type { MobileRankingLayout } from "../components/ranking/MobileRankingList";
import type {
  AuctionExecutionState,
  AuctionFormalState,
  AuctionMarketPhase,
  AuctionObservation,
  AuctionObservationRow,
  AuctionRankingPayload,
  AuctionReviewRow,
  AuctionRow,
  AuctionSimulatedTrade,
  DataMeta,
  MarketQuote,
  RiskGate,
} from "../lib/api";

export const formalStateLabels: Record<AuctionFormalState, string> = {
  triggered: "正式触发",
  confirm_open: "等待开盘确认",
  weak: "强度不足",
  blocked: "风险回避",
  untradeable: "当前不可成交",
  incomplete: "数据待完整",
};

export function auctionSignalLabel(
  state: AuctionFormalState,
): string {
  return formalStateLabels[state];
}

export const executionStateLabels: Record<AuctionExecutionState, string> = {
  pending_order: "模拟挂单",
  allow: "执行条件已确认",
  wait: "等待确认",
  cancel: "取消参与",
  untradeable: "当前不可成交",
};

export const auctionPhaseLabels: Record<AuctionMarketPhase, string> = {
  auction_preview: "竞价预览",
  auction_final: "正式信号",
  open_execution: "开盘确认",
  early_intraday: "盘中跟踪",
  intraday: "盘中跟踪",
  closed: "非执行窗口",
};

export const auctionRiskLabels: Record<RiskGate, string> = {
  passed: "已通过",
  caution: "需谨慎",
  blocked: "已阻断",
};

interface AuctionCandidateInput {
  industry?: string | null;
  previous_limit_days?: number | null;
  board_stat?: string | null;
  popularity_tag?: string | null;
  reason?: string | null;
}

const boardPattern = /^(\d+)天(\d+)板$/;

function validBoardPattern(value: string | null | undefined): string | null {
  const normalized = value?.trim();
  if (!normalized) return null;
  const match = boardPattern.exec(normalized);
  if (!match) return null;
  const days = Number(match[1]);
  const boards = Number(match[2]);
  return days >= 1 && boards >= 1 && boards <= days ? normalized : null;
}

export function candidatePreviousPattern(candidate: AuctionCandidateInput): string {
  return validBoardPattern(candidate.board_stat)
    ?? validBoardPattern(candidate.popularity_tag)
    ?? "待核验";
}

export interface AuctionTableRow extends AuctionRow {
  kind: "formal";
  rank: number;
  code: string;
  exchange: "SH" | "SZ";
  name: string;
  score: number;
  quoteForDisplay: MarketQuote;
  auctionChangePct: number | null;
  auctionAmount: number | null;
  sector: string | null;
  streak: number | null;
  previousPattern: string;
  trade?: AuctionSimulatedTrade | null;
}

export interface AuctionObservationTableRow {
  kind: "observation" | "preview";
  rank: number;
  code: string;
  exchange: "SH" | "SZ";
  name: string;
  score: number;
  quoteForDisplay: MarketQuote;
  sector: string | null;
  streak: number | null;
  previousPattern: string;
  dragonTigerConclusion: string;
  observation: AuctionObservation;
}

export type AuctionDisplayRow = AuctionTableRow | AuctionObservationTableRow;

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function candidateFor(row: AuctionRow): AuctionCandidateInput {
  const candidate = row.signal.breakdown.inputs.candidate;
  return isRecord(candidate) ? candidate as AuctionCandidateInput : {};
}

function fallbackQuote(row: AuctionRow): MarketQuote {
  const auction = row.signal.final_auction;
  return {
    code: row.signal.code,
    exchange: row.signal.exchange,
    name: row.signal.name,
    price: auction?.price ?? null,
    pct: auction ? ((auction.price / auction.previous_close) - 1) * 100 : null,
    volume: auction?.volume ?? null,
    amount: auction?.amount ?? null,
    turnover: null,
    timestamp: auction?.source_timestamp ?? row.signal.created_at,
  };
}

export function toTableRows(rows: AuctionRow[]): AuctionTableRow[] {
  return rows.map((row, index) => {
    const candidate = candidateFor(row);
    const auction = row.signal.final_auction;
    return {
      ...row,
      kind: "formal",
      rank: index + 1,
      code: row.signal.code,
      exchange: row.signal.exchange,
      name: row.signal.name,
      score: row.signal.score,
      quoteForDisplay: row.quote ?? fallbackQuote(row),
      auctionChangePct: auction
        ? ((auction.price / auction.previous_close) - 1) * 100
        : null,
      auctionAmount: auction?.amount ?? null,
      sector: candidate.industry ?? null,
      streak: candidate.previous_limit_days ?? null,
      previousPattern: candidatePreviousPattern(candidate),
    };
  });
}

export function toReviewRows(rows: AuctionReviewRow[]): AuctionTableRow[] {
  return toTableRows(rows).map((row, index) => ({
    ...row,
    trade: rows[index]?.trade ?? null,
  }));
}

function observationFallbackQuote(row: AuctionObservationRow): MarketQuote {
  const candidate = row.observation.candidate;
  return {
    code: candidate.code,
    exchange: candidate.exchange,
    name: candidate.name,
    price: null,
    pct: null,
    volume: null,
    amount: null,
    turnover: null,
    timestamp: row.observation.updated_at,
  };
}

function dragonTigerConclusion(observation: AuctionObservation): string {
  const evidence = observation.evidence.dragon_tiger;
  if (isRecord(evidence) && typeof evidence.conclusion === "string" && evidence.conclusion.trim()) {
    return evidence.conclusion.trim();
  }
  if (observation.dragon_tiger_state === "verified_listed") return "已上榜";
  if (observation.dragon_tiger_state === "verified_not_listed") return "未上榜";
  return "待核验";
}

export function toObservationRows(
  rows: AuctionObservationRow[],
  kind: "observation" | "preview",
): AuctionObservationTableRow[] {
  return rows.map((row, index) => {
    const candidate = row.observation.candidate;
    return {
      kind,
      rank: index + 1,
      code: candidate.code,
      exchange: candidate.exchange,
      name: candidate.name,
      score: row.observation.score,
      quoteForDisplay: row.quote ?? observationFallbackQuote(row),
      sector: candidate.industry ?? null,
      streak: candidate.previous_limit_days ?? null,
      previousPattern: candidatePreviousPattern(candidate),
      dragonTigerConclusion: dragonTigerConclusion(row.observation),
      observation: row.observation,
    };
  });
}

export function toAuctionMarketMeta(snapshot: AuctionRankingPayload | null): DataMeta | null {
  if (!snapshot) return null;
  const data = snapshot.data as Partial<AuctionRankingPayload["data"]>;
  const rows = Array.isArray(data.rows) ? data.rows : [];
  const observations = Array.isArray(data.observation_rows) ? data.observation_rows : [];
  const warnings = Array.isArray(data.warnings) ? data.warnings : [];
  const firstSignal = rows[0]?.signal;
  const firstObservation = observations[0]?.observation;
  const asOf = snapshot.updated_at ?? firstSignal?.created_at ?? firstObservation?.updated_at;
  if (!asOf) return null;
  const phase = snapshot.phase;
  return {
    source: "NOVAE竞价策略",
    as_of: asOf,
    trade_date: firstSignal?.trade_date ?? firstObservation?.target_trade_date ?? "--",
    market_phase: phase === "auction_preview" || phase === "auction_final"
      ? "pre_market"
      : phase === "open_execution" || phase === "early_intraday" || phase === "intraday"
        ? "intraday"
        : "after_close",
    cache_state: snapshot.degraded ? "stale" : "fresh",
    warnings,
  };
}

export function isLiveAuctionPhase(phase: AuctionMarketPhase): boolean {
  return [
    "auction_preview",
    "auction_final",
    "open_execution",
    "early_intraday",
    "intraday",
  ].includes(phase);
}

export function pollingDelay(snapshot: AuctionRankingPayload | null): number {
  const recommendation = snapshot?.recommended_poll_ms;
  return typeof recommendation === "number" && Number.isFinite(recommendation) && recommendation > 0
    ? recommendation
    : 1_000;
}

export function pollingTierLabel(snapshot: AuctionRankingPayload | null): string {
  if (!snapshot) return "--";
  const milliseconds = pollingDelay(snapshot);
  return milliseconds < 60_000
    ? `${Math.round(milliseconds / 1_000)} 秒`
    : `${Math.round(milliseconds / 60_000)} 分钟`;
}

export const formalAuctionMobileLayout: MobileRankingLayout<AuctionDisplayRow> = {
  primaryColumnIds: ["score", "current_change", "action"],
  secondaryColumnIds: ["risk", "pattern", "sector_strength"],
  variant: "auction",
  mobileLabels: { score: "打板分", current_change: "当前涨跌", action: "操作信号", pattern: "昨日形态", risk: "风险提示" },
};

export const reviewAuctionMobileLayout: MobileRankingLayout<AuctionDisplayRow> = {
  primaryColumnIds: ["score", "current_change", "trade_state"],
  secondaryColumnIds: ["risk", "trade_result"],
  variant: "auction",
  mobileLabels: { score: "打板分", current_change: "收盘涨跌", trade_state: "模拟状态", risk: "风险提示" },
};

export const closedObservationMobileLayout: MobileRankingLayout<AuctionDisplayRow> = {
  primaryColumnIds: ["score", "current_change", "pattern"],
  secondaryColumnIds: ["risk"],
  variant: "auction",
  mobileLabels: {
    score: "观察分",
    current_change: "当前涨跌",
    pattern: "昨日板型",
    risk: "风险提示",
  },
};

export const reviewObservationMobileLayout: MobileRankingLayout<AuctionDisplayRow> = {
  primaryColumnIds: ["score", "current_change", "pattern"],
  secondaryColumnIds: ["risk"],
  variant: "auction",
  mobileLabels: { score: "观察分", current_change: "当前涨跌", pattern: "昨日板型", risk: "风险提示" },
};

export const previewObservationMobileLayout: MobileRankingLayout<AuctionDisplayRow> = {
  primaryColumnIds: ["score", "quote", "quote_change"],
  secondaryColumnIds: ["risk", "pattern"],
  variant: "auction",
  mobileLabels: { score: "观察分", pattern: "昨日板型", risk: "风险提示" },
};
