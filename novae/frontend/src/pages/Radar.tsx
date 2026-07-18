import { ArrowDown, ArrowUp, Cat, TriangleAlert } from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import { FilterBar } from "../components/ranking/FilterBar";
import type { MobileRankingLayout } from "../components/ranking/MobileRankingList";
import { RankingTable, type RankingColumn } from "../components/ranking/RankingTable";
import { Sparkline } from "../components/ranking/Sparkline";
import { MarketStatusBar } from "../components/market/MarketStatusBar";
import { StockDrawer } from "../components/stock/StockDrawer";
import { WatchButton } from "../components/watchlist/WatchButton";
import { useRankingFeed } from "../hooks/useRankingFeed";
import { useRankingPreferences } from "../hooks/useRankingPreferences";
import { useVisibleQuotes } from "../hooks/useVisibleQuotes";
import {
  getLiveQuotes,
  getRadarRanking,
  getSparklines,
  type KlineLoader,
  type LiveQuoteLoader,
  type RadarLoader,
  type RadarRankingPayload,
  type RadarRow,
  type SparklineLoader,
} from "../lib/api";
import { formatMarketCap, formatNumber, formatPct, movementClass } from "../lib/format";
import {
  entryStateLabels,
  matchesRankingFilters,
  modeForPhase,
  riskLabels,
} from "../lib/ranking";
import type { RadarBoardFilter } from "./MarketOverview";

const radarMobileLayout: MobileRankingLayout<RadarRow> = {
  primaryColumnIds: ["price", "score", "entry"],
  secondaryColumnId: "sector",
};

interface RadarPageProps {
  boardFilter?: RadarBoardFilter | null;
  onClearBoardFilter?: () => void;
  loadRanking?: RadarLoader;
  loadQuotes?: LiveQuoteLoader;
  loadSparklines?: SparklineLoader;
  loadKline?: KlineLoader;
  onOpenSettings?: () => void;
  pollIntervalMs?: number;
}

const NO_QUOTE_CODES: string[] = [];

function rankChange(row: RadarRow) {
  if (!row.rank_change) return <span className="rank-change is-flat">--</span>;
  return row.rank_change > 0 ? (
    <span className="rank-change is-up"><ArrowUp aria-hidden="true" size={12} />{row.rank_change}</span>
  ) : (
    <span className="rank-change is-down"><ArrowDown aria-hidden="true" size={12} />{Math.abs(row.rank_change)}</span>
  );
}

