import {
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  Cat,
  RotateCcw,
  Search,
  ShieldAlert,
  SlidersHorizontal,
  TriangleAlert,
  X,
} from "lucide-react";
import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
  type ReactNode,
} from "react";

import { AuctionPerformance } from "../components/auction/AuctionPerformance";
import { MarketStatusBar } from "../components/market/MarketStatusBar";
import { RankingTable, type RankingColumn, type RankingSort } from "../components/ranking/RankingTable";
import { StockIdentity } from "../components/ranking/StockIdentity";
import { useMobileBreakpoint } from "../components/ranking/useMobileBreakpoint";
import { StockDrawer } from "../components/stock/StockDrawer";
import { WatchButton } from "../components/watchlist/WatchButton";
import {
  getAuctionDetail,
  getAuctionObservationDetail,
  getAuctionPerformance,
  getAuctionRanking,
  type AuctionDetailLoader,
  type AuctionDetailPayload,
  type AuctionExecutionState,
  type AuctionFormalState,
  type AuctionLoader,
  type AuctionMarketPhase,
  type AuctionObservationDetailLoader,
  type AuctionObservationDetailPayload,
  type AuctionObservationTier,
  type AuctionPerformanceLoader,
  type AuctionRankingPayload,
  type AuctionRefreshLoader,
  type AuctionSimulatedTrade,
  type AuctionViewMode,
  type DecisionSnapshot,
  type KlineLoader,
  type RiskGate,
} from "../lib/api";
import { formatNumber, formatPct, movementClass } from "../lib/format";
import {
  auctionPhaseLabels,
  auctionRiskLabels,
  auctionSignalLabel,
  closedObservationMobileLayout,
  executionStateLabels,
  formalAuctionMobileLayout,
  formalStateLabels,
  isLiveAuctionPhase,
  pollingTierLabel,
  previewObservationMobileLayout,
  reviewAuctionMobileLayout,
  reviewObservationMobileLayout,
  toAuctionMarketMeta,
  toObservationRows,
  toReviewRows,
  toTableRows,
  type AuctionDisplayRow,
  type AuctionObservationTableRow,
  type AuctionTableRow,
} from "./auctionBoardModel";
import { useAuctionSnapshot } from "./useAuctionSnapshot";

function keepFocusInside(event: KeyboardEvent, container: HTMLElement | null) {
  if (event.key !== "Tab" || !container) return;
  const focusable = Array.from(container.querySelectorAll<HTMLElement>(
    "button:not([disabled]), a[href], input:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex='-1'])",
  ));
  if (!focusable.length) return;
  const first = focusable[0];
  const last = focusable[focusable.length - 1];
  if (event.shiftKey && document.activeElement === first) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault();
    first.focus();
  }
}

type AuctionStreakFilter = "all" | "first" | "second" | "high";
type AuctionRiskFilter = RiskGate | "all";
type AuctionClosedTab = "review" | "observation" | "trades";
type AuctionTradeFilter = "all" | "open" | "exit_pending" | "closed";

interface AuctionFilters {
  query: string;
  formalState: AuctionFormalState | "all";
  executionState: AuctionExecutionState | "all";
  streak: AuctionStreakFilter;
  sector: string;
  risk: AuctionRiskFilter;
}

const DEFAULT_AUCTION_FILTERS: AuctionFilters = {
  query: "",
  formalState: "all",
  executionState: "all",
  streak: "all",
  sector: "all",
  risk: "all",
};

function AuctionFilterBar({
  value,
  sectors,
  sort,
  sortOptions,
  showFormalFilters,
  onChange,
  onSortChange,
}: {
  value: AuctionFilters;
  sectors: string[];
  sort: RankingSort | null;
  sortOptions: Array<{ id: string; label: string }>;
  showFormalFilters: boolean;
  onChange: (value: AuctionFilters) => void;
  onSortChange: (value: RankingSort | null) => void;
}) {
  const isMobile = useMobileBreakpoint();
  const [filterOpen, setFilterOpen] = useState(false);
  const [sortOpen, setSortOpen] = useState(false);
  const filterTriggerRef = useRef<HTMLButtonElement>(null);
  const sortTriggerRef = useRef<HTMLButtonElement>(null);
  const filterDialogRef = useRef<HTMLElement>(null);
  const sortDialogRef = useRef<HTMLElement>(null);
  useEffect(() => {
    const container = filterOpen ? filterDialogRef.current : sortOpen ? sortDialogRef.current : null;
    if (!container) return;
    const trigger = filterOpen ? filterTriggerRef.current : sortTriggerRef.current;
    window.requestAnimationFrame(() => container.querySelector<HTMLElement>("button, input, select")?.focus());
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        filterOpen ? setFilterOpen(false) : setSortOpen(false);
        return;
      }
      keepFocusInside(event, container);
    };
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("keydown", handleKeyDown);
      trigger?.focus();
    };
  }, [filterOpen, sortOpen]);
  const update = <Key extends keyof AuctionFilters>(key: Key, next: AuctionFilters[Key]) => {
    onChange({ ...value, [key]: next });
  };
  const activeCount = [
    showFormalFilters && value.formalState !== "all",
    showFormalFilters && value.executionState !== "all",
    value.streak !== "all",
    value.sector !== "all",
    value.risk !== "all",
  ].filter(Boolean).length;
  const fields = (
    <div className="auction-filter-fields">
      {showFormalFilters ? <>
        <label><span>正式信号</span><select aria-label="正式信号" value={value.formalState} onChange={(event) => update("formalState", event.target.value as AuctionFilters["formalState"])}><option value="all">全部信号</option>{Object.entries(formalStateLabels).map(([option, label]) => <option value={option} key={option}>{label}</option>)}</select></label>
        <label><span>当前执行</span><select aria-label="当前执行" value={value.executionState} onChange={(event) => update("executionState", event.target.value as AuctionFilters["executionState"])}><option value="all">全部状态</option>{Object.entries(executionStateLabels).map(([option, label]) => <option value={option} key={option}>{label}</option>)}</select></label>
      </> : null}
      <label><span>连板层级</span><select aria-label="连板层级" value={value.streak} onChange={(event) => update("streak", event.target.value as AuctionStreakFilter)}><option value="all">全部连板</option><option value="first">首板</option><option value="second">二连板</option><option value="high">三板及以上</option></select></label>
      <label><span>题材板块</span><select aria-label="题材板块" value={value.sector} onChange={(event) => update("sector", event.target.value)}><option value="all">全部板块</option>{sectors.map((sector) => <option value={sector} key={sector}>{sector}</option>)}</select></label>
      <label><span>风险状态</span><select aria-label="风险状态" value={value.risk} onChange={(event) => update("risk", event.target.value as AuctionRiskFilter)}><option value="all">全部风险</option><option value="passed">已通过</option><option value="caution">需谨慎</option><option value="blocked">已阻断</option></select></label>
    </div>
  );
  return (
    <>
      <div className="auction-filter-bar" data-mobile={isMobile} aria-label="竞价候选筛选工具栏">
        <label className="ranking-search">
          <Search aria-hidden="true" size={16} />
          <span className="sr-only">搜索竞价候选</span>
          <input aria-label="搜索竞价候选" type="search" placeholder="代码或名称" value={value.query} onChange={(event) => update("query", event.target.value)} />
        </label>
        {isMobile ? (
          <>
            <button ref={filterTriggerRef} className="ranking-filter-trigger" type="button" aria-label={activeCount ? `打开筛选，已启用 ${activeCount} 项` : "打开筛选"} title="筛选" onClick={() => { setSortOpen(false); setFilterOpen(true); }}><SlidersHorizontal aria-hidden="true" size={18} />{activeCount ? <span>{activeCount}</span> : null}</button>
            <button ref={sortTriggerRef} className="ranking-sort-trigger" type="button" aria-label="打开排序" title="排序" onClick={() => { setFilterOpen(false); setSortOpen(true); }}><ArrowUpDown aria-hidden="true" size={18} /></button>
          </>
        ) : (
          <>{fields}<button className="filter-reset-button" type="button" aria-label="重置筛选" title="重置筛选" onClick={() => onChange(DEFAULT_AUCTION_FILTERS)}><RotateCcw aria-hidden="true" size={15} /></button></>
        )}
      </div>
      {isMobile && filterOpen ? (
        <div className="ranking-sheet-backdrop" onMouseDown={(event) => event.target === event.currentTarget && setFilterOpen(false)}>
          <section ref={filterDialogRef} className="ranking-sheet" role="dialog" aria-modal="true" aria-labelledby="auction-filter-title">
            <header className="ranking-sheet-header"><h2 id="auction-filter-title">筛选条件</h2><button type="button" aria-label="关闭筛选" autoFocus onClick={() => { setFilterOpen(false); window.requestAnimationFrame(() => filterTriggerRef.current?.focus()); }}><X aria-hidden="true" size={19} /></button></header>
            {fields}
            <footer className="ranking-sheet-actions"><button className="ranking-sheet-reset" type="button" onClick={() => onChange(DEFAULT_AUCTION_FILTERS)}><RotateCcw aria-hidden="true" size={16} />重置</button><button className="ranking-sheet-primary" type="button" onClick={() => { setFilterOpen(false); window.requestAnimationFrame(() => filterTriggerRef.current?.focus()); }}>完成</button></footer>
          </section>
        </div>
      ) : null}
      {isMobile && sortOpen ? (
        <div className="ranking-sheet-backdrop" onMouseDown={(event) => event.target === event.currentTarget && setSortOpen(false)}>
          <section ref={sortDialogRef} className="ranking-sheet ranking-sort-sheet" role="dialog" aria-modal="true" aria-labelledby="auction-sort-title">
            <header className="ranking-sheet-header"><h2 id="auction-sort-title">排序方式</h2><button type="button" aria-label="关闭排序" autoFocus onClick={() => { setSortOpen(false); window.requestAnimationFrame(() => sortTriggerRef.current?.focus()); }}><X aria-hidden="true" size={19} /></button></header>
            <div className="ranking-sort-fields"><label><span>排序指标</span><select aria-label="移动榜单排序" value={sort?.columnId ?? ""} onChange={(event) => onSortChange(event.target.value ? { columnId: event.target.value, direction: "desc" } : null)}><option value="">默认排序</option>{sortOptions.map((option) => <option value={option.id} key={option.id}>{option.label}</option>)}</select></label><button className="mobile-sort-direction" type="button" aria-label="切换排序方向" disabled={!sort} onClick={() => sort && onSortChange({ ...sort, direction: sort.direction === "desc" ? "asc" : "desc" })}>{sort?.direction === "asc" ? <ArrowUp aria-hidden="true" size={17} /> : <ArrowDown aria-hidden="true" size={17} />}</button></div>
            <footer className="ranking-sheet-actions"><button className="ranking-sheet-primary" type="button" onClick={() => { setSortOpen(false); window.requestAnimationFrame(() => sortTriggerRef.current?.focus()); }}>完成</button></footer>
          </section>
        </div>
      ) : null}
    </>
  );
}

