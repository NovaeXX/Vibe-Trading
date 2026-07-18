import { Cat, Star, TriangleAlert } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";

import { MarketStatusBar } from "../components/market/MarketStatusBar";
import { FilterBar, type RankingFilters } from "../components/ranking/FilterBar";
import type { MobileRankingLayout } from "../components/ranking/MobileRankingList";
import { RankingTable, type RankingColumn } from "../components/ranking/RankingTable";
import { Sparkline } from "../components/ranking/Sparkline";
import { StockDrawer, type StockDetailRow } from "../components/stock/StockDrawer";
import { instrumentKey, useWatchlist } from "../components/watchlist/WatchlistContext";
import { useRankingPreferences } from "../hooks/useRankingPreferences";
import { useVisibleQuotes } from "../hooks/useVisibleQuotes";
import {
  getLiveQuotes,
  getPotentialRanking,
  getRadarRanking,
  getSparklines,
  type KlineLoader,
  type LiveQuoteLoader,
  type MarketCode,
  type MarketQuote,
  type PotentialLoader,
  type PotentialRankingPayload,
  type PotentialRow,
  type RadarLoader,
  type RadarRankingPayload,
  type RadarRow,
  type RiskGate,
  type SparklineLoader,
} from "../lib/api";
import { formatMarketCap, formatNumber, formatPct, movementClass } from "../lib/format";
import { modeForPhase, riskLabels, scoreBand } from "../lib/ranking";

interface WatchlistPageProps {
  loadRadar?: RadarLoader;
  loadPotential?: PotentialLoader;
  loadQuotes?: LiveQuoteLoader;
  loadSparklines?: SparklineLoader;
  loadKline?: KlineLoader;
  onOpenRadar: () => void;
  onOpenSettings?: () => void;
}

interface WatchlistRow {
  rank: number;
  code: string;
  market: MarketCode;
  symbol: string;
  exchange: "SH" | "SZ";
  name: string;
  score: number | null;
  confidence: number | null;
  risk_gate: RiskGate | null;
  sector: string | null;
  fund_flow: number | null;
  source: "radar" | "potential" | "industry" | null;
  quote: MarketQuote;
  detail: StockDetailRow | null;
}

const watchlistMobileLayout: MobileRankingLayout<WatchlistRow> = {
  primaryColumnIds: ["price", "score", "source"],
  secondaryColumnId: "sector",
};

const syncLabels = {
  checking: "正在检查",
  local: "仅本机",
  syncing: "同步中",
  synced: "已同步",
  pending: "待同步",
} as const;

function marketCapBand(value: number | null | undefined) {
  if (value === null || value === undefined) return null;
  if (value < 8_000_000_000) return "small";
  if (value < 30_000_000_000) return "mid";
  return "large";
}

function matchesFilters(row: WatchlistRow, filters: RankingFilters) {
  const query = filters.query.trim().toLowerCase();
  if (query && !`${row.code}${row.name}`.toLowerCase().includes(query)) return false;
  if (filters.sector !== "all" && row.sector !== filters.sector) return false;
  if (filters.rating !== "all" && (row.score === null || scoreBand(row.score) !== filters.rating)) return false;
  if (filters.risk !== "all" && row.risk_gate !== filters.risk) return false;
  if (filters.marketCap !== "all" && marketCapBand(row.quote.market_cap) !== filters.marketCap) return false;
  return true;
}

function chooseDetail(
  code: string,
  preferred: "radar" | "potential" | "industry" | undefined,
  radar: Map<string, RadarRow>,
  potential: Map<string, PotentialRow>,
): { detail: StockDetailRow | null; source: "radar" | "potential" | "industry" | null } {
  if (preferred === "potential" && potential.has(code)) return { detail: potential.get(code)!, source: "potential" };
  if (preferred === "radar" && radar.has(code)) return { detail: radar.get(code)!, source: "radar" };
  if (radar.has(code)) return { detail: radar.get(code)!, source: "radar" };
  if (potential.has(code)) return { detail: potential.get(code)!, source: "potential" };
  return { detail: null, source: preferred ?? null };
}

