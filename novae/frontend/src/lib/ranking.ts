import type { RankingFilters } from "../components/ranking/FilterBar";
import type { DataMode, GrowthStage, MarketPhase, PotentialRow, RadarRow } from "./api";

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

export const entryStateLabels = {
  ready: "入场信号已确认",
  near_entry: "接近买入区",
  wait_pullback: "等待回踩",
  not_participating: "暂不参与",
  wait_confirmation: "等待确认",
  do_not_chase: "不可追价",
  blocked: "风险阻断",
  insufficient_data: "数据不足",
} as const;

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
    (!("entry_plan" in row) || row.entry_plan.state !== filters.entryState)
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