function AuctionStatus({ state }: { state: AuctionFormalState }) {
  return <span className="auction-state" data-state={state}>{auctionSignalLabel(state)}</span>;
}

function ExecutionStatus({
  state,
  phase,
}: {
  state: AuctionExecutionState | null;
  phase: AuctionMarketPhase;
}) {
  const fallback = phase === "auction_final"
    ? "等待开盘"
    : phase === "closed" ? "未触发" : "量价待确认";
  return (
    <span className="auction-execution" data-state={state ?? "pending"}>
      {state ? executionStateLabels[state] : fallback}
    </span>
  );
}

function compactAmount(value: number | null): string {
  if (value == null) return "--";
  if (value >= 100_000_000) return `${(value / 100_000_000).toFixed(2)}亿`;
  if (value >= 10_000) return `${(value / 10_000).toFixed(0)}万`;
  return formatNumber(value, 0);
}

function AuctionSignalPanel({
  row,
  loadDetail,
  loadPerformance,
}: {
  row: AuctionTableRow;
  loadDetail: AuctionDetailLoader;
  loadPerformance: AuctionPerformanceLoader;
}) {
  const [detail, setDetail] = useState<AuctionDetailPayload | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [reloadToken, setReloadToken] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    setDetail(null);
    setError(null);
    void loadDetail(row.code, { signal: controller.signal }, row.signal.id)
      .then((result) => !controller.signal.aborted && setDetail(result))
      .catch((caught) => {
        if (!controller.signal.aborted) {
          setError(caught instanceof Error ? caught.message : "竞价详情暂不可用");
        }
      });
    return () => controller.abort();
  }, [loadDetail, reloadToken, row.code, row.execution_state, row.signal.id]);

  const breakdown = detail?.signal.breakdown ?? row.signal.breakdown;
  const trade = detail?.simulated_trade ?? row.trade;
  const inputNumber = (key: string) => {
    const value = breakdown.inputs[key];
    return typeof value === "number" && Number.isFinite(value) ? value : null;
  };
  const evidence = [
    ["涨停家数", inputNumber("limit_up_count"), "家"],
    ["跌停家数", inputNumber("limit_down_count"), "家"],
    ["炸板率", inputNumber("break_rate"), "%"],
    ["最高连板", inputNumber("max_streak"), "板"],
    ["板块涨跌", inputNumber("sector_return_pct"), "%"],
    ["板块主力净比", inputNumber("sector_main_net_ratio"), "%"],
    ["同题材涨停", inputNumber("theme_limit_count"), "家"],
    ["板块龙头位次", inputNumber("sector_leader_rank"), ""],
  ] as const;
  const dimensions = [
    ["市场情绪", breakdown.market_sentiment, 20],
    ["板块强度", breakdown.sector_strength, 20],
    ["昨日板型", breakdown.previous_board, 25],
    ["最终竞价", breakdown.final_auction, 25],
    ["人气资金", breakdown.popularity_fund, 10],
  ] as const;

  return (
    <div className="auction-drawer-body">
          <section className="auction-detail-lead">
            <div><span>最终竞价价</span><strong>{formatNumber(row.signal.final_auction?.price)}</strong></div>
            <div><span>竞价涨幅</span><strong className={movementClass(row.auctionChangePct)}>{formatPct(row.auctionChangePct)}</strong></div>
            <div><span>竞价金额</span><strong>{compactAmount(row.auctionAmount)}</strong></div>
            <div><span>题材</span><strong>{row.sector ?? "待映射"}</strong></div>
          </section>
          <p className="auction-execution-reason">{row.execution_reason ?? "当前阶段尚未形成开盘执行判断。"}</p>
          {error ? <div className="drawer-error" role="alert"><TriangleAlert aria-hidden="true" size={18} /><span>{error}</span><button type="button" className="secondary-button" onClick={() => setReloadToken((value) => value + 1)}>重试</button></div> : null}
          <section className="auction-breakdown" aria-label="竞价评分拆解">
            <header><h3>五项评分</h3><span>总分 {breakdown.total.toFixed(2)}</span></header>
            {dimensions.map(([label, value, maximum]) => (
              <div key={label}>
                <span>{label}</span>
                <div className="score-meter" aria-hidden="true"><span style={{ width: `${((value ?? 0) / maximum) * 100}%` }} /></div>
                <strong>{value == null ? "缺失" : `${value.toFixed(1)} / ${maximum}`}</strong>
              </div>
            ))}
          </section>
          <section className="auction-market-evidence" aria-label="板块与市场情绪证据">
            <h3>板块与市场情绪</h3>
            <dl>{evidence.map(([label, value, unit]) => <div key={label}><dt>{label}</dt><dd>{value == null ? "--" : `${formatNumber(value)}${unit}`}</dd></div>)}</dl>
          </section>
          <section className="auction-risk-summary">
            <h3>风险与留痕</h3>
            {row.signal.risk_flags.length ? <ul>{row.signal.risk_flags.map((flag) => <li key={flag}>{flag}</li>)}</ul> : <p>已接入风险项未发现阻断信号。</p>}
            <p>执行事件 {detail?.execution_events.length ?? 0} 条；{detail?.outcome ? "本次结果已回填" : "结果等待后续交易日回填"}。</p>
          </section>
          {detail?.outcome ? (
            <section className="auction-outcome" aria-label="本次信号结果">
              <header><h3>本次信号结果</h3><span>{detail.outcome.executable ? "可执行样本" : "未计入执行胜率"}</span></header>
              <dl>
                <div><dt>T+1</dt><dd className={movementClass(detail.outcome.return_1d)}>{formatPct(detail.outcome.return_1d)}</dd></div>
                <div><dt>退出价</dt><dd>{formatNumber(detail.outcome.exit_price)}</dd></div>
                <div><dt>T+3</dt><dd className={movementClass(detail.outcome.return_3d)}>{formatPct(detail.outcome.return_3d)}</dd></div>
                <div><dt>T+5</dt><dd className={movementClass(detail.outcome.return_5d)}>{formatPct(detail.outcome.return_5d)}</dd></div>
                <div><dt>最大有利波动</dt><dd>{formatPct(detail.outcome.max_favorable_1d)}</dd></div>
                <div><dt>最大不利波动</dt><dd>{formatPct(detail.outcome.max_adverse_1d)}</dd></div>
              </dl>
              {detail.outcome.exclusion_reason ? <p>{detail.outcome.exclusion_reason}</p> : null}
              {detail.outcome.exit_reason ? <p>{detail.outcome.exit_reason}</p> : null}
            </section>
          ) : null}
          {trade ? (
            <section className="auction-outcome auction-trade-detail" aria-label="模拟交易">
              <header><h3>模拟交易</h3><AuctionTradeStatus trade={trade} /></header>
              <dl>
                <div><dt>买入价</dt><dd>{formatNumber(trade.entry_price)}</dd></div>
                <div><dt>买入时间</dt><dd>{formatAuctionTime(trade.entry_timestamp)}</dd></div>
                <div><dt>{tradePriceLabel(trade)}</dt><dd>{formatNumber(tradeDisplayPrice(trade))}</dd></div>
                <div><dt>{tradeTimeLabel(trade)}</dt><dd>{formatAuctionTime(tradeDisplayTime(trade))}</dd></div>
                <div><dt>{tradeReturnLabel(trade)}</dt><dd className={movementClass(tradeDisplayReturn(trade))}>{formatPct(tradeDisplayReturn(trade))}</dd></div>
                <div><dt>持有交易日</dt><dd>{trade.holding_trade_days}</dd></div>
              </dl>
              <p>{trade.exit_reason ?? trade.pending_exit_reason ?? "等待自适应卖出条件"}</p>
            </section>
          ) : null}
          <AuctionPerformance loadPerformance={loadPerformance} />
    </div>
  );
}

