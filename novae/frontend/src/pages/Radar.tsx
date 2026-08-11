import { ArrowDown, ArrowUp, Cat, TriangleAlert } from "lucide-react";
import { useEffect, useMemo, useState, type KeyboardEvent, type ReactNode } from "react";

import { FilterBar } from "../components/ranking/FilterBar";
import type { MobileRankingLayout } from "../components/ranking/MobileRankingList";
import { RankingTable, type RankingColumn } from "../components/ranking/RankingTable";
import { Sparkline } from "../components/ranking/Sparkline";
import { MarketStatusBar } from "../components/market/MarketStatusBar";
import { StockDrawer } from "../components/stock/StockDrawer";
import { WatchButton } from "../components/watchlist/WatchButton";
import { useRankingFeed } from "../hooks/useRankingFeed";
import { useRankingPreferences } from "../hooks/useRankingPreferences";
import { useRadarMode, type RadarMode } from "../hooks/useRadarMode";
import { useVisibleQuotes } from "../hooks/useVisibleQuotes";
import {
  auctionDetailPreview,
  auctionObservationDetailPreview,
  auctionPerformancePreview,
  auctionStagePreview,
  resolveAuctionDemo,
} from "../dev/auctionStagePreview";
import {
  type AuctionDetailLoader,
  type AuctionLoader,
  type AuctionObservationDetailLoader,
  type AuctionPerformanceLoader,
  type AuctionRefreshLoader,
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
import { formatNumber, formatPct, movementClass } from "../lib/format";
import {
  entryStateLabels,
  bullConfirmationLabel,
  bullConfirmationSortValue,
  currentRankingScore,
  rsiStateLabel,
  matchesRankingFilters,
  modeForPhase,
} from "../lib/ranking";
import type { RadarBoardFilter } from "./MarketOverview";
import { AuctionBoardPage } from "./AuctionBoard";

const radarMobileLayout: MobileRankingLayout<RadarRow> = {
  primaryColumnIds: ["score", "price", "entry"],
  secondaryColumnId: "sector",
  mobileLabels: { score: "短线分" },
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
  loadAuction?: AuctionLoader;
  loadAuctionPerformance?: AuctionPerformanceLoader;
  loadAuctionDetail?: AuctionDetailLoader;
  loadAuctionObservationDetail?: AuctionObservationDetailLoader;
  refreshAuction?: AuctionRefreshLoader;
}

interface TrendRadarPageProps extends RadarPageProps {
  modeTabs: ReactNode;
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

function TrendRadarPage({
  boardFilter = null,
  onClearBoardFilter,
  loadRanking = getRadarRanking,
  loadQuotes = getLiveQuotes,
  loadSparklines = getSparklines,
  loadKline,
  onOpenSettings,
  pollIntervalMs = 30_000,
  modeTabs,
}: TrendRadarPageProps) {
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
        width: 190,
        stickyLeft: 64,
        render: (row) => <div className="stock-cell"><div className="stock-name-line has-inline-code"><strong>{row.name}</strong><span className="stock-code-inline">{row.exchange} · {row.code}</span><WatchButton stock={row} source="radar" /></div></div>,
      },
      {
        id: "price",
        label: "价格 / 涨跌",
        width: 124,
        stickyLeft: 254,
        sortValue: (row) => row.quote.pct,
        render: (row) => {
          const quote = live.quotes[row.code] ?? row.quote;
          return <div className="price-cell"><strong>{formatNumber(quote.price)}</strong><span className={movementClass(quote.pct)}>{formatPct(quote.pct)}</span></div>;
        },
      },
      {
        id: "score",
        label: "短线机会分",
        width: 108,
        align: "right",
        sortValue: currentRankingScore,
        render: (row) => <strong className="score-value">{currentRankingScore(row).toFixed(2)}</strong>,
      },
      {
        id: "rsi_state",
        label: "RSI指标状态",
        width: 118,
        sortValue: (row) => row.technical?.rsi14 ?? null,
        render: (row) => rsiStateLabel(row.technical),
      },
      {
        id: "bull_confirmation",
        label: "多头确认",
        width: 110,
        sortValue: (row) => bullConfirmationSortValue(row.technical),
        render: (row) => bullConfirmationLabel(row.technical),
      },
      {
        id: "sector",
        label: "板块",
        width: 154,
        sortValue: (row) => row.sector,
        render: (row) => <span className="text-ellipsis" title={row.sector ?? "未映射"}>{row.sector ?? "未映射"}</span>,
      },
      {
        id: "entry",
        label: "操作建议",
        width: 132,
        sortValue: (row) => row.entry_plan.state,
        render: (row) => <span className="entry-state">{entryStateLabels[row.entry_plan.state]}</span>,
      },
      {
        id: "sparkline",
        label: "当日分时",
        width: 148,
        render: (row) => <Sparkline points={live.sparklines[row.code]} label={row.name} />,
      },
    ],
    [live.quotes, live.sparklines],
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
      <main className="workspace-content ranking-page" data-list-scrolled={preferences.scrollOffset > 8}>
        {modeTabs}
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

function RadarModeTabs({ mode, onChange }: { mode: RadarMode; onChange: (mode: RadarMode) => void }) {
  const tabs: Array<{ value: RadarMode; label: string }> = [
    { value: "trend", label: "趋势选股" },
    { value: "auction", label: "竞价打板" },
  ];
  const handleKeyDown = (event: KeyboardEvent<HTMLButtonElement>, index: number) => {
    let nextIndex = index;
    if (event.key === "ArrowRight") nextIndex = (index + 1) % tabs.length;
    else if (event.key === "ArrowLeft") nextIndex = (index - 1 + tabs.length) % tabs.length;
    else if (event.key === "Home") nextIndex = 0;
    else if (event.key === "End") nextIndex = tabs.length - 1;
    else return;
    event.preventDefault();
    onChange(tabs[nextIndex].value);
    const target = event.currentTarget.parentElement?.querySelectorAll<HTMLButtonElement>("[role='tab']")[nextIndex];
    target?.focus();
  };
  return (
    <div className="radar-mode-tabs" role="tablist" aria-label="短线策略模式">
      {tabs.map((tab, index) => (
        <button
          id={`radar-mode-${tab.value}`}
          type="button"
          role="tab"
          aria-selected={mode === tab.value}
          tabIndex={mode === tab.value ? 0 : -1}
          onClick={() => onChange(tab.value)}
          onKeyDown={(event) => handleKeyDown(event, index)}
          key={tab.value}
        >
          {tab.label}
        </button>
      ))}
    </div>
  );
}

export function RadarPage(props: RadarPageProps) {
  const { mode, setMode } = useRadarMode();
  const demoPhase = resolveAuctionDemo(window.location.search, import.meta.env.DEV);
  const demoLoaders = useMemo(() => {
    if (!demoPhase) return null;
    const snapshot = auctionStagePreview(demoPhase);
    const performance = auctionPerformancePreview();
    return {
      ranking: async () => snapshot,
      performance: async () => performance,
      detail: async (code: string) => auctionDetailPreview(code),
      observationDetail: async (code: string) => auctionObservationDetailPreview(code),
    };
  }, [demoPhase]);
  const activeMode: RadarMode = demoLoaders ? "auction" : mode;
  const modeTabs = <RadarModeTabs mode={activeMode} onChange={setMode} />;

  if (activeMode === "auction") {
    return (
      <AuctionBoardPage
        modeTabs={modeTabs}
        loadAuction={demoLoaders?.ranking ?? props.loadAuction}
        loadPerformance={demoLoaders?.performance ?? props.loadAuctionPerformance}
        loadDetail={demoLoaders?.detail ?? props.loadAuctionDetail}
        loadObservationDetail={demoLoaders?.observationDetail ?? props.loadAuctionObservationDetail}
        loadKline={props.loadKline}
        refreshAuction={props.refreshAuction}
        onOpenSettings={props.onOpenSettings}
      />
    );
  }
  return <TrendRadarPage {...props} modeTabs={modeTabs} />;
}