export function WatchlistPage({
  loadRadar = getRadarRanking,
  loadPotential = getPotentialRanking,
  loadQuotes = getLiveQuotes,
  loadSparklines = getSparklines,
  loadKline,
  onOpenRadar,
  onOpenSettings,
}: WatchlistPageProps) {
  const watchlist = useWatchlist();
  const preferences = useRankingPreferences("watchlist");
  const [radar, setRadar] = useState<RadarRankingPayload | null>(null);
  const [potential, setPotential] = useState<PotentialRankingPayload | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [visibleCodes, setVisibleCodes] = useState<string[]>([]);
  const [selected, setSelected] = useState<StockDetailRow | null>(null);
  const live = useVisibleQuotes(visibleCodes, { loadQuotes, loadSparklines });

  const refresh = useCallback(async () => {
    setLoading(true);
    setError(null);
    const [radarResult, potentialResult] = await Promise.allSettled([
      loadRadar(),
      loadPotential(),
    ]);
    if (radarResult.status === "fulfilled") setRadar(radarResult.value.data);
    if (potentialResult.status === "fulfilled") setPotential(potentialResult.value.data);
    if (radarResult.status === "rejected" && potentialResult.status === "rejected") {
      setError("评分榜单暂不可用，当前继续显示本地保存的信息。");
    }
    setLoading(false);
  }, [loadPotential, loadRadar]);

  useEffect(() => {
    if (watchlist.entries.length) void refresh();
  }, [refresh, watchlist.entries.length]);

  const allRows = useMemo<WatchlistRow[]>(() => {
    const radarRows = new Map((radar?.rows ?? []).map((row) => [row.code, row]));
    const potentialRows = new Map((potential?.rows ?? []).map((row) => [row.code, row]));
    return watchlist.entries.map((entry, index) => {
      const { detail, source } = entry.market === "A"
        ? chooseDetail(entry.symbol, entry.snapshot?.source, radarRows, potentialRows)
        : { detail: null, source: entry.snapshot?.source ?? null };
      const snapshot = entry.snapshot;
      const quote: MarketQuote = detail?.quote ?? {
        code: entry.symbol,
        exchange: entry.exchange,
        name: entry.name,
        price: snapshot?.price ?? null,
        pct: snapshot?.pct ?? null,
        volume: null,
        amount: null,
        turnover: null,
        market_cap: snapshot?.marketCap ?? null,
        timestamp: null,
      };
      return {
        rank: index + 1,
        code: instrumentKey(entry),
        market: entry.market,
        symbol: entry.symbol,
        exchange: entry.exchange,
        name: detail?.name ?? entry.name,
        score: detail?.score ?? snapshot?.score ?? null,
        confidence: detail?.confidence ?? snapshot?.confidence ?? null,
        risk_gate: detail?.risk_gate ?? snapshot?.riskGate ?? null,
        sector: detail?.sector ?? snapshot?.sector ?? null,
        fund_flow: detail?.dimension_scores.fund_flow ?? snapshot?.fundFlow ?? null,
        source,
        quote,
        detail,
      };
    });
  }, [potential?.rows, radar?.rows, watchlist.entries]);
  const rows = useMemo(
    () => allRows.filter((row) => matchesFilters(row, preferences.filters)),
    [allRows, preferences.filters],
  );
  const handleVisibleCodes = useCallback((codes: string[]) => {
    const next = codes
      .map((code) => rows.find((row) => row.code === code))
      .filter((row): row is WatchlistRow => row?.market === "A")
      .map((row) => row.symbol);
    setVisibleCodes((current) => current.join(",") === next.join(",") ? current : next);
  }, [rows]);
  const sectors = useMemo(
    () => [...new Set(allRows.map((row) => row.sector).filter(Boolean) as string[])].sort(),
    [allRows],
  );
  const columns = useMemo<RankingColumn<WatchlistRow>[]>(() => [
    { id: "rank", label: "序号", width: 58, stickyLeft: 0, sortValue: (row) => row.rank, render: (row) => <strong>{row.rank}</strong> },
    { id: "stock", label: "股票", width: 190, stickyLeft: 58, render: (row) => <div className="stock-cell"><div className="stock-name-line has-inline-code"><strong>{row.name}</strong><span className="stock-code-inline">{row.market === "A" ? row.exchange : row.market} · {row.symbol}</span><button className="watch-button" data-active="true" type="button" aria-label={`取消关注 ${row.name}`} title={`取消关注 ${row.name}`} onClick={(event) => { event.stopPropagation(); watchlist.remove({ market: row.market, symbol: row.symbol }); }}><Star aria-hidden="true" fill="currentColor" size={16} /></button></div></div> },
    { id: "price", label: "价格 / 涨跌", width: 116, stickyLeft: 248, sortValue: (row) => (row.market === "A" ? live.quotes[row.symbol] ?? row.quote : row.quote).pct, render: (row) => { const quote = row.market === "A" ? live.quotes[row.symbol] ?? row.quote : row.quote; return <div className="price-cell"><strong>{formatNumber(quote.price)}</strong><span className={movementClass(quote.pct)}>{formatPct(quote.pct)}</span></div>; } },
    { id: "score", label: "评分", width: 86, align: "right", sortValue: (row) => row.score, render: (row) => row.score?.toFixed(2) ?? "待更新" },
    { id: "confidence", label: "确信度", width: 90, align: "right", sortValue: (row) => row.confidence, render: (row) => row.confidence?.toFixed(1) ?? "--" },
    { id: "source", label: "来源", width: 88, render: (row) => row.source === "radar" ? "实时雷达" : row.source === "potential" ? "高倍潜力" : row.source === "industry" ? "产业链" : "本地自选" },
    { id: "sector", label: "板块", width: 120, sortValue: (row) => row.sector, render: (row) => row.sector ?? "待更新" },
    { id: "fund", label: "资金分", width: 88, align: "right", sortValue: (row) => row.fund_flow, render: (row) => row.fund_flow?.toFixed(1) ?? "缺失" },
    { id: "market_cap", label: "总市值", width: 104, align: "right", sortValue: (row) => row.quote.market_cap, render: (row) => formatMarketCap(row.quote.market_cap) },
    { id: "risk", label: "风险", width: 96, sortValue: (row) => row.risk_gate, render: (row) => row.risk_gate ? <span className="status-label" data-risk={row.risk_gate}>{riskLabels[row.risk_gate]}</span> : "待更新" },
    { id: "sparkline", label: "当日分时", width: 126, render: (row) => <Sparkline points={row.market === "A" ? live.sparklines[row.symbol] : undefined} label={row.name} /> },
  ], [live.quotes, live.sparklines, watchlist]);
  const meta = radar?.meta ?? potential?.meta ?? null;

  return (
    <>
      <MarketStatusBar meta={meta} dataMode={modeForPhase(meta?.market_phase)} refreshing={loading || live.refreshing} onRefresh={() => void refresh()} onOpenSettings={onOpenSettings} />
      <main className="workspace-content ranking-page watchlist-page">
        <header className="ranking-heading">
          <div><p>A股 · 本地优先</p><h1>自选股</h1></div>
          <dl className="ranking-stats"><div><dt>关注数量</dt><dd>{watchlist.entries.length}</dd></div><div><dt>同步状态</dt><dd>{syncLabels[watchlist.syncState]}</dd></div><div><dt>待同步</dt><dd>{watchlist.pendingCount}</dd></div></dl>
        </header>
        {watchlist.entries.length === 0 ? (
          <section className="watchlist-empty" aria-label="自选股空状态">
            <span aria-hidden="true"><Star size={24} /></span>
            <div><h2>还没有自选股</h2><p>从实时雷达、高倍潜力、产业链或个股详情点击星标即可加入。</p></div>
            <button type="button" onClick={onOpenRadar}>前往实时雷达</button>
          </section>
        ) : (
          <>
            {error ? <div className="watchlist-notice" role="status"><TriangleAlert aria-hidden="true" size={16} />{error}</div> : null}
            {loading && !radar && !potential ? <div className="watchlist-loading" role="status"><Cat aria-hidden="true" size={22} />正在补齐最新评分...</div> : null}
            <FilterBar filters={preferences.filters} sectors={sectors} onChange={preferences.setFilters} />
            <RankingTable rows={rows} columns={columns} sort={preferences.sort} onSortChange={preferences.setSort} onSelect={(row) => { if (row.detail) setSelected(row.detail); }} selectedCode={selected ? `A:${selected.code}` : null} emptyMessage="当前筛选条件下没有自选股" onVisibleCodes={handleVisibleCodes} initialScrollOffset={preferences.scrollOffset} onScrollOffsetChange={preferences.setScrollOffset} mobileLayout={watchlistMobileLayout} />
          </>
        )}
      </main>
      <StockDrawer row={selected} liveQuote={selected ? live.quotes[selected.code] : undefined} onClose={() => setSelected(null)} loadKline={loadKline} />
    </>
  );
}
