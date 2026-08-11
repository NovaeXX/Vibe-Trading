import { Cat, TriangleAlert } from "lucide-react";
import { useMemo, useState } from "react";

import { MarketStatusBar } from "../components/market/MarketStatusBar";
import { DataQualityBar } from "../components/ranking/DataQualityBar";
import { FilterBar } from "../components/ranking/FilterBar";
import type { MobileRankingLayout } from "../components/ranking/MobileRankingList";
import { RankingTable, type RankingColumn } from "../components/ranking/RankingTable";
import { Sparkline } from "../components/ranking/Sparkline";
import { StockDrawer } from "../components/stock/StockDrawer";
import { WatchButton } from "../components/watchlist/WatchButton";
import { useRankingFeed } from "../hooks/useRankingFeed";
import { useRankingPreferences } from "../hooks/useRankingPreferences";
import { useVisibleQuotes } from "../hooks/useVisibleQuotes";
import {
  getLiveQuotes,
  getPotentialRanking,
  getSparklines,
  type KlineLoader,
  type LiveQuoteLoader,
  type PotentialLoader,
  type PotentialRankingPayload,
  type PotentialRow,
  type SparklineLoader,
} from "../lib/api";
import { formatMarketCap, formatNumber, formatPct, movementClass } from "../lib/format";
import { bullConfirmationLabel, bullConfirmationSortValue, growthStageLabels, matchesRankingFilters, modeForPhase, riskLabels, rsiStateLabel } from "../lib/ranking";

const multibaggerMobileLayout: MobileRankingLayout<PotentialRow> = {
  primaryColumnIds: ["score", "price", "action"],
  secondaryColumnId: "growth",
  mobileLabels: { score: "长线分" },
};

function potentialAction(row: PotentialRow) {
  if (row.risk_gate === "blocked") return "风险回避";
  if (row.growth_stage === "insufficient_data") return "行情待更新";
  if (row.score >= 60 && ["accelerating", "expanding"].includes(row.growth_stage)) return "重点研究";
  if (row.score >= 50) return "等待验证";
  return "暂不参与";
}

interface MultibaggerPageProps {
  loadRanking?: PotentialLoader;
  loadQuotes?: LiveQuoteLoader;
  loadSparklines?: SparklineLoader;
  loadKline?: KlineLoader;
  onOpenSettings?: () => void;
  pollIntervalMs?: number;
}