const auctionTradeStateLabels: Record<AuctionSimulatedTrade["state"], string> = {
  open: "持仓中",
  exit_pending: "等待卖出",
  closed: "已卖出",
};

function isClosedTrade(trade: AuctionSimulatedTrade): boolean {
  return trade.state === "closed";
}

function tradeDisplayPrice(trade: AuctionSimulatedTrade): number | null {
  return isClosedTrade(trade) ? trade.exit_price : trade.mark_price;
}

function tradeDisplayReturn(trade: AuctionSimulatedTrade): number | null {
  return isClosedTrade(trade) ? trade.return_pct : trade.mark_return_pct;
}

function tradePriceLabel(trade: AuctionSimulatedTrade): string {
  return isClosedTrade(trade) ? "卖出价" : "当前价";
}

function tradeTimeLabel(trade: AuctionSimulatedTrade): string {
  return isClosedTrade(trade) ? "卖出时间" : "估值时间";
}

function tradeReturnLabel(trade: AuctionSimulatedTrade): string {
  return isClosedTrade(trade) ? "策略收益" : "浮动收益";
}

function tradeDisplayTime(trade: AuctionSimulatedTrade): string | null {
  return isClosedTrade(trade) ? trade.exit_timestamp : trade.mark_timestamp;
}

function AuctionTradeStatus({ trade }: { trade: AuctionSimulatedTrade | null | undefined }) {
  if (!trade) return <span className="auction-trade-state" data-state="none">未执行</span>;
  return <span className="auction-trade-state" data-state={trade.state}>{auctionTradeStateLabels[trade.state]}</span>;
}

