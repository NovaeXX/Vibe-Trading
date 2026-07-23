import type { RankingFilters } from "../components/ranking/FilterBar";
import type { DataMode, EntryState, GrowthStage, MarketPhase, PotentialRow, RadarRow, TechnicalSnapshot } from "./api";

export const riskLabels = {
  passed: "已通过",
  caution: "需谨慎",
  blocked: "已阻断",
} as const;

export const growthStageLabels: Record<GrowthStage, string> = {
  accelerating: "成长加速",
  expanding: "稳步扩张",
  mature: "成熟经营",
  repair: "经营修复",
  insufficient_data: "数据待验证",
};

export const rsiStateLabels: Record<NonNullable<TechnicalSnapshot["rsi_state"]>, string> = {
  extreme_oversold: "极度超卖",
  recovering: "超卖修复",
  pullback: "健康回踩",
  strong: "强势区",
  overheated: "过热",
};

export function rsiStateLabel(technical: TechnicalSnapshot | null | undefined): string {
  return technical?.rsi_state ? rsiStateLabels[technical.rsi_state] : "--";
}

export function bullConfirmationLabel(technical: TechnicalSnapshot | null | undefined): string {
  const sessions = technical?.bull_confirmation_sessions_ago;
  if (sessions === 0) return "今日确认";
  if (sessions !== null && sessions !== undefined && sessions <= 3) return "近3日确认";
  return "--";
}

export function bullConfirmationSortValue(technical: Pick<TechnicalSnapshot, "bull_confirmation_sessions_ago"> | null | undefined): number | null {
  const sessions = technical?.bull_confirmation_sessions_ago;
  return sessions === null || sessions === undefined ? null : 3 - sessions;
}
export type EntryAction = "ready" | "waiting" | "avoid" | "blocked";

export const entryStateLabels = {
  ready: "进场条件已确认",
  near_entry: "接近买点",
  wait_pullback: "等待回踩",
  not_participating: "暂不参与",
  wait_confirmation: "等待确认",
  do_not_chase: "暂不参与",
  blocked: "风险回避",
  insufficient_data: "行情待更新",
} as const;

export const entryDetailStateLabels: Record<EntryState, string> = {
  ready: "入场信号已确认",
  near_entry: "接近参考买入区",
  wait_pullback: "等待回踩",
  not_participating: "暂不参与",
  wait_confirmation: "等待条件确认",
  do_not_chase: "不可追价",
  blocked: "风险阻断",
  insufficient_data: "行情待更新",
};

export function entryActionForState(state: EntryState): EntryAction | null {
  if (state === "ready") return "ready";
  if (state === "near_entry" || state === "wait_pullback" || state === "wait_confirmation") {
    return "waiting";
  }
  if (state === "not_participating" || state === "do_not_chase") return "avoid";
  if (state === "blocked") return "blocked";
  return null;
}

export function modeForPhase(phase: MarketPhase | undefined): DataMode {
  if (phase === "intraday" || phase === "lunch_break") return "live";
  if (phase === "pre_market" || phase === "holiday") return "previous_close";
  return "official_close";
}

export function scoreBand(score: number): "focus" | "track" | "observe" {
  if (score >= 55) return "focus";
  if (score >= 45) return "track";
  return "observe";
}

export function currentRankingScore(row: RadarRow | PotentialRow): number {
  return "opportunity" in row && row.opportunity
    ? row.opportunity.current_opportunity_score
    : row.score;
}

function marketCapBand(
  marketCap: number | null | undefined,
): "small" | "mid" | "large" | null {
  if (marketCap === null || marketCap === undefined) return null;
  if (marketCap < 8_000_000_000) return "small";
  if (marketCap < 30_000_000_000) return "mid";
  return "large";
}

export function matchesRankingFilters(
  row: RadarRow | PotentialRow,
  filters: RankingFilters,
): boolean {
  const query = filters.query.trim().toLowerCase();
  if (query && !`${row.code}${row.name}`.toLowerCase().includes(query)) return false;
  if (filters.sector !== "all" && row.sector !== filters.sector) return false;
  if (filters.rating !== "all" && scoreBand(currentRankingScore(row)) !== filters.rating) return false;
  if (filters.risk !== "all" && row.risk_gate !== filters.risk) return false;
  if (
    filters.entryState !== "all" &&
    (
      !("entry_plan" in row) ||
      entryActionForState(row.entry_plan.state) !== filters.entryState
    )
  ) {
    return false;
  }
  if (
    filters.marketCap !== "all" &&
    marketCapBand(row.quote.market_cap) !== filters.marketCap
  ) {
    return false;
  }
  if (
    filters.stage !== "all" &&
    (!("growth_stage" in row) || row.growth_stage !== filters.stage)
  ) {
    return false;
  }
  return true;
}