export function MultibaggerPage({
  loadRanking = getPotentialRanking,
  loadQuotes = getLiveQuotes,
  loadSparklines = getSparklines,
  loadKline,
  onOpenSettings,
  pollIntervalMs = 600_000,
}: MultibaggerPageProps) {
  const feed = useRankingFeed<PotentialRow, PotentialRankingPayload>(loadRanking, pollIntervalMs);
  const preferences = useRankingPreferences("potential");
  const [visibleCodes, setVisibleCodes] = useState<string[]>([]);
  const [selected, setSelected] = useState<PotentialRow | null>(null);
  const rankingCodes = useMemo(
    () => feed.data?.rows.map((row) => row.code) ?? [],
    [feed.data?.rows],
  );
  const live = useVisibleQuotes(rankingCodes, {
    sparklineCodes: visibleCodes,
    loadQuotes,
    loadSparklines,
  });
  const sectors = useMemo(
    () => [...new Set((feed.data?.rows.map((row) => row.sector).filter(Boolean) as string[] | undefined) ?? [])].sort(),
    [feed.data?.rows],
  );
  const rows = useMemo(
    () => (feed.data?.rows ?? []).filter((row) => matchesRankingFilters(row, preferences.filters)),
    [feed.data?.rows, preferences.filters],
  );
  const columns = useMemo<RankingColumn<PotentialRow>[]>(
    () => [
      { id: "rank", label: "排名", width: 64, stickyLeft: 0, sortValue: (row) => row.rank, render: (row) => <div className="rank-cell"><strong>{row.rank}</strong><span className="rank-change is-flat">{row.rank_change ? `${row.rank_change > 0 ? "+" : ""}${row.rank_change}` : "--"}</span></div> },
      {
        id: "stock",
        label: "股票",
        width: 176,
        stickyLeft: 64,
        render: (row) => (
          <div className="stock-cell">
            <div className="stock-name-line has-inline-code">
              <strong>{row.name}</strong>
              <span className="stock-code-inline">{row.exchange} · {row.code}</span>
              <WatchButton stock={row} source="potential" />
            </div>
          </div>
        ),
      },
      { id: "price", label: "价格 / 涨跌", width: 116, stickyLeft: 240, sortValue: (row) => row.quote.pct, render: (row) => { const quote = live.quotes[row.code] ?? row.quote; return <div className="price-cell"><strong>{formatNumber(quote.price)}</strong><span className={movementClass(quote.pct)}>{formatPct(quote.pct)}</span></div>; } },
      { id: "score", label: "长线潜力分", width: 112, align: "right", sortValue: (row) => row.score, render: (row) => <strong className="score-value">{row.score.toFixed(2)}</strong> },
      { id: "rsi_state", label: "RSI指标状态", width: 118, sortValue: (row) => row.technical?.rsi14 ?? null, render: (row) => rsiStateLabel(row.technical) },
      { id: "bull_confirmation", label: "多头确认", width: 110, sortValue: (row) => bullConfirmationSortValue(row.technical), render: (row) => bullConfirmationLabel(row.technical) },      { id: "confidence", label: "确信度", width: 92, align: "right", sortValue: (row) => row.confidence, render: (row) => row.confidence.toFixed(1) },
      { id: "stage", label: "成长阶段", width: 112, sortValue: (row) => row.growth_stage, render: (row) => <span className="growth-stage" data-stage={row.growth_stage}>{growthStageLabels[row.growth_stage]}</span> },
      { id: "action", label: "操作建议", width: 106, sortValue: (row) => potentialAction(row), render: (row) => <span className="status-label" data-research-action={potentialAction(row)}>{potentialAction(row)}</span> },
      { id: "growth", label: "成长质量", width: 100, align: "right", sortValue: (row) => row.dimension_scores.growth_quality, render: (row) => row.dimension_scores.growth_quality?.toFixed(1) ?? "缺失" },
      { id: "industry", label: "行业空间", width: 100, align: "right", sortValue: (row) => row.dimension_scores.industry_space, className: "column-secondary", render: (row) => row.dimension_scores.industry_space?.toFixed(1) ?? "缺失" },
      { id: "trend", label: "趋势确认", width: 100, align: "right", sortValue: (row) => row.dimension_scores.trend_confirmation, className: "column-secondary", render: (row) => row.dimension_scores.trend_confirmation?.toFixed(1) ?? "缺失" },
      { id: "market_cap", label: "总市值", width: 106, align: "right", sortValue: (row) => row.quote.market_cap, render: (row) => formatMarketCap(row.quote.market_cap) },
      { id: "risk", label: "风险闸门", width: 100, sortValue: (row) => row.risk_gate, render: (row) => <span className="status-label" data-risk={row.risk_gate}>{riskLabels[row.risk_gate]}</span> },
      { id: "sparkline", label: "当日分时", width: 126, render: (row) => <Sparkline points={live.sparklines[row.code]} label={row.name} /> },
    ],
    [live.quotes, live.sparklines],
  );

  return (
    <>
      <MarketStatusBar meta={feed.data?.meta ?? null} dataMode={modeForPhase(feed.data?.meta.market_phase)} refreshing={feed.refreshing || live.refreshing} onRefresh={() => void feed.refresh()} onOpenSettings={onOpenSettings} />
      <main className="workspace-content ranking-page potential-ranking-page" data-list-scrolled={preferences.scrollOffset > 8}>
        <header className="ranking-heading">
          <div><p>中长期 · 未来 6-24 个月</p><h1>高倍潜力</h1></div>
          <dl className="ranking-stats"><div><dt>可选股票</dt><dd>{feed.data?.eligible_count ?? "--"}</dd></div><div><dt>深度财务</dt><dd>{feed.data?.deep_candidate_count ?? "--"}</dd></div><div><dt>当前展示</dt><dd>{rows.length}</dd></div></dl>
        </header>
        {feed.data ? <p className="method-note">{feed.data.method_note}</p> : null}
        {feed.pending ? <div className="ranking-update-banner"><span>后台榜单有 {feed.changeCount} 项排名变化，当前阅读位置已保留。</span><button type="button" onClick={feed.applyPending}>应用新排名</button></div> : null}
        <DataQualityBar warnings={feed.data?.meta.warnings} />
        {feed.loading && !feed.data ? <div className="ranking-loading" role="status"><Cat aria-hidden="true" size={28} /><span>正在读取最近一次真实榜单...</span></div> : feed.error && !feed.data ? <div className="ranking-error" role="alert"><TriangleAlert aria-hidden="true" size={20} /><div><h2>高倍潜力暂不可用</h2><p>{feed.error}</p></div><button type="button" onClick={() => void feed.refresh()}>重新读取</button></div> : feed.data ? (
          <>
            <FilterBar
              filters={preferences.filters}
              sectors={sectors}
              showGrowthStage
              mobileSort={{
                options: columns.filter((column) => column.sortValue).map((column) => ({ id: column.id, label: column.label })),
                value: preferences.sort,
                onChange: preferences.setSort,
              }}
              onChange={preferences.setFilters}
            />
            <RankingTable
              rows={rows}
              columns={columns}
              sort={preferences.sort}
              onSortChange={preferences.setSort}
              onSelect={setSelected}
              selectedCode={selected?.code}
              onVisibleCodes={setVisibleCodes}
              initialScrollOffset={preferences.scrollOffset}
              onScrollOffsetChange={preferences.setScrollOffset}
              hideMobileSortControls
              mobileLayout={multibaggerMobileLayout}
            />
          </>
        ) : null}
      </main>
      <StockDrawer row={selected} liveQuote={selected ? live.quotes[selected.code] : undefined} onClose={() => setSelected(null)} loadKline={loadKline} />
    </>
  );
}