function formatAuctionTime(value: string | null): string {
  if (!value) return "--";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return new Intl.DateTimeFormat("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(parsed);
}

function AuctionTradeHistory({
  trades,
  onOpen,
  onScrollOffsetChange,
  onViewportChange,
}: {
  trades: AuctionSimulatedTrade[];
  onOpen?: (trade: AuctionSimulatedTrade) => void;
  onScrollOffsetChange?: (offset: number) => void;
  onViewportChange?: (viewport: HTMLDivElement | null) => void;
}) {
  const isMobile = useMobileBreakpoint();
  const openLabel = (trade: AuctionSimulatedTrade) =>
    `查看${auctionTradeStateLabels[trade.state]}的${trade.name}详情`;
  const handleKeyDown = (
    event: ReactKeyboardEvent<HTMLElement>,
    trade: AuctionSimulatedTrade,
  ) => {
    if (!onOpen || (event.key !== "Enter" && event.key !== " ")) return;
    event.preventDefault();
    onOpen(trade);
  };
  if (isMobile) {
    return (
      <div
        className="auction-trade-cards"
        ref={onViewportChange}
        aria-label="策略模拟交易记录"
        onScroll={(event) => onScrollOffsetChange?.(event.currentTarget.scrollTop)}
      >
        {trades.map((trade) => (
          <article
            className="auction-trade-card"
            key={trade.id}
            data-clickable={Boolean(onOpen)}
          >
            {onOpen ? (
              <button
                className="auction-trade-card-open-button"
                type="button"
                aria-label={openLabel(trade)}
                onClick={() => onOpen(trade)}
              />
            ) : null}
            <header><div className="auction-trade-stock-button"><strong>{trade.name}</strong><span>{trade.exchange} · {trade.code}</span></div><AuctionTradeStatus trade={trade} /></header>
            <dl>
              <div><dt>{tradeReturnLabel(trade)}</dt><dd className={movementClass(tradeDisplayReturn(trade))}>{formatPct(tradeDisplayReturn(trade))}</dd></div>
              <div><dt>{isClosedTrade(trade) ? "买入 / 卖出" : "买入 / 当前价"}</dt><dd>{formatNumber(trade.entry_price)} / {formatNumber(tradeDisplayPrice(trade))}</dd></div>
              <div><dt>持有交易日</dt><dd>{trade.holding_trade_days}</dd></div>
            </dl>
            <footer><span>{trade.exit_reason ?? trade.pending_exit_reason ?? "等待自适应卖出条件"}</span><time>{formatAuctionTime(tradeDisplayTime(trade))}</time></footer>
          </article>
        ))}
      </div>
    );
  }
  return (
    <div
      className="auction-trade-table-wrap"
      ref={onViewportChange}
      onScroll={(event) => onScrollOffsetChange?.(event.currentTarget.scrollTop)}
    >
      <table className="auction-trade-table">
        <thead><tr><th>股票</th><th>模拟状态</th><th>买入价</th><th>当前 / 卖出价</th><th>浮动 / 策略收益</th><th>持有交易日</th><th>退出原因</th><th>更新时间</th></tr></thead>
        <tbody>{trades.map((trade) => (
          <tr
            key={trade.id}
            tabIndex={onOpen ? 0 : undefined}
            aria-label={onOpen ? openLabel(trade) : undefined}
            data-clickable={Boolean(onOpen)}
            onClick={() => onOpen?.(trade)}
            onKeyDown={(event) => handleKeyDown(event, trade)}
          >
            <td><div className="auction-trade-stock-button"><strong>{trade.name}</strong><span>{trade.exchange} · {trade.code}</span></div></td>
            <td><AuctionTradeStatus trade={trade} /></td>
            <td>{formatNumber(trade.entry_price)}</td>
            <td>{formatNumber(tradeDisplayPrice(trade))}</td>
            <td><strong className={movementClass(tradeDisplayReturn(trade))}>{formatPct(tradeDisplayReturn(trade))}</strong></td>
            <td>{trade.holding_trade_days}</td>
            <td>{trade.exit_reason ?? trade.pending_exit_reason ?? "等待自适应卖出条件"}</td>
            <td>{formatAuctionTime(tradeDisplayTime(trade))}</td>
          </tr>
        ))}</tbody>
      </table>
    </div>
  );
}

function AuctionTradeDialog({
  trades,
  kind,
  onClose,
  onOpen,
}: {
  trades: AuctionSimulatedTrade[];
  kind: "holdings" | "sold";
  onClose: () => void;
  onOpen: (trade: AuctionSimulatedTrade) => void;
}) {
  const dialogRef = useRef<HTMLElement>(null);
  const closeButtonRef = useRef<HTMLButtonElement>(null);
  const isSold = kind === "sold";
  const title = isSold ? "已卖出明细" : "持仓明细";
  const closeLabel = `关闭${title}`;

  useEffect(() => {
    closeButtonRef.current?.focus();
    const handleKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
      keepFocusInside(event, dialogRef.current);
    };
    document.addEventListener("keydown", handleKey);
    return () => document.removeEventListener("keydown", handleKey);
  }, [onClose]);

  return (
    <div className="auction-holdings-layer">
      <button className="drawer-backdrop" type="button" aria-label={closeLabel} onClick={onClose} />
      <aside
        ref={dialogRef}
        className="auction-holdings-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="auction-trades-dialog-title"
      >
        <header>
          <div>
            <span>{isSold ? "策略模拟交易" : "策略模拟持仓"}</span>
            <h2 id="auction-trades-dialog-title">{title}</h2>
          </div>
          <strong>{trades.length} {isSold ? "笔" : "只"}</strong>
          <button
            ref={closeButtonRef}
            className="icon-button"
            type="button"
            aria-label={closeLabel}
            title="关闭"
            onClick={onClose}
          >
            <X aria-hidden="true" size={18} />
          </button>
        </header>
        {trades.length ? (
          <AuctionTradeHistory trades={trades} onOpen={onOpen} />
        ) : (
          <div className="ranking-empty">{isSold ? "当前没有已卖出的模拟交易" : "当前没有未卖出的模拟持仓"}</div>
        )}
      </aside>
    </div>
  );
}
function AuctionActionStatus({
  row,
  phase,
}: {
  row: AuctionTableRow;
  phase: AuctionMarketPhase;
}) {
  if (row.trade) {
    return <span className="auction-action" data-state="allow">买入价 {formatNumber(row.trade.entry_price)}</span>;
  }
  if (row.execution_state === "pending_order") {
    return <span className="auction-action" data-state="pending_order">挂单价 {formatNumber(row.signal.final_auction?.price)}</span>;
  }
  if (row.execution_state === "allow") {
    return <span className="auction-action" data-state="allow">买入价 {formatNumber(row.quoteForDisplay.price)}</span>;
  }
  if (row.execution_state === "cancel") {
    return <span className="auction-action" data-state="cancel">取消参与</span>;
  }
  if (row.execution_state === "untradeable" || row.signal.formal_state === "untradeable") {
    return <span className="auction-action" data-state="untradeable">当前不可成交</span>;
  }
  if (row.execution_state === "wait") {
    const reason = row.execution_reason ?? "";
    const label = phase === "auction_final"
      ? "等待开盘"
      : reason.includes("延迟") || reason.includes("更新")
        ? "行情更新中"
        : reason.includes("不完整") || reason.includes("缺少")
          ? "数据待补全"
          : phase === "closed"
            ? "未触发"
            : "量价待确认";
    return <span className="auction-action" data-state="wait">{label}</span>;
  }
  if (row.signal.formal_state === "triggered") {
    return <span className="auction-action" data-state="triggered">买入信号</span>;
  }
  if (row.signal.formal_state === "confirm_open") {
    const label = phase === "auction_final"
      ? "等待开盘"
      : phase === "closed"
        ? "未触发"
        : "量价待确认";
    return <span className="auction-action" data-state="confirm_open">{label}</span>;
  }
  return <span className="auction-action" data-state={row.signal.formal_state}>{formalStateLabels[row.signal.formal_state]}</span>;
}

function AuctionObservationPanel({
  row,
  loadDetail,
}: {
  row: AuctionObservationTableRow;
  loadDetail: AuctionObservationDetailLoader;
}) {
  const [detail, setDetail] = useState<AuctionObservationDetailPayload | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    setDetail(null);
    setError(null);
    void loadDetail(row.code, { signal: controller.signal })
      .then((result) => !controller.signal.aborted && setDetail(result))
      .catch((caught) => {
        if (!controller.signal.aborted) {
          setError(caught instanceof Error ? caught.message : "观察详情暂不可用");
        }
      });
    return () => controller.abort();
  }, [loadDetail, row.code, row.observation.id, row.observation.updated_at]);

  const observation = detail?.observation ?? row.observation;
  const dimensions = [
    ["昨日打板", observation.breakdown.board_acceptance, 30],
    ["板块题材", observation.breakdown.sector_theme, 25],
    ["人气资金", observation.breakdown.popularity_fund, 20],
    ["市场情绪", observation.breakdown.market_sentiment, 15],
  ] as const;
  return (
    <div className="auction-drawer-body">
      <section className="auction-detail-lead">
        <div><span>观察评分</span><strong>{observation.score.toFixed(2)}</strong></div>
        <div><span>观察层级</span><strong>{observation.tier === "core" ? "重点关注" : "持续观察"}</strong></div>
        <div><span>数据覆盖</span><strong>{observation.breakdown.coverage_pct.toFixed(0)}%</strong></div>
        <div><span>题材</span><strong>{row.sector ?? "待映射"}</strong></div>
      </section>
      <p className="auction-execution-reason">观察池详情：用于盘前跟踪与候选比较，不构成买入信号。</p>
      {error ? <div className="drawer-error" role="alert"><TriangleAlert aria-hidden="true" size={18} /><span>{error}</span></div> : null}
      <section className="auction-breakdown" aria-label="观察评分拆解">
        <header><h3>观察评分</h3><span>总分 {observation.breakdown.total.toFixed(2)}</span></header>
        {dimensions.map(([label, value, maximum]) => (
          <div key={label}>
            <span>{label}</span>
            <div className="score-meter" aria-hidden="true"><span style={{ width: `${((value ?? 0) / maximum) * 100}%` }} /></div>
            <strong>{value == null ? "缺失" : `${value.toFixed(1)} / ${maximum}`}</strong>
          </div>
        ))}
      </section>
      <section className="auction-risk-summary">
        <h3>风险与留痕</h3>
        {observation.risk_flags.length ? <ul>{observation.risk_flags.map((flag) => <li key={flag}>{flag}</li>)}</ul> : <p>已接入风险项未发现阻断信号。</p>}
        <p>龙虎榜状态：{observation.dragon_tiger_state === "verified_listed" ? "已核验上榜" : observation.dragon_tiger_state === "verified_not_listed" ? "已核验未上榜" : "待核验"}。</p>
      </section>
    </div>
  );
}

function auctionObservationDecisionSnapshot(row: AuctionObservationTableRow): DecisionSnapshot {
  const breakdown = row.observation.breakdown;
  const percentage = (value: number | null, maximum: number) => value == null
    ? null
    : Math.min(100, Math.max(0, (value / maximum) * 100));
  return {
    code: row.code,
    exchange: row.exchange,
    name: row.name,
    sector: row.sector,
    quote: row.quoteForDisplay,
    score: row.score,
    confidence: row.score,
    risk_gate: row.observation.risk_gate,
    risk_flags: row.observation.risk_flags,
    dimension_scores: {
      board_acceptance: percentage(breakdown.board_acceptance, 30),
      sector_theme: percentage(breakdown.sector_theme, 25),
      popularity_fund: percentage(breakdown.popularity_fund, 20),
      market_sentiment: percentage(breakdown.market_sentiment, 15),
    },
    technical: null,
    entry_plan: {
      state: "wait_confirmation",
      entry_low: null,
      entry_high: null,
      target_low: null,
      target_high: null,
      stop_loss: null,
      risk_reward_ratio: null,
      trigger: "以 09:25 正式信号为准",
      rationale: "当前仅为观察池候选，未形成正式买入信号。",
    },
    generated_at: row.observation.updated_at,
    data_as_of: row.quoteForDisplay.timestamp ?? row.observation.updated_at,
    warnings: Object.values(breakdown.missing_reasons),
  };
}

