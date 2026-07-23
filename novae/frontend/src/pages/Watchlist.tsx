import { Activity, Cat, Pencil, Plus, Star, TriangleAlert, X } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { MarketStatusBar } from "../components/market/MarketStatusBar";
import { FilterBar, type RankingFilters } from "../components/ranking/FilterBar";
import type { MobileRankingLayout } from "../components/ranking/MobileRankingList";
import { RankingTable, type RankingColumn } from "../components/ranking/RankingTable";
import { Sparkline } from "../components/ranking/Sparkline";
import { StockDrawer, type StockDetailRow } from "../components/stock/StockDrawer";
import { StockDrawerBoundary } from "../components/stock/StockDrawerBoundary";
import { DiagnosisPanel } from "../components/stock/DiagnosisPanel";
import { PortfolioDialog } from "../components/watchlist/PortfolioDialog";
import { instrumentKey, useWatchlist } from "../components/watchlist/WatchlistContext";
import { useRankingPreferences } from "../hooks/useRankingPreferences";
import { useVisibleQuotes } from "../hooks/useVisibleQuotes";
import {
  ApiError,
  getLiveQuotes,
  createPortfolioPosition,
  deletePortfolioPosition,
  getAuthStatus,
  getPortfolioPositions,
  getPotentialRanking,
  getRadarRanking,
  getSparklines,
  getStockDecision,
  getStockDecisions,
  updatePortfolioPosition,
  type AuthStatus,
  type DecisionSnapshot,
  type DecisionSnapshotLoader,
  type DecisionSnapshotSingleLoader,
  type DiagnosisLoader,
  type EntryPlan,
  type KlineLoader,
  type LiveQuoteLoader,
  type MarketCode,
  type MarketQuote,
  type PortfolioPosition,
  type PortfolioPositionInput,
  type PortfolioPositionsResponse,
  type PortfolioPositionUpdate,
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
import { bullConfirmationLabel, bullConfirmationSortValue, entryActionForState, entryStateLabels, modeForPhase, riskLabels, rsiStateLabel, scoreBand } from "../lib/ranking";

interface WatchlistPageProps {
  loadRadar?: RadarLoader;
  loadPotential?: PotentialLoader;
  loadQuotes?: LiveQuoteLoader;
  loadSparklines?: SparklineLoader;
  loadDecisions?: DecisionSnapshotLoader;
  loadDecision?: DecisionSnapshotSingleLoader;
  loadKline?: KlineLoader;
  loadPositions?: () => Promise<PortfolioPositionsResponse>;
  loadAuthStatus?: () => Promise<AuthStatus>;
  addPosition?: (position: PortfolioPositionInput) => Promise<PortfolioPosition>;
  editPosition?: (
    market: MarketCode,
    symbol: string,
    update: PortfolioPositionUpdate,
  ) => Promise<PortfolioPosition>;
  removePosition?: (market: MarketCode, symbol: string) => Promise<void>;
  diagnose?: DiagnosisLoader;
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
  source: "radar" | "potential" | "industry" | "portfolio" | null;
  quote: MarketQuote;
  detail: StockDetailRow | null;
  entry_plan: EntryPlan | null;
  watched: boolean;
  position: PortfolioPosition | null;
}

const watchlistMobileLayout: MobileRankingLayout<WatchlistRow> = {
  primaryColumnIds: ["score", "price", "action"],
  secondaryColumnId: "sector",
};

const portfolioMobileLayout: MobileRankingLayout<WatchlistRow> = {
  primaryColumnIds: ["score", "price", "action"],
  secondaryColumnId: "position",
  alert: {
    columnId: "position_action",
    isVisible: (row) => Boolean(row.position),
  },
  variant: "portfolio",
};

type WatchlistView = "all" | "positions" | "watched";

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
function watchablePosition(position: PortfolioPosition) {
  const exchange = position.market === "A"
    ? (position.symbol.startsWith("6") ? "SH" : "SZ")
    : null;
  return {
    code: position.symbol,
    symbol: position.symbol,
    market: position.market,
    exchange,
    name: position.name,
    score: null,
    confidence: null,
    risk_gate: null,
    sector: null,
    dimension_scores: { fund_flow: null },
    quote: {
      code: position.symbol,
      exchange,
      name: position.name,
      price: position.latest_price ?? null,
      pct: null,
      volume: null,
      amount: null,
      turnover: null,
      market_cap: null,
      timestamp: position.quote_as_of ?? null,
    },
  };
}

function matchesFilters(row: WatchlistRow, filters: RankingFilters) {
  const query = filters.query.trim().toLowerCase();
  if (query && !`${row.code}${row.name}`.toLowerCase().includes(query)) return false;
  if (filters.sector !== "all" && row.sector !== filters.sector) return false;
  if (filters.rating !== "all" && (row.score === null || scoreBand(row.score) !== filters.rating)) return false;
  if (filters.risk !== "all" && row.risk_gate !== filters.risk) return false;
  if (filters.marketCap !== "all" && marketCapBand(row.quote.market_cap) !== filters.marketCap) return false;
  if (
    filters.entryState !== "all"
    && entryActionForState(row.entry_plan?.state ?? "insufficient_data") !== filters.entryState
  ) return false;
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
function normalizeAShareCode(value: string): string {
  return value.match(/\d{6}/)?.[0] ?? value.trim();
}
function entryPlanForDetail(detail: StockDetailRow | null): EntryPlan | null {
  return detail && "entry_plan" in detail ? detail.entry_plan : null;
}

export function WatchlistPage({
  loadRadar = getRadarRanking,
  loadPotential = getPotentialRanking,
  loadQuotes = getLiveQuotes,
  loadSparklines = getSparklines,
  loadDecisions = getStockDecisions,
  loadDecision = getStockDecision,
  loadKline,
  loadPositions = getPortfolioPositions,
  loadAuthStatus = getAuthStatus,
  addPosition = createPortfolioPosition,
  editPosition = updatePortfolioPosition,
  removePosition = deletePortfolioPosition,
  diagnose,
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
  const [selectedCode, setSelectedCode] = useState<string | null>(null);
  const [selectedDetailError, setSelectedDetailError] = useState<string | null>(null);
  const detailRequestRef = useRef(0);
  const [view, setView] = useState<WatchlistView>("all");
  const [positions, setPositions] = useState<PortfolioPosition[]>([]);
  const [decisions, setDecisions] = useState<Record<string, DecisionSnapshot>>({});
  const [portfolioWarning, setPortfolioWarning] = useState<string | null>(null);
  const [portfolioAccess, setPortfolioAccess] = useState<"unknown" | "connected" | "unauthorized">("unknown");
  const [portfolioDialogOpen, setPortfolioDialogOpen] = useState(false);
  const [editingPosition, setEditingPosition] = useState<PortfolioPosition | null>(null);
  const [diagnosisCode, setDiagnosisCode] = useState<string | null>(null);
  const live = useVisibleQuotes(visibleCodes, { loadQuotes, loadSparklines });

  const refreshPositions = useCallback(async () => {
    try {
      const response = await loadPositions();
      setPositions(response.items);
      response.items.forEach((position) => watchlist.add(watchablePosition(position), "portfolio"));
      setPortfolioAccess("connected");
      setPortfolioWarning(response.quote_warning ?? null);
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        setPortfolioAccess("unauthorized");
      }
      setPortfolioWarning("连接后可同步持仓；本地自选不受影响。");
    }
  }, [loadPositions, watchlist.add]);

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

  useEffect(() => {
    void refreshPositions();
  }, [refreshPositions]);

  const decisionCodesKey = useMemo(() => [...new Set([
    ...watchlist.entries.filter((entry) => entry.market === "A").map((entry) => entry.symbol),
    ...positions.filter((position) => position.market === "A").map((position) => position.symbol),
  ])].sort().join(","), [positions, watchlist.entries]);

  useEffect(() => {
    if (!decisionCodesKey) return;
    let active = true;
    void loadDecisions(decisionCodesKey.split(",")).then((response) => {
      if (!active) return;
      setDecisions((current) => ({
        ...current,
        ...Object.fromEntries(response.snapshots.map((snapshot) => [normalizeAShareCode(snapshot.code), snapshot])),
      }));
    }).catch(() => {
      if (active) setError("部分自选股的技术策略暂未更新，已保留最近可用信息。");
    });
    return () => { active = false; };
  }, [decisionCodesKey, loadDecisions]);

  const allRows = useMemo<WatchlistRow[]>(() => {
    const radarRows = new Map((radar?.rows ?? []).map((row) => [row.code, row]));
    const potentialRows = new Map((potential?.rows ?? []).map((row) => [row.code, row]));
    const positionByKey = new Map(
      positions.map((position) => [`${position.market}:${position.symbol}`, position]),
    );
    const watchedRows = watchlist.entries.map((entry, index): WatchlistRow => {
      const { detail, source } = entry.market === "A"
        ? chooseDetail(
            entry.symbol,
            entry.snapshot?.source === "portfolio" ? undefined : entry.snapshot?.source,
            radarRows,
            potentialRows,
          )
        : { detail: null, source: entry.snapshot?.source ?? null };
      const snapshot = entry.snapshot;
      const decision = entry.market === "A" ? decisions[normalizeAShareCode(entry.symbol)] ?? null : null;
      const resolvedDetail = detail ?? decision;
      const position = positionByKey.get(instrumentKey(entry)) ?? null;
      const quote: MarketQuote = detail?.quote ?? decision?.quote ?? {
        code: entry.symbol,
        exchange: entry.exchange,
        name: position?.name ?? entry.name,
        price: position?.latest_price ?? snapshot?.price ?? null,
        pct: snapshot?.pct ?? null,
        volume: null,
        amount: null,
        turnover: null,
        market_cap: snapshot?.marketCap ?? null,
        timestamp: position?.quote_as_of ?? null,
      };
      return {
        rank: index + 1,
        code: instrumentKey(entry),
        market: entry.market,
        symbol: entry.symbol,
        exchange: entry.exchange,
        name: detail?.name ?? decision?.name ?? entry.name,
        score: detail?.score ?? decision?.score ?? snapshot?.score ?? null,
        confidence: detail?.confidence ?? decision?.confidence ?? snapshot?.confidence ?? null,
        risk_gate: detail?.risk_gate ?? decision?.risk_gate ?? snapshot?.riskGate ?? null,
        sector: detail?.sector ?? decision?.sector ?? snapshot?.sector ?? null,
        fund_flow: detail?.dimension_scores?.fund_flow
          ?? decision?.dimension_scores?.fund_flow
          ?? snapshot?.fundFlow
          ?? null,
        source: source ?? (position ? "portfolio" : null),
        quote,
        detail: resolvedDetail,
        entry_plan: entryPlanForDetail(detail) ?? decision?.entry_plan ?? null,
        watched: true,
        position,
      };
    });
    const watchedKeys = new Set(watchlist.entries.map(instrumentKey));
    const positionRows = positions
      .filter((position) => !watchedKeys.has(`${position.market}:${position.symbol}`))
      .map((position, index): WatchlistRow => {
        const detailChoice = position.market === "A"
          ? chooseDetail(position.symbol, undefined, radarRows, potentialRows)
          : { detail: null, source: null };
        const detail = detailChoice.detail;
        const decision = position.market === "A" ? decisions[normalizeAShareCode(position.symbol)] ?? null : null;
        const resolvedDetail = detail ?? decision;
        const exchange = position.symbol.startsWith("6") ? "SH" as const : "SZ" as const;
        return {
          rank: watchedRows.length + index + 1,
          code: `${position.market}:${position.symbol}`,
          market: position.market,
          symbol: position.symbol,
          exchange,
          name: decision?.name ?? position.name,
          score: detail?.score ?? decision?.score ?? null,
          confidence: detail?.confidence ?? decision?.confidence ?? null,
          risk_gate: detail?.risk_gate ?? decision?.risk_gate ?? null,
          sector: detail?.sector ?? decision?.sector ?? null,
          fund_flow: detail?.dimension_scores?.fund_flow
            ?? decision?.dimension_scores?.fund_flow
            ?? null,
          source: detailChoice.source ?? "portfolio",
          quote: detail?.quote ?? decision?.quote ?? {
            code: position.symbol,
            exchange,
            name: position.name,
            price: position.latest_price ?? null,
            pct: null,
            volume: null,
            amount: null,
            turnover: null,
            timestamp: position.quote_as_of ?? null,
          },
          detail: resolvedDetail,
          entry_plan: entryPlanForDetail(detail) ?? decision?.entry_plan ?? null,
          watched: false,
          position,
        };
      });
    return [...watchedRows, ...positionRows].map((row, index) => ({ ...row, rank: index + 1 }));
  }, [decisions, positions, potential?.rows, radar?.rows, watchlist.entries]);
  const rows = useMemo(
    () => allRows
      .filter((row) => (
        view === "positions" ? Boolean(row.position) : view === "watched" ? row.watched && !row.position : true
      ))
      .filter((row) => matchesFilters(row, preferences.filters)),
    [allRows, preferences.filters, view],
  );
  const selectedRow = selectedCode
    ? allRows.find((row) => row.code === selectedCode) ?? null
    : null;
  const selectedDetail = selectedRow?.detail ?? null;
  const openDetail = useCallback((row: WatchlistRow) => {
    if (row.market !== "A") {
      setError("当前版本仅支持查看 A 股详情。");
      return;
    }
    const requestKey = row.code;
    const requestId = detailRequestRef.current + 1;
    detailRequestRef.current = requestId;
    setSelectedCode(requestKey);
    setSelectedDetailError(null);
    if (row.detail) return;
    const code = normalizeAShareCode(row.symbol);
    void loadDecision(code)
      .then((snapshot) => {
        if (detailRequestRef.current !== requestId) return;
        setDecisions((current) => ({
          ...current,
          [normalizeAShareCode(snapshot.code)]: snapshot,
        }));
        setSelectedDetailError(null);
      })
      .catch((caught) => {
        if (detailRequestRef.current !== requestId) return;
        setSelectedDetailError(
          caught instanceof Error ? caught.message : "最新详情暂时不可用，请稍后重试。",
        );
      });
  }, [loadDecision]);
  const closeDetail = useCallback(() => {
    detailRequestRef.current += 1;
    setSelectedCode(null);
    setSelectedDetailError(null);
  }, []);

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
  const savePosition = async (input: PortfolioPositionInput) => {
    try {
      const saved = editingPosition
        ? await editPosition(input.market, input.symbol, {
            name: input.name,
            quantity: input.quantity,
            average_cost: input.average_cost,
          })
        : await addPosition(input);
      setPortfolioAccess("connected");
      setPositions((current) => {
        const remaining = current.filter((item) => item.id !== saved.id);
        return [...remaining, saved];
      });
      watchlist.add(watchablePosition(saved), "portfolio");
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        setPortfolioAccess("unauthorized");
        onOpenSettings?.();
        throw new Error("连接已失效，请在设置中重新连接后再次保存。");
      }
      throw caught;
    }
  };
  const openNewPosition = async () => {
    if (portfolioAccess === "unauthorized") {
      try {
        const status = await loadAuthStatus();
        if (!status.authorized) {
          setPortfolioWarning("请先在设置中完成连接，再添加持仓。");
          onOpenSettings?.();
          return;
        }
        setPortfolioAccess("connected");
      } catch {
        setPortfolioWarning("连接状态暂时无法确认，请稍后重试。");
        return;
      }
    }
    setEditingPosition(null);
    setPortfolioDialogOpen(true);
  };
  const discardPosition = async (position: PortfolioPosition) => {
    await removePosition(position.market, position.symbol);
    setPositions((current) => current.filter((item) => item.id !== position.id));
  };
  const columns = useMemo<RankingColumn<WatchlistRow>[]>(() => {
    const identityColumns: RankingColumn<WatchlistRow>[] = [
      { id: "rank", label: "序号", width: 58, stickyLeft: 0, sortValue: (row) => row.rank, render: (row) => <strong>{row.rank}</strong> },
      { id: "stock", label: "股票", width: 220, stickyLeft: 58, render: (row) => <div className="stock-cell"><div className="stock-name-line has-inline-code"><strong>{row.name}</strong><span className="stock-code-inline">{row.market === "A" ? row.exchange : row.market} · {row.symbol}</span><button className="watch-button" data-active={row.watched} type="button" aria-label={`${row.watched ? "取消关注" : "关注"} ${row.name}`} title={`${row.watched ? "取消关注" : "关注"} ${row.name}`} onClick={(event) => { event.stopPropagation(); if (row.watched) { watchlist.remove({ market: row.market, symbol: row.symbol }); } else { watchlist.add({ code: row.symbol, symbol: row.symbol, market: row.market, exchange: row.exchange, name: row.name, score: row.score, confidence: row.confidence, risk_gate: row.risk_gate, sector: row.sector, dimension_scores: { fund_flow: row.fund_flow }, quote: row.quote }, row.source ?? "radar"); } }}><Star aria-hidden="true" fill={row.watched ? "currentColor" : "none"} size={16} /></button></div></div> },
    ];
    const decisionColumns: RankingColumn<WatchlistRow>[] = [
      { id: "score", label: "机会分", width: 96, align: "right", sortValue: (row) => row.score, render: (row) => row.score?.toFixed(2) ?? "待更新" },
      { id: "price", label: "价格 / 涨跌", width: 132, sortValue: (row) => (row.market === "A" ? live.quotes[row.symbol] ?? row.quote : row.quote).pct, render: (row) => { const quote = row.market === "A" ? live.quotes[row.symbol] ?? row.quote : row.quote; return <div className="price-cell"><strong>{formatNumber(quote.price)}</strong><span className={movementClass(quote.pct)}>{formatPct(quote.pct)}</span></div>; } },
      { id: "action", label: "操作建议", width: 106, sortValue: (row) => entryActionForState(row.entry_plan?.state ?? "insufficient_data") ?? "", render: (row) => <span className="status-label" data-entry={row.entry_plan?.state ?? "insufficient_data"}>{entryStateLabels[row.entry_plan?.state ?? "insufficient_data"]}</span> },
      { id: "rsi_state", label: "RSI指标状态", width: 118, sortValue: (row) => row.detail?.technical?.rsi14 ?? null, render: (row) => rsiStateLabel(row.detail?.technical) },
      { id: "bull_confirmation", label: "多头确认", width: 110, sortValue: (row) => bullConfirmationSortValue(row.detail?.technical), render: (row) => bullConfirmationLabel(row.detail?.technical) },
      { id: "confidence", label: "确信度", width: 90, align: "right", sortValue: (row) => row.confidence, render: (row) => row.confidence?.toFixed(1) ?? "--" },
      { id: "sector", label: "板块", width: 132, sortValue: (row) => row.sector, render: (row) => row.sector ?? "待更新" },
      { id: "fund", label: "资金分", width: 88, align: "right", sortValue: (row) => row.fund_flow, render: (row) => row.fund_flow?.toFixed(1) ?? "缺失" },
      { id: "market_cap", label: "总市值", width: 104, align: "right", sortValue: (row) => row.quote.market_cap, render: (row) => formatMarketCap(row.quote.market_cap) },
      { id: "risk", label: "风险", width: 96, sortValue: (row) => row.risk_gate, render: (row) => row.risk_gate ? <span className="status-label" data-risk={row.risk_gate}>{riskLabels[row.risk_gate]}</span> : "待更新" },
    ];
    if (view !== "positions") {
      return [...identityColumns, ...decisionColumns, { id: "sparkline", label: "当日分时", width: 126, render: (row) => <Sparkline points={row.market === "A" ? live.sparklines[row.symbol] : undefined} label={row.name} /> }];
    }
    return [
      ...identityColumns,
      ...decisionColumns,
      { id: "market_value", label: "持有市值", width: 116, align: "right", sortValue: (row) => row.position?.market_value, render: (row) => formatNumber(row.position?.market_value) },
      { id: "pnl", label: "浮动盈亏", width: 112, align: "right", sortValue: (row) => row.position?.return_percent, render: (row) => row.position ? <div className="position-pnl"><strong className={movementClass(row.position.unrealized_pnl)}>{formatNumber(row.position.unrealized_pnl)}</strong><span className={movementClass(row.position.return_percent)}>{formatPct(row.position.return_percent)}</span></div> : "--" },
      { id: "position", label: "成本 / 数量", width: 178, render: (row) => row.position ? <span className="position-cost"><span><small>成本</small><strong>{formatNumber(row.position.average_cost)}</strong></span><span><small>数量</small><strong>{formatNumber(row.position.quantity, 0)}股</strong></span></span> : "--" },
      { id: "position_action", label: "持仓操作", width: 152, render: (row) => row.position ? <div className="position-row-actions"><button className="position-diagnosis-trigger" type="button" aria-label={`诊股 ${row.name}`} title="诊股" onClick={(event) => { event.stopPropagation(); setDiagnosisCode(row.symbol); }}><Activity aria-hidden="true" size={15} /><span>诊股</span></button><button type="button" aria-label={`编辑持仓 ${row.name}`} title="编辑持仓" onClick={(event) => { event.stopPropagation(); setEditingPosition(row.position); setPortfolioDialogOpen(true); }}><Pencil aria-hidden="true" size={15} /></button><button type="button" aria-label={`删除持仓 ${row.name}`} title="删除持仓" onClick={(event) => { event.stopPropagation(); void discardPosition(row.position!); }}><X aria-hidden="true" size={15} /></button></div> : null },
    ];
  }, [live.quotes, live.sparklines, view, watchlist]);
  const mobileSortOptions = columns
    .filter((column) => ["score", "price", "action", "market_value", "pnl"].includes(column.id) && column.sortValue)
    .map((column) => ({ id: column.id, label: column.label }));
  const meta = radar?.meta ?? potential?.meta ?? null;

  return (
    <>
      <MarketStatusBar meta={meta} dataMode={modeForPhase(meta?.market_phase)} refreshing={loading || live.refreshing} onRefresh={() => void Promise.all([refresh(), refreshPositions()])} onOpenSettings={onOpenSettings} />
      <main className="workspace-content ranking-page watchlist-page">
        <header className="ranking-heading">
          <div><p>A股 · 本地优先</p><h1>自选股</h1></div>
          <div className="watchlist-heading-actions">
            <dl className="ranking-stats"><div><dt>关注</dt><dd>{watchlist.entries.length}</dd></div><div><dt>持仓</dt><dd>{positions.length}</dd></div><div><dt>同步</dt><dd>{syncLabels[watchlist.syncState]}</dd></div></dl>
            <button className="watchlist-add-position" type="button" aria-label="添加持仓" onClick={() => void openNewPosition()}><Plus aria-hidden="true" size={16} />添加持仓</button>
          </div>
        </header>
        <div className="watchlist-view-tabs" role="tablist" aria-label="自选股视图">
          <button type="button" role="tab" aria-selected={view === "all"} onClick={() => setView("all")}>全部</button>
          <button type="button" role="tab" aria-selected={view === "positions"} onClick={() => setView("positions")}>持仓</button>
          <button type="button" role="tab" aria-selected={view === "watched"} onClick={() => setView("watched")}>仅关注</button>
        </div>
        {portfolioWarning ? <div className="watchlist-notice" role="status"><TriangleAlert aria-hidden="true" size={16} />{portfolioWarning}</div> : null}
        {allRows.length === 0 ? (
          <section className="watchlist-empty" aria-label="自选股空状态">
            <span aria-hidden="true"><Star size={24} /></span>
            <div><h2>还没有自选股</h2><p>可从榜单点击星标关注，也可手动录入券商持仓。</p></div>
            <button type="button" onClick={onOpenRadar}>前往实时雷达</button>
          </section>
        ) : (
          <>
            {error ? <div className="watchlist-notice" role="status"><TriangleAlert aria-hidden="true" size={16} />{error}</div> : null}
            {loading && !radar && !potential ? <div className="watchlist-loading" role="status"><Cat aria-hidden="true" size={22} />正在补齐最新评分...</div> : null}
<FilterBar filters={preferences.filters} sectors={sectors} showEntryState mobileSort={{ options: mobileSortOptions, value: preferences.sort, onChange: preferences.setSort }} onChange={preferences.setFilters} />
            <RankingTable rows={rows} columns={columns} sort={preferences.sort} onSortChange={preferences.setSort} onSelect={openDetail} selectedCode={selectedCode} emptyMessage={view === "positions" ? "还没有持仓记录" : view === "watched" ? "没有仅关注的股票" : "当前筛选条件下没有股票"} onVisibleCodes={handleVisibleCodes} initialScrollOffset={preferences.scrollOffset} onScrollOffsetChange={preferences.setScrollOffset} hideMobileSortControls mobileLayout={view === "positions" ? portfolioMobileLayout : watchlistMobileLayout} />
          </>
        )}
      </main>
      <StockDrawerBoundary resetKey={selectedCode} onClose={closeDetail}>
        <StockDrawer
          row={selectedDetail}
          pending={selectedRow && !selectedDetail ? {
            code: selectedRow.symbol,
            exchange: selectedRow.exchange,
            name: selectedRow.name,
            error: selectedDetailError,
            onRetry: () => openDetail(selectedRow),
          } : null}
          liveQuote={selectedRow?.market === "A" ? live.quotes[selectedRow.symbol] : undefined}
          onClose={closeDetail}
          loadKline={loadKline}
          diagnose={diagnose}
        />
      </StockDrawerBoundary>
      <PortfolioDialog open={portfolioDialogOpen} position={editingPosition} onClose={() => setPortfolioDialogOpen(false)} onSubmit={savePosition} />
      {diagnosisCode ? (
        <div className="position-diagnosis-layer" onMouseDown={(event) => event.target === event.currentTarget && setDiagnosisCode(null)}>
          <section className="position-diagnosis-dialog" role="dialog" aria-modal="true" aria-label="持仓诊股">
            <header><h2>持仓诊股</h2><button className="icon-button" type="button" aria-label="关闭持仓诊股" onClick={() => setDiagnosisCode(null)}><X aria-hidden="true" size={18} /></button></header>
            <DiagnosisPanel code={diagnosisCode} diagnose={diagnose} />
          </section>
        </div>
      ) : null}
    </>
  );
}
