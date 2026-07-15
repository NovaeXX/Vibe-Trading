import { RotateCcw, Search } from "lucide-react";

import type { EntryState, GrowthStage, RiskGate } from "../../lib/api";

export type RatingFilter = "all" | "focus" | "track" | "observe";
export type MarketCapFilter = "all" | "small" | "mid" | "large";
export type GrowthStageFilter = GrowthStage | "all";
export type RiskFilter = RiskGate | "all";
export type EntryStateFilter = EntryState | "all";

export interface RankingFilters {
  query: string;
  sector: string;
  rating: RatingFilter;
  risk: RiskFilter;
  marketCap: MarketCapFilter;
  stage: GrowthStageFilter;
  entryState: EntryStateFilter;
}

export const DEFAULT_RANKING_FILTERS: RankingFilters = {
  query: "",
  sector: "all",
  rating: "all",
  risk: "all",
  marketCap: "all",
  stage: "all",
  entryState: "all",
};

interface FilterBarProps {
  filters: RankingFilters;
  sectors: string[];
  showGrowthStage?: boolean;
  showEntryState?: boolean;
  onChange: (filters: RankingFilters) => void;
}

export function FilterBar({
  filters,
  sectors,
  showGrowthStage = false,
  showEntryState = false,
  onChange,
}: FilterBarProps) {
  const update = <Key extends keyof RankingFilters>(
    key: Key,
    value: RankingFilters[Key],
  ) => onChange({ ...filters, [key]: value });

  return (
    <div className="ranking-filter-bar" aria-label="榜单筛选">
      <label className="ranking-search">
        <Search aria-hidden="true" size={15} />
        <span className="sr-only">搜索股票</span>
        <input
          aria-label="搜索股票"
          type="search"
          value={filters.query}
          placeholder="代码或名称"
          onChange={(event) => update("query", event.target.value)}
        />
      </label>

      <label>
        <span>板块</span>
        <select
          aria-label="板块"
          value={filters.sector}
          onChange={(event) => update("sector", event.target.value)}
        >
          <option value="all">全部板块</option>
          {sectors.map((sector) => (
            <option key={sector} value={sector}>
              {sector}
            </option>
          ))}
        </select>
      </label>

      <label>
        <span>评分层级</span>
        <select
          aria-label="评分层级"
          value={filters.rating}
          onChange={(event) => update("rating", event.target.value as RatingFilter)}
        >
          <option value="all">全部评分</option>
          <option value="focus">重点研究（≥55）</option>
          <option value="track">持续跟踪（45-54.99）</option>
          <option value="observe">基础观察（＜45）</option>
        </select>
      </label>

      <label>
        <span>风险状态</span>
        <select
          aria-label="风险状态"
          value={filters.risk}
          onChange={(event) => update("risk", event.target.value as RiskFilter)}
        >
          <option value="all">全部风险</option>
          <option value="passed">已通过</option>
          <option value="caution">需谨慎</option>
          <option value="blocked">已阻断</option>
        </select>
      </label>

      <label>
        <span>总市值</span>
        <select
          aria-label="总市值"
          value={filters.marketCap}
          onChange={(event) =>
            update("marketCap", event.target.value as MarketCapFilter)
          }
        >
          <option value="all">全部市值</option>
          <option value="small">80 亿以下</option>
          <option value="mid">80-300 亿</option>
          <option value="large">300 亿以上</option>
        </select>
      </label>

      {showEntryState ? (
        <label>
          <span>入场状态</span>
          <select
            aria-label="入场状态"
            value={filters.entryState}
            onChange={(event) =>
              update("entryState", event.target.value as EntryStateFilter)
            }
          >
            <option value="all">全部状态</option>
            <option value="ready">条件就绪</option>
            <option value="wait_pullback">等待回踩</option>
            <option value="wait_confirmation">等待确认</option>
            <option value="do_not_chase">不可追价</option>
            <option value="blocked">风险阻断</option>
            <option value="insufficient_data">数据不足</option>
          </select>
        </label>
      ) : null}

      {showGrowthStage ? (
        <label>
          <span>成长阶段</span>
          <select
            aria-label="成长阶段"
            value={filters.stage}
            onChange={(event) =>
              update("stage", event.target.value as GrowthStageFilter)
            }
          >
            <option value="all">全部阶段</option>
            <option value="accelerating">成长加速</option>
            <option value="expanding">稳步扩张</option>
            <option value="mature">成熟经营</option>
            <option value="repair">经营修复</option>
            <option value="insufficient_data">数据待验证</option>
          </select>
        </label>
      ) : null}

      <button
        className="filter-reset-button"
        type="button"
        aria-label="重置筛选"
        title="重置筛选"
        onClick={() => onChange(DEFAULT_RANKING_FILTERS)}
      >
        <RotateCcw aria-hidden="true" size={15} />
      </button>
    </div>
  );
}