function auctionDecisionSnapshot(row: AuctionTableRow): DecisionSnapshot {
  const breakdown = row.signal.breakdown;
  const percentage = (value: number | null, maximum: number) => value == null
    ? null
    : Math.min(100, Math.max(0, (value / maximum) * 100));
  const entryState = row.execution_state === "allow"
    ? "ready"
    : row.execution_state === "pending_order" || row.execution_state === "wait" || row.execution_state === null
      ? "wait_confirmation"
      : row.execution_state === "untradeable"
        ? "blocked"
        : "not_participating";
  return {
    code: row.code,
    exchange: row.exchange,
    name: row.name,
    sector: row.sector,
    quote: row.quoteForDisplay,
    score: row.score,
    confidence: row.score,
    risk_gate: row.signal.risk_gate,
    risk_flags: row.signal.risk_flags,
    dimension_scores: {
      market_sentiment: percentage(breakdown.market_sentiment, 20),
      sector_strength: percentage(breakdown.sector_strength, 20),
      previous_board: percentage(breakdown.previous_board, 25),
      final_auction: percentage(breakdown.final_auction, 25),
      popularity_fund: percentage(breakdown.popularity_fund, 10),
    },
    technical: null,
    entry_plan: {
      state: entryState,
      entry_low: null,
      entry_high: null,
      target_low: null,
      target_high: null,
      stop_loss: null,
      risk_reward_ratio: null,
      trigger: "以 09:25 正式信号和 09:30-09:35 动态执行闸门为准",
      rationale: row.execution_reason ?? "当前阶段尚未形成开盘执行判断。",
    },
    generated_at: row.signal.created_at,
    data_as_of: row.quoteForDisplay.timestamp ?? row.signal.created_at,
    warnings: Object.values(breakdown.missing_reasons),
  };
}

export interface AuctionBoardPageProps {
  modeTabs?: ReactNode;
  loadAuction?: AuctionLoader;
  loadPerformance?: AuctionPerformanceLoader;
  loadDetail?: AuctionDetailLoader;
  loadObservationDetail?: AuctionObservationDetailLoader;
  loadKline?: KlineLoader;
  /** Deprecated operator endpoint kept only for integration compatibility; the page never invokes it. */
  refreshAuction?: AuctionRefreshLoader;
  onOpenSettings?: () => void;
}

type AuctionObservationTierFilter = "all" | AuctionObservationTier;