export function RadarPage({
  boardFilter = null,
  onClearBoardFilter,
  loadRanking = getRadarRanking,
  loadQuotes = getLiveQuotes,
  loadSparklines = getSparklines,
  loadKline,
  onOpenSettings,
  pollIntervalMs = 30_000,
}: RadarPageProps) {
  const feed = useRankingFeed<RadarRow, RadarRankingPayload>(
    loadRanking,
    pollIntervalMs,
    { applyPollImmediately: true },
  );
  const preferences = useRankingPreferences("radar");
  const [visibleCodes, setVisibleCodes] = useState<string[]>([]);
  const [selected, setSelected] = useState<RadarRow | null>(null);
  const live = useVisibleQuotes(NO_QUOTE_CODES, {
    sparklineCodes: visibleCodes,
    loadQuotes,
    loadSparklines,
  });
  const selectedRow = useMemo(
    () => selected
      ? feed.data?.rows.find((row) => row.code === selected.code) ?? selected
      : null,
    [feed.data?.rows, selected],
  );

  useEffect(() => {
    if (!boardFilter?.name) return;
    preferences.setFilters({ ...preferences.filters, sector: boardFilter.name });
    // The board jump should only apply when a new board is selected.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [boardFilter?.name]);

  const sectors = useMemo(() => {
    const values = feed.data?.rows.map((row) => row.sector).filter(Boolean) as string[] | undefined;
    return [...new Set([...(boardFilter?.name ? [boardFilter.name] : []), ...(values ?? [])])].sort();
  }, [boardFilter?.name, feed.data?.rows]);
  const rows = useMemo(
    () => (feed.data?.rows ?? []).filter((row) => matchesRankingFilters(row, preferences.filters)),
    [feed.data?.rows, preferences.filters],
  );
  const columns = useMemo<RankingColumn<RadarRow>[]>(
    () => [
      {
        id: "rank",
        label: "排名",
        width: 64,
        stickyLeft: 0,
        sortValue: (row) => row.rank,
        render: (row) => <div className="rank-cell"><strong>{row.rank}</strong>{rankChange(row)}</div>,
      },
      {
        id: "stock",
        label: "股票",
        width: 176,
        stickyLeft: 64,
        render: (row) => <div className="stock-cell"><div className="stock-name-line has-inline-code"><strong>{row.name}</strong><span className="stock-code-inline">{row.exchange} · {row.code}</span><WatchButton stock={row} source="radar" /></div></div>,
      },
      {
        id: "price",
        label: "价格 / 涨跌",
        width: 116,
        stickyLeft: 240,
        sortValue: (row) => row.quote.pct,
        render: (row) => {
          const quote = live.quotes[row.code] ?? row.quote;
          return <div className="price-cell"><strong>{formatNumber(quote.price)}</strong><span className={movementClass(quote.pct)}>{formatPct(quote.pct)}</span></div>;
        },
      },
      {
        id: "score",
        label: "综合评分",
        width: 102,
        align: "right",
        sortValue: (row) => row.score,
        render: (row) => <strong className="score-value">{row.score.toFixed(2)}</strong>,
      },
      {
        id: "timing",
        label: "盘中时机",
        width: 96,
        align: "right",
        sortValue: (row) => row.timing_score ?? (
          preferences.sort?.direction === "asc"
            ? Number.POSITIVE_INFINITY
            : Number.NEGATIVE_INFINITY
        ),
        render: (row) => row.timing_score?.toFixed(1) ?? "待更新",
      },
      {
        id: "confidence",
        label: "确信度",
        width: 96,
        align: "right",
        sortValue: (row) => row.confidence,
        render: (row) => <span>{row.confidence.toFixed(1)}</span>,
      },
      {
        id: "history",
        label: "1 / 3 / 5日胜率",
        width: 154,
        sortValue: (row) => row.historical.win_rate_5d,
        className: "column-secondary",
        render: (row) => row.historical.sample_count < 30 ? <span className="insufficient-label">样本不足</span> : <span className="history-values">{formatPct(row.historical.win_rate_1d)} / {formatPct(row.historical.win_rate_3d)} / {formatPct(row.historical.win_rate_5d)}</span>,
      },
      {
        id: "sector",
        label: "板块",
        width: 126,
        sortValue: (row) => row.dimension_scores.sector_strength,
        render: (row) => <span className="text-ellipsis" title={row.sector ?? "未映射"}>{row.sector ?? "未映射"}</span>,
      },
      {
        id: "fund_flow",
        label: "资金分",
        width: 88,
        align: "right",
        sortValue: (row) => row.dimension_scores.fund_flow,
        className: "column-secondary",
        render: (row) => row.dimension_scores.fund_flow?.toFixed(1) ?? "缺失",
      },
      {
        id: "market_cap",
        label: "总市值",
        width: 102,
        align: "right",
        sortValue: (row) => row.quote.market_cap,
        className: "column-secondary",
        render: (row) => formatMarketCap(row.quote.market_cap),
      },
      {
        id: "risk",
        label: "风险闸门",
        width: 100,
        sortValue: (row) => row.risk_gate,
        render: (row) => <span className="status-label" data-risk={row.risk_gate}>{riskLabels[row.risk_gate]}</span>,
      },
      {
        id: "entry",
        label: "操作建议",
        width: 126,
        className: "column-secondary",
        render: (row) => <span className="entry-state">{entryStateLabels[row.entry_plan.state]}</span>,
      },
      {
        id: "sparkline",
        label: "当日分时",
        width: 126,
        render: (row) => <Sparkline points={live.sparklines[row.code]} label={row.name} />,
      },
    ],
    [live.quotes, live.sparklines, preferences.sort?.direction],
  );
  const changeFilters = (next: typeof preferences.filters) => {
    if (boardFilter && next.sector !== boardFilter.name) onClearBoardFilter?.();
    preferences.setFilters(next);
  };
  const clearBoardFilter = () => {
    preferences.setFilters({ ...preferences.filters, sector: "all" });
    onClearBoardFilter?.();
  };

  return (
    <>
      <MarketStatusBar
        meta={feed.data?.meta ?? null}
        dataMode={modeForPhase(feed.data?.meta.market_phase)}
        refreshing={feed.refreshing || live.refreshing}
        onRefresh={() => void feed.refresh()}
        onOpenSettings={onOpenSettings}
      />
      <main className="workspace-content ranking-page">
        <header className="ranking-heading">
          <div><p>短周期 · 未来 1-5 个交易日</p><h1>实时雷达</h1></div>
          <dl className="ranking-stats">
            <div><dt>可选股票</dt><dd>{feed.data?.eligible_count ?? "--"}</dd></div>
            <div><dt>深度候选</dt><dd>{feed.data?.candidate_count ?? "--"}</dd></div>
            <div><dt>当前展示</dt><dd>{rows.length}</dd></div>
          </dl>
        </header>

        {boardFilter ? (
          <div className="ranking-context-filter">
            <span>来自市场总览的板块条件</span><strong>{boardFilter.name}</strong>
            <button type="button" onClick={clearBoardFilter}>清除</button>
          </div>
        ) : null}
        {feed.pending ? (
          <div className="ranking-update-banner"><span>后台榜单有 {feed.changeCount} 项排名变化，当前阅读位置已保留。</span><button type="button" onClick={feed.applyPending}>应用新排名</button></div>
        ) : null}
        {feed.loading && !feed.data ? (
          <div className="ranking-loading" role="status"><Cat aria-hidden="true" size={28} /><span>正在读取最近一次真实榜单...</span></div>
        ) : feed.error && !feed.data ? (
          <div className="ranking-error" role="alert"><TriangleAlert aria-hidden="true" size={20} /><div><h2>实时雷达暂不可用</h2><p>{feed.error}</p></div><button type="button" onClick={() => void feed.refresh()}>重新读取</button></div>
        ) : feed.data ? (
          <>
            <FilterBar
              filters={preferences.filters}
              sectors={sectors}
              showEntryState
              mobileSort={{
                options: columns.filter((column) => column.sortValue).map((column) => ({ id: column.id, label: column.label })),
                value: preferences.sort,
                onChange: preferences.setSort,
              }}
              onChange={changeFilters}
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
              mobileLayout={radarMobileLayout}
            />
          </>
        ) : null}
      </main>
      <StockDrawer row={selectedRow} liveQuote={selectedRow?.quote} onClose={() => setSelected(null)} loadKline={loadKline} />
    </>
  );
}