export function AuctionBoardPage({
  modeTabs,
  loadAuction = getAuctionRanking,
  loadPerformance = getAuctionPerformance,
  loadDetail = getAuctionDetail,
  loadObservationDetail = getAuctionObservationDetail,
  loadKline,
  onOpenSettings,
}: AuctionBoardPageProps) {
  const { snapshot, loading, refreshing, error, refreshSnapshot } = useAuctionSnapshot(loadAuction);
  const [filters, setFilters] = useState<AuctionFilters>(DEFAULT_AUCTION_FILTERS);
  const [sort, setSort] = useState<RankingSort | null>({ columnId: "score", direction: "desc" });
  const [selectedCode, setSelectedCode] = useState<string | null>(null);
  const [selectedSignalId, setSelectedSignalId] = useState<string | null>(null);
  const [tradeDialog, setTradeDialog] = useState<{
    kind: "holdings" | "sold";
    trades: AuctionSimulatedTrade[];
  } | null>(null);
  const [detachedSelected, setDetachedSelected] = useState<AuctionTableRow | null>(null);
  const [selectedDetailError, setSelectedDetailError] = useState<string | null>(null);
  const detailRequestRef = useRef(0);
  const [selectedTier, setSelectedTier] = useState<AuctionObservationTierFilter>("all");
  const [closedTab, setClosedTab] = useState<AuctionClosedTab>("review");
  const [tradeFilter, setTradeFilter] = useState<AuctionTradeFilter>("all");
  const [listScrollOffset, setListScrollOffset] = useState(0);
  const pageRef = useRef<HTMLElement>(null);
  const activeScrollViewportRef = useRef<HTMLDivElement | null>(null);
  const [performanceRefreshKey, setPerformanceRefreshKey] = useState(0);
  const viewMode: AuctionViewMode = snapshot?.data.view_mode ?? "formal";
  const isClosedReview = viewMode === "review";
  const isTradeView = isClosedReview && closedTab === "trades";
  const isReviewList = isClosedReview && closedTab === "review";
  const isObservationView = viewMode === "observation"
    || viewMode === "preview"
    || (isClosedReview && closedTab === "observation");
  const setActiveScrollViewport = useCallback((viewport: HTMLDivElement | null) => {
    activeScrollViewportRef.current = viewport;
    setListScrollOffset(viewport?.scrollTop ?? 0);
  }, []);

  const allRows = useMemo(() => {
    const runtimeRows = snapshot?.data as Partial<AuctionRankingPayload["data"]> | undefined;
    const mode = runtimeRows?.view_mode ?? "formal";
    if (mode === "review") {
      if (closedTab === "review") {
        return toReviewRows(Array.isArray(runtimeRows?.review_rows) ? runtimeRows.review_rows : []);
      }
      if (closedTab === "observation") {
        return toObservationRows(
          Array.isArray(runtimeRows?.observation_rows) ? runtimeRows.observation_rows : [],
          "observation",
        );
      }
      return [];
    }
    if (mode === "formal") {
      return toTableRows(Array.isArray(runtimeRows?.rows) ? runtimeRows.rows : []);
    }
    return toObservationRows(
      Array.isArray(runtimeRows?.observation_rows) ? runtimeRows.observation_rows : [],
      mode,
    );
  }, [closedTab, snapshot?.data]);

  const detailRows = useMemo(() => {
    const runtimeRows = snapshot?.data as Partial<AuctionRankingPayload["data"]> | undefined;
    return [
      ...toTableRows(Array.isArray(runtimeRows?.rows) ? runtimeRows.rows : []),
      ...toReviewRows(Array.isArray(runtimeRows?.review_rows) ? runtimeRows.review_rows : []),
    ];
  }, [snapshot?.data]);

  useEffect(() => {
    setSelectedCode(null);
    setSelectedSignalId(null);
    setDetachedSelected(null);
    setSelectedDetailError(null);
    setListScrollOffset(0);
  }, [closedTab, viewMode]);

  useEffect(() => {
    const page = pageRef.current;
    if (!page) return undefined;

    type GestureMode = "pending" | "vertical" | "horizontal";
    let gesture: {
      identifier: number;
      startX: number;
      startY: number;
      lastY: number;
      mode: GestureMode;
    } | null = null;

    const findTouch = (touches: TouchList, identifier: number): Touch | null => {
      for (let index = 0; index < touches.length; index += 1) {
        const touch = touches.item(index);
        if (touch?.identifier === identifier) return touch;
      }
      return null;
    };
    const handleTouchStart = (event: TouchEvent) => {
      const viewport = activeScrollViewportRef.current;
      const target = event.target;
      if (
        event.touches.length !== 1
        || !viewport
        || (target instanceof Node && viewport.contains(target))
      ) {
        gesture = null;
        return;
      }
      const touch = event.touches.item(0);
      if (!touch) return;
      gesture = {
        identifier: touch.identifier,
        startX: touch.clientX,
        startY: touch.clientY,
        lastY: touch.clientY,
        mode: "pending",
      };
    };
    const handleTouchMove = (event: TouchEvent) => {
      if (!gesture || event.touches.length !== 1) return;
      const viewport = activeScrollViewportRef.current;
      const touch = findTouch(event.touches, gesture.identifier);
      if (!viewport || !touch) return;

      if (gesture.mode === "pending") {
        const deltaX = Math.abs(touch.clientX - gesture.startX);
        const deltaY = Math.abs(touch.clientY - gesture.startY);
        if (Math.max(deltaX, deltaY) < 8) return;
        gesture.mode = deltaY > deltaX ? "vertical" : "horizontal";
      }
      if (gesture.mode !== "vertical") return;

      const deltaY = gesture.lastY - touch.clientY;
      gesture.lastY = touch.clientY;
      const maxScroll = Math.max(0, viewport.scrollHeight - viewport.clientHeight);
      viewport.scrollTop = Math.min(maxScroll, Math.max(0, viewport.scrollTop + deltaY));
      setListScrollOffset(viewport.scrollTop);
      viewport.dispatchEvent(new Event("scroll"));
      if (event.cancelable) event.preventDefault();
    };
    const resetGesture = () => { gesture = null; };

    page.addEventListener("touchstart", handleTouchStart, { passive: true });
    page.addEventListener("touchmove", handleTouchMove, { passive: false });
    page.addEventListener("touchend", resetGesture, { passive: true });
    page.addEventListener("touchcancel", resetGesture, { passive: true });
    return () => {
      page.removeEventListener("touchstart", handleTouchStart);
      page.removeEventListener("touchmove", handleTouchMove);
      page.removeEventListener("touchend", resetGesture);
      page.removeEventListener("touchcancel", resetGesture);
    };
  }, []);

  const rows = useMemo(() => {
    const term = filters.query.trim().toLowerCase();
    return allRows.filter((row) => (
      (!term || row.code.includes(term) || row.name.toLowerCase().includes(term))
      && (row.kind !== "formal" || filters.formalState === "all" || row.signal.formal_state === filters.formalState)
      && (row.kind !== "formal" || filters.executionState === "all" || row.execution_state === filters.executionState)
      && (filters.sector === "all" || row.sector === filters.sector)
      && (filters.risk === "all" || (row.kind === "formal" ? row.signal.risk_gate : row.observation.risk_gate) === filters.risk)
      && (
        filters.streak === "all"
        || (filters.streak === "first" && row.streak === 1)
        || (filters.streak === "second" && row.streak === 2)
        || (filters.streak === "high" && (row.streak ?? 0) >= 3)
      )
    ));
  }, [allRows, filters]);
  const visibleRows = useMemo(
    () => isObservationView
      ? rows.filter((row) => (
          row.kind !== "formal"
          && (selectedTier === "all" || row.observation.tier === selectedTier)
        ))
      : rows,
    [isObservationView, rows, selectedTier],
  );
  const visibleTrades = useMemo(() => {
    const trades = Array.isArray(snapshot?.data.trade_rows) ? snapshot.data.trade_rows : [];
    return tradeFilter === "all" ? trades : trades.filter((trade) => trade.state === tradeFilter);
  }, [snapshot?.data.trade_rows, tradeFilter]);
  const sectors = useMemo(
    () => Array.from(new Set(allRows.map((row) => row.sector).filter((sector): sector is string => Boolean(sector)))).sort((left, right) => left.localeCompare(right, "zh-CN")),
    [allRows],
  );
  const selected = selectedCode
    ? detachedSelected?.code === selectedCode
      && (selectedSignalId === null || detachedSelected.signal.id === selectedSignalId)
      ? detachedSelected
      : allRows.find((row) => row.code === selectedCode && (
          selectedSignalId === null
          || (row.kind === "formal" && row.signal.id === selectedSignalId)
        ))
        ?? detailRows.find((row) => row.code === selectedCode && (
          selectedSignalId === null
          || (row.kind === "formal" && row.signal.id === selectedSignalId)
        ))
        ?? null
    : null;
  const handleCloseTradeDialog = useCallback(() => {
    setTradeDialog(null);
  }, []);

  const handleOpenTradeDetail = useCallback((trade: AuctionSimulatedTrade) => {
    setTradeDialog(null);
    setSelectedCode(trade.code);
    setSelectedSignalId(trade.signal_id);
    setDetachedSelected(null);
    setSelectedDetailError(null);
    const requestId = detailRequestRef.current + 1;
    detailRequestRef.current = requestId;
    void loadDetail(trade.code, undefined, trade.signal_id)
      .then((detail) => {
        if (detailRequestRef.current !== requestId) return;
        const latestExecution = detail.execution_events[detail.execution_events.length - 1];
        const [row] = toTableRows([{
          signal: detail.signal,
          execution_state: latestExecution?.state ?? null,
          execution_reason: latestExecution?.reason ?? null,
          quote: null,
          trade: detail.simulated_trade ?? trade,
        }]);
        setDetachedSelected(row ?? null);
      })
      .catch((caught) => {
        if (detailRequestRef.current !== requestId) return;
        setSelectedDetailError(
          caught instanceof Error ? caught.message : "持仓股票详情暂时不可用，请稍后重试。",
        );
      });
  }, [detailRows, loadDetail]);

  const handleCloseDetail = useCallback(() => {
    detailRequestRef.current += 1;
    setSelectedCode(null);
    setSelectedSignalId(null);
    setDetachedSelected(null);
    setSelectedDetailError(null);
  }, []);

  const columns = useMemo<RankingColumn<AuctionDisplayRow>[]>(() => {
    const rankWidth = isObservationView ? 88 : 62;
    const stockColumn = {
      id: "stock",
      label: "股票",
      width: 190,
      stickyLeft: rankWidth,
      render: (row: AuctionDisplayRow) => {
        const riskGate = row.kind === "formal" ? row.signal.risk_gate : row.observation.risk_gate;
        return (
          <StockIdentity name={row.name} code={`${row.exchange} · ${row.code}`} action={<WatchButton stock={{ code: row.code, exchange: row.exchange, name: row.name, score: row.score, confidence: null, risk_gate: riskGate, sector: row.sector, dimension_scores: {}, quote: row.quoteForDisplay }} source="radar" />} />
        );
      },
    } satisfies RankingColumn<AuctionDisplayRow>;
    const leadingColumn = {
      id: "rank",
      label: viewMode === "preview" ? "预览排序" : isObservationView ? "观察排序" : isReviewList ? "复盘排序" : "排名",
      width: rankWidth,
      stickyLeft: 0,
      sortValue: (row: AuctionDisplayRow) => row.rank,
      render: (row: AuctionDisplayRow) => <div className="rank-cell"><strong>{row.rank}</strong></div>,
    } satisfies RankingColumn<AuctionDisplayRow>;
    if (isReviewList) {
      return [
        leadingColumn,
        stockColumn,
        { id: "score", label: "打板机会分", width: 112, align: "right" as const, sortValue: (row: AuctionDisplayRow) => row.score, render: (row: AuctionDisplayRow) => <strong className="score-value">{row.score.toFixed(2)}</strong> },
        { id: "current_change", label: "收盘涨跌", width: 112, align: "right" as const, sortValue: (row: AuctionDisplayRow) => row.quoteForDisplay.pct, render: (row: AuctionDisplayRow) => <strong className={movementClass(row.quoteForDisplay.pct)}>{formatPct(row.quoteForDisplay.pct)}</strong> },
        { id: "trade_state", label: "模拟状态", width: 112, sortValue: (row: AuctionDisplayRow) => row.kind === "formal" ? row.trade?.state : null, render: (row: AuctionDisplayRow) => <AuctionTradeStatus trade={row.kind === "formal" ? row.trade : null} /> },
        { id: "trade_result", label: "买入 / 收益", width: 142, sortValue: (row: AuctionDisplayRow) => row.kind === "formal" && row.trade ? tradeDisplayReturn(row.trade) : null, render: (row: AuctionDisplayRow) => row.kind === "formal" && row.trade ? <span className={`auction-trade-result ${movementClass(tradeDisplayReturn(row.trade))}`}>{formatNumber(row.trade.entry_price)} / {formatPct(tradeDisplayReturn(row.trade))}</span> : "--" },
        { id: "risk", label: "风险提示", width: 104, sortValue: (row: AuctionDisplayRow) => row.kind === "formal" ? row.signal.risk_gate : null, render: (row: AuctionDisplayRow) => row.kind === "formal" ? <span className="auction-risk" data-risk={row.signal.risk_gate}>{auctionRiskLabels[row.signal.risk_gate]}</span> : "--" },
      ] satisfies RankingColumn<AuctionDisplayRow>[];
    }
    if (isObservationView) {
      return [
        leadingColumn,
        stockColumn,
        { id: "score", label: "观察评分", width: 112, align: "right" as const, sortValue: (row: AuctionDisplayRow) => row.score, render: (row: AuctionDisplayRow) => <strong className="score-value">{row.score.toFixed(2)}</strong> },
        ...(viewMode === "preview" ? [
          { id: "quote", label: "当前报价", width: 112, align: "right" as const, sortValue: (row: AuctionDisplayRow) => row.quoteForDisplay.price, render: (row: AuctionDisplayRow) => formatNumber(row.quoteForDisplay.price) },
          { id: "quote_change", label: "预览涨跌", width: 112, align: "right" as const, sortValue: (row: AuctionDisplayRow) => row.quoteForDisplay.pct, render: (row: AuctionDisplayRow) => <strong className={movementClass(row.quoteForDisplay.pct)}>{formatPct(row.quoteForDisplay.pct)}</strong> },
        ] : [
          { id: "current_change", label: "当前涨跌", width: 112, align: "right" as const, sortValue: (row: AuctionDisplayRow) => row.quoteForDisplay.pct, render: (row: AuctionDisplayRow) => <strong className={movementClass(row.quoteForDisplay.pct)}>{formatPct(row.quoteForDisplay.pct)}</strong> },
          { id: "pattern", label: "昨日板型", width: 154, sortValue: (row: AuctionDisplayRow) => row.previousPattern, render: (row: AuctionDisplayRow) => <span className="text-ellipsis" title={row.previousPattern}>{row.previousPattern}</span> },
        ]),
        ...(viewMode === "preview" ? [
          { id: "pattern", label: "昨日板型", width: 154, sortValue: (row: AuctionDisplayRow) => row.previousPattern, render: (row: AuctionDisplayRow) => <span className="text-ellipsis" title={row.previousPattern}>{row.previousPattern}</span> },
        ] : []),
        { id: "risk", label: "风险提示", width: 104, sortValue: (row: AuctionDisplayRow) => row.kind === "formal" ? row.signal.risk_gate : row.observation.risk_gate, render: (row: AuctionDisplayRow) => { const gate = row.kind === "formal" ? row.signal.risk_gate : row.observation.risk_gate; return <span className="auction-risk" data-risk={gate}>{auctionRiskLabels[gate]}</span>; } },
      ] satisfies RankingColumn<AuctionDisplayRow>[];
    }
    return [
      leadingColumn,
      stockColumn,
      { id: "score", label: "打板机会分", width: 112, align: "right" as const, sortValue: (row: AuctionDisplayRow) => row.score, render: (row: AuctionDisplayRow) => <strong className="score-value">{row.score.toFixed(2)}</strong> },
      { id: "current_change", label: "当前涨跌", width: 112, align: "right" as const, sortValue: (row: AuctionDisplayRow) => row.quoteForDisplay.pct, render: (row: AuctionDisplayRow) => <strong className={movementClass(row.quoteForDisplay.pct)}>{formatPct(row.quoteForDisplay.pct)}</strong> },
      { id: "auction_amount", label: "竞价金额", width: 112, align: "right" as const, sortValue: (row: AuctionDisplayRow) => row.kind === "formal" ? row.auctionAmount : null, render: (row: AuctionDisplayRow) => compactAmount(row.kind === "formal" ? row.auctionAmount : null) },
      { id: "action", label: "操作信号", width: 132, sortValue: (row: AuctionDisplayRow) => row.kind === "formal" ? row.signal.formal_state : null, render: (row: AuctionDisplayRow) => row.kind === "formal" ? <AuctionActionStatus row={row} phase={snapshot?.data.phase ?? "closed"} /> : "--" },
      { id: "sector_strength", label: "板块强度", width: 108, align: "right" as const, sortValue: (row: AuctionDisplayRow) => row.kind === "formal" ? row.signal.breakdown.sector_strength : null, render: (row: AuctionDisplayRow) => row.kind === "formal" ? row.signal.breakdown.sector_strength?.toFixed(1) ?? "--" : "--" },
      { id: "pattern", label: "昨日形态 / 风险", width: 180, sortValue: (row: AuctionDisplayRow) => row.previousPattern, render: (row: AuctionDisplayRow) => <span className="text-ellipsis" title={row.previousPattern}>{row.previousPattern}</span> },
      { id: "risk", label: "风险状态", width: 104, sortValue: (row: AuctionDisplayRow) => row.kind === "formal" ? row.signal.risk_gate : null, render: (row: AuctionDisplayRow) => row.kind === "formal" ? <span className="auction-risk" data-risk={row.signal.risk_gate}>{auctionRiskLabels[row.signal.risk_gate]}</span> : "--" },
    ] satisfies RankingColumn<AuctionDisplayRow>[];
  }, [isObservationView, isReviewList, snapshot?.data.phase, viewMode]);
  const sortOptions = useMemo(
    () => columns.filter((column) => column.sortValue).map((column) => ({ id: column.id, label: column.label })),
    [columns],
  );

  const handleRefresh = async () => {
    const result = await refreshSnapshot();
    if (result !== null) setPerformanceRefreshKey((current) => current + 1);
  };

  const meta = toAuctionMarketMeta(snapshot);
  const selectedDecision = selected
    ? selected.kind === "formal"
      ? auctionDecisionSnapshot(selected)
      : auctionObservationDecisionSnapshot(selected)
    : null;
  const stageCopy = viewMode === "observation"
    ? { eyebrow: "闭市筛选 · 次交易日观察", heading: "次日观察", notice: "观察池，不是买入信号" }
    : viewMode === "preview"
      ? { eyebrow: "09:15-09:24:59 · 盘前报价参考", heading: "竞价预览", notice: "预览排序仅供观察，未形成正式买入信号" }
      : viewMode === "review"
        ? { eyebrow: `策略模拟复盘 · ${snapshot?.data.review_trade_date ?? "最近交易日"}`, heading: "收盘复盘", notice: null }
      : { eyebrow: "Level-1 决策 · 高风险轻仓 · 09:25 正式冻结", heading: "竞价打板", notice: null };
  const observationRowsForCounts = Array.isArray(snapshot?.data.observation_rows) ? snapshot.data.observation_rows : [];
  const tradeRowsForCounts = Array.isArray(snapshot?.data.trade_rows) ? snapshot.data.trade_rows : [];
  const reviewRowsForCounts = Array.isArray(snapshot?.data.review_rows) ? snapshot.data.review_rows : [];
  const selectedTradeForDetail = selectedCode
    ? [...(tradeDialog?.trades ?? []), ...tradeRowsForCounts].find((trade) => (
        selectedSignalId ? trade.signal_id === selectedSignalId : trade.code === selectedCode
      )) ?? null
    : null;
  const mobileLayout = isReviewList
    ? reviewAuctionMobileLayout
    : isClosedReview && closedTab === "observation"
      ? reviewObservationMobileLayout
      : viewMode === "observation"
        ? closedObservationMobileLayout
    : viewMode === "preview"
      ? previewObservationMobileLayout
      : formalAuctionMobileLayout;
  const staleFromPhase = snapshot?.data.stale_from_phase;
  const degradedMessage = staleFromPhase
    ? [
        `旧快照来自${auctionPhaseLabels[staleFromPhase]}阶段，请结合数据时间判断时效`,
        error,
      ].filter(Boolean).join("；")
    : error ?? "部分竞价来源暂不可用，当前展示最近有效快照。";
  return (
    <>
      <MarketStatusBar
        meta={meta}
        dataMode={snapshot && isLiveAuctionPhase(snapshot.phase) ? "live" : "previous_close"}
        refreshing={refreshing}
        onRefresh={() => void handleRefresh()}
        onOpenSettings={onOpenSettings}
      />
      <main ref={pageRef} className="workspace-content ranking-page auction-page" data-list-scrolled={listScrollOffset > 8}>
        {modeTabs}
        <header className="ranking-heading auction-heading">
          <div><p>{stageCopy.eyebrow}</p><h1>{stageCopy.heading}</h1>{stageCopy.notice ? <span className="auction-stage-notice">{stageCopy.notice}</span> : null}</div>
          <dl className="ranking-stats">
            <div><dt>当前阶段</dt><dd>{snapshot ? auctionPhaseLabels[snapshot.phase] : "连接中"}</dd></div>
            <div><dt>刷新档位</dt><dd>{pollingTierLabel(snapshot)}</dd></div>
            {isClosedReview ? <>
              <div><dt>复盘信号</dt><dd>{reviewRowsForCounts.length}</dd></div>
            </> : isObservationView ? <>
              <div><dt>次日候选</dt><dd>{observationRowsForCounts.length}</dd></div>
            </> : <>
              <div><dt>正式触发</dt><dd>{allRows.filter((row) => row.kind === "formal" && row.signal.formal_state === "triggered").length}</dd></div>
              <div><dt>当前展示</dt><dd>{visibleRows.length}</dd></div>
            </>}
          </dl>
        </header>

        {isClosedReview ? (
          <div className="drawer-tabs auction-closed-tabs" role="tablist" aria-label="收盘策略视图">
            <button type="button" role="tab" aria-selected={closedTab === "review"} onClick={() => setClosedTab("review")}>今日复盘</button>
            <button type="button" role="tab" aria-selected={closedTab === "observation"} onClick={() => setClosedTab("observation")}>次日观察</button>
            <button type="button" role="tab" aria-selected={closedTab === "trades"} onClick={() => setClosedTab("trades")}>交易记录</button>
          </div>
        ) : null}

        <AuctionPerformance
          loadPerformance={loadPerformance}
          refreshKey={performanceRefreshKey}
          onOpenHoldings={(trades) => {
            setTradeDialog({ kind: "holdings", trades });
          }}
          onOpenSold={(trades) => {
            setTradeDialog({ kind: "sold", trades });
          }}
        />

        {snapshot?.degraded || error ? (
          <div className="auction-degraded" role="status"><ShieldAlert aria-hidden="true" size={16} /><span>{degradedMessage}</span></div>
        ) : null}

        {isObservationView ? (
          <div className="drawer-tabs auction-tier-tabs" role="tablist" aria-label="观察池层级">
            <button type="button" role="tab" aria-selected={selectedTier === "all"} onClick={() => setSelectedTier("all")}>全部</button>
            <button type="button" role="tab" aria-selected={selectedTier === "core"} onClick={() => setSelectedTier("core")}>重点</button>
            <button type="button" role="tab" aria-selected={selectedTier === "reserve"} onClick={() => setSelectedTier("reserve")}>观察</button>
          </div>
        ) : null}

        {isTradeView ? (
          <div className="auction-trade-filters" role="group" aria-label="交易记录筛选">
            {([
              ["all", "全部"],
              ["open", "持仓中"],
              ["exit_pending", "等待卖出"],
              ["closed", "已卖出"],
            ] as const).map(([value, label]) => <button type="button" key={value} data-active={tradeFilter === value} onClick={() => setTradeFilter(value)}>{label}</button>)}
          </div>
        ) : <AuctionFilterBar value={filters} sectors={sectors} sort={sort} sortOptions={sortOptions} showFormalFilters={!isObservationView} onChange={setFilters} onSortChange={setSort} />}

        {loading && !snapshot ? (
          <div className="ranking-loading" role="status"><Cat aria-hidden="true" size={28} /><span>正在读取竞价策略快照...</span></div>
        ) : !snapshot ? (
          <div className="ranking-error" role="alert"><TriangleAlert aria-hidden="true" size={20} /><div><h2>竞价策略暂不可用</h2><p>{error ?? "服务器尚未生成快照"}</p></div></div>
        ) : isTradeView ? (
          visibleTrades.length
            ? <AuctionTradeHistory
                trades={visibleTrades}
                onOpen={handleOpenTradeDetail}
                onScrollOffsetChange={setListScrollOffset}
                onViewportChange={setActiveScrollViewport}
              />
            : <div className="ranking-empty">当前筛选下暂无模拟交易记录</div>
        ) : visibleRows.length ? (
          <RankingTable
            rows={visibleRows}
            columns={columns}
            sort={sort}
            onSortChange={setSort}
            onSelect={(row) => {
              setDetachedSelected(null);
              setSelectedDetailError(null);
              setSelectedCode(row.code);
              setSelectedSignalId(row.kind === "formal" ? row.signal.id : null);
            }}
            selectedCode={selectedCode}
            emptyMessage={isObservationView ? "当前层级暂无观察候选" : "当前条件下暂无竞价候选"}
            mobileLayout={mobileLayout}
            hideMobileSortControls
            onScrollOffsetChange={setListScrollOffset}
            onViewportChange={setActiveScrollViewport}
          />
        ) : (
          <div className="ranking-empty">{viewMode === "preview" ? "当前层级暂无竞价预览候选" : isObservationView ? "当前层级暂无次日观察候选" : isReviewList ? "当前交易日暂无正式复盘信号" : "当前阶段暂无满足条件的竞价候选"}</div>
        )}
      </main>
      {tradeDialog ? (
        <AuctionTradeDialog
          trades={tradeDialog.trades}
          kind={tradeDialog.kind}
          onClose={handleCloseTradeDialog}
          onOpen={handleOpenTradeDetail}
        />
      ) : null}
      <StockDrawer
        row={selectedDecision}
        pending={selectedCode && !selected && selectedTradeForDetail ? {
          code: selectedTradeForDetail.code,
          exchange: selectedTradeForDetail.exchange,
          name: selectedTradeForDetail.name,
          error: selectedDetailError,
          onRetry: () => handleOpenTradeDetail(selectedTradeForDetail),
        } : null}
        liveQuote={selected?.quoteForDisplay}
        loadKline={loadKline}
        onClose={handleCloseDetail}
        strategyContext={selected ? {
          tabLabel: selected.kind === "formal" ? "竞价" : "观察",
          hideScoreTab: true,
          summary: (
            <div className="drawer-summary-strip auction-summary-strip">
              <div><span>{selected.kind === "formal" ? "打板机会分" : "观察评分"}</span><strong>{selected.score.toFixed(2)}</strong></div>
              {selected.kind === "formal" ? <>
                <div><span>09:25 信号</span><strong><AuctionStatus state={selected.signal.formal_state} /></strong></div>
                <div><span>当前执行</span><strong><ExecutionStatus state={selected.execution_state} phase={snapshot?.data.phase ?? "closed"} /></strong></div>
                <div><span>风险</span><strong>{auctionRiskLabels[selected.signal.risk_gate]}</strong></div>
              </> : <>
                <div><span>池位</span><strong>{selected.observation.tier === "core" ? "重点关注" : "持续观察"}</strong></div>
                <div><span>风险</span><strong>{auctionRiskLabels[selected.observation.risk_gate]}</strong></div>
                <div><span>{selected.kind === "preview" ? "当前报价" : "观察状态"}</span><strong>{selected.kind === "preview" ? formatNumber(selected.quoteForDisplay.price) : "不是买入信号"}</strong></div>
              </>}
            </div>
          ),
          panel: selected.kind === "formal"
            ? <AuctionSignalPanel row={selected} loadDetail={loadDetail} loadPerformance={loadPerformance} />
            : <AuctionObservationPanel row={selected} loadDetail={loadObservationDetail} />,
        } : undefined}
      />
    </>
  );
}
