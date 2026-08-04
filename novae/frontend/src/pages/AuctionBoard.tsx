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
  type ReactNode,
} from "react";

import { AuctionPerformance } from "../components/auction/AuctionPerformance";
import { MarketStatusBar } from "../components/market/MarketStatusBar";
import type { MobileRankingLayout } from "../components/ranking/MobileRankingList";
import { RankingTable, type RankingColumn, type RankingSort } from "../components/ranking/RankingTable";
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
  type AuctionObservation,
  type AuctionObservationDetailLoader,
  type AuctionObservationDetailPayload,
  type AuctionObservationTier,
  type AuctionObservationRow,
  type AuctionMarketPhase,
  type AuctionPerformanceLoader,
  type AuctionRankingPayload,
  type AuctionRefreshLoader,
  type AuctionRow,
  type AuctionViewMode,
  type DataMeta,
  type DecisionSnapshot,
  type KlineLoader,
  type MarketQuote,
  type RiskGate,
} from "../lib/api";
import { formatNumber, formatPct, movementClass } from "../lib/format";

const formalStateLabels: Record<AuctionFormalState, string> = {
  triggered: "正式触发",
  confirm_open: "等待开盘确认",
  weak: "强度不足",
  blocked: "风险回避",
  untradeable: "当前不可成交",
  incomplete: "数据待完整",
};

const executionStateLabels: Record<AuctionExecutionState, string> = {
  allow: "执行条件已确认",
  wait: "等待确认",
  cancel: "取消参与",
  untradeable: "当前不可成交",
};

const auctionPhaseLabels: Record<AuctionMarketPhase, string> = {
  auction_preview: "竞价预览",
  auction_final: "正式信号",
  open_execution: "开盘确认",
  intraday: "盘中跟踪",
  closed: "非执行窗口",
};

const auctionRiskLabels: Record<RiskGate, string> = {
  passed: "已通过",
  caution: "需谨慎",
  blocked: "已阻断",
};

interface AuctionCandidateInput {
  industry?: string | null;
  previous_limit_days?: number | null;
  board_stat?: string | null;
  reason?: string | null;
}

interface AuctionTableRow extends AuctionRow {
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
}

interface AuctionObservationTableRow {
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
  observation: AuctionObservation;
}

type AuctionDisplayRow = AuctionTableRow | AuctionObservationTableRow;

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

function toTableRows(rows: AuctionRow[]): AuctionTableRow[] {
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
      previousPattern: candidate.board_stat ?? candidate.reason ?? "待补充",
    };
  });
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

function toObservationRows(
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
      previousPattern: candidate.board_stat ?? candidate.reason ?? "待补充",
      observation: row.observation,
    };
  });
}

function toMarketMeta(snapshot: AuctionRankingPayload | null): DataMeta | null {
  if (!snapshot) return null;
  const data = snapshot.data as Partial<AuctionRankingPayload["data"]>;
  const rows = Array.isArray(data.rows) ? data.rows : [];
  const warnings = Array.isArray(data.warnings) ? data.warnings : [];
  const firstSignal = rows[0]?.signal;
  const phase = snapshot.phase;
  const asOf = snapshot.updated_at ?? firstSignal?.created_at;
  if (!asOf) return null;
  return {
    source: "NOVAE竞价策略",
    as_of: asOf,
    trade_date: firstSignal?.trade_date ?? "--",
    market_phase: phase === "auction_preview" || phase === "auction_final"
      ? "pre_market"
      : phase === "open_execution" || phase === "intraday"
        ? "intraday"
        : "after_close",
    cache_state: snapshot.degraded ? "stale" : "fresh",
    warnings,
  };
}

function pollingDelay(snapshot: AuctionRankingPayload | null): number {
  const recommendation = snapshot?.recommended_poll_ms;
  return typeof recommendation === "number" && Number.isFinite(recommendation) && recommendation > 0
    ? recommendation
    : 1_000;
}

function pollingTierLabel(snapshot: AuctionRankingPayload | null): string {
  if (!snapshot) return "--";
  const milliseconds = pollingDelay(snapshot);
  return milliseconds < 60_000
    ? `${Math.round(milliseconds / 1_000)} 秒`
    : `${Math.round(milliseconds / 60_000)} 分钟`;
}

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
  return <span className="auction-state" data-state={state}>{formalStateLabels[state]}</span>;
}

function ExecutionStatus({ state }: { state: AuctionExecutionState | null }) {
  return (
    <span className="auction-execution" data-state={state ?? "pending"}>
      {state ? executionStateLabels[state] : "等待开盘"}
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

  useEffect(() => {
    const controller = new AbortController();
    setDetail(null);
    setError(null);
    void loadDetail(row.code, { signal: controller.signal })
      .then((result) => !controller.signal.aborted && setDetail(result))
      .catch((caught) => {
        if (!controller.signal.aborted) {
          setError(caught instanceof Error ? caught.message : "竞价详情暂不可用");
        }
      });
    return () => controller.abort();
  }, [loadDetail, row.code, row.execution_state, row.signal.id]);

  const breakdown = detail?.signal.breakdown ?? row.signal.breakdown;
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
          </section>
          <p className="auction-execution-reason">{row.execution_reason ?? "当前阶段尚未形成开盘执行判断。"}</p>
          {error ? <div className="drawer-error" role="alert"><TriangleAlert aria-hidden="true" size={18} /><span>{error}</span></div> : null}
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
                <div><dt>T+3</dt><dd className={movementClass(detail.outcome.return_3d)}>{formatPct(detail.outcome.return_3d)}</dd></div>
                <div><dt>T+5</dt><dd className={movementClass(detail.outcome.return_5d)}>{formatPct(detail.outcome.return_5d)}</dd></div>
                <div><dt>最大有利波动</dt><dd>{formatPct(detail.outcome.max_favorable_1d)}</dd></div>
                <div><dt>最大不利波动</dt><dd>{formatPct(detail.outcome.max_adverse_1d)}</dd></div>
              </dl>
              {detail.outcome.exclusion_reason ? <p>{detail.outcome.exclusion_reason}</p> : null}
            </section>
          ) : null}
          <AuctionPerformance loadPerformance={loadPerformance} />
    </div>
  );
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
        <div><span>观察层级</span><strong>{observation.tier === "core" ? "核心池" : "储备池"}</strong></div>
        <div><span>数据覆盖</span><strong>{observation.breakdown.coverage_pct.toFixed(0)}%</strong></div>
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
    : row.execution_state === "wait" || row.execution_state === null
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

const formalAuctionMobileLayout: MobileRankingLayout<AuctionTableRow> = {
  primaryColumnIds: ["score", "auction_change", "execution"],
  secondaryColumnIds: ["sector", "streak", "pattern"],
  variant: "auction",
  mobileLabels: { score: "打板分" },
};

const observationAuctionMobileLayout: MobileRankingLayout<AuctionObservationTableRow> = {
  primaryColumnIds: ["score", "quote", "risk"],
  secondaryColumnIds: ["sector", "streak", "pattern"],
  variant: "auction",
  mobileLabels: { score: "打板分" },
};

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

export function AuctionBoardPage({
  modeTabs,
  loadAuction = getAuctionRanking,
  loadPerformance = getAuctionPerformance,
  loadDetail = getAuctionDetail,
  loadObservationDetail = getAuctionObservationDetail,
  loadKline,
  onOpenSettings,
}: AuctionBoardPageProps) {
  const [snapshot, setSnapshot] = useState<AuctionRankingPayload | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [filters, setFilters] = useState<AuctionFilters>(DEFAULT_AUCTION_FILTERS);
  const [sort, setSort] = useState<RankingSort | null>({ columnId: "score", direction: "desc" });
  const [selectedCode, setSelectedCode] = useState<string | null>(null);
  const [selectedTier, setSelectedTier] = useState<AuctionObservationTier>("core");
  const [performanceRefreshKey, setPerformanceRefreshKey] = useState(0);
  const snapshotRef = useRef<AuctionRankingPayload | null>(null);
  const requestSequenceRef = useRef(0);
  const refreshingRef = useRef(false);

  const readSnapshot = useCallback(async (signal?: AbortSignal) => {
    const requestSequence = ++requestSequenceRef.current;
    const result = await loadAuction({ signal });
    if (requestSequence !== requestSequenceRef.current) return null;
    snapshotRef.current = result;
    setSnapshot(result);
    setError(result.last_error);
    return result;
  }, [loadAuction]);

  useEffect(() => {
    let disposed = false;
    let timer: number | undefined;
    let controller: AbortController | null = null;
    const schedule = (delay: number) => {
      window.clearTimeout(timer);
      timer = window.setTimeout(() => void poll(), delay);
    };
    const poll = async () => {
      if (disposed) return;
      if (document.visibilityState !== "visible") {
        return;
      }
      if (refreshingRef.current) {
        schedule(pollingDelay(snapshotRef.current));
        return;
      }
      controller?.abort();
      controller = new AbortController();
      try {
        const result = await readSnapshot(controller.signal);
        if (!disposed) {
          schedule(pollingDelay(result ?? snapshotRef.current));
        }
      } catch (caught) {
        if (controller.signal.aborted || disposed) return;
        setError(caught instanceof Error ? caught.message : "竞价策略请求失败");
        schedule(pollingDelay(snapshotRef.current));
      } finally {
        if (!disposed) setLoading(false);
      }
    };
    const handleVisibility = () => {
      if (document.visibilityState === "visible") {
        window.clearTimeout(timer);
        void poll();
      }
    };
    void poll();
    document.addEventListener("visibilitychange", handleVisibility);
    return () => {
      disposed = true;
      window.clearTimeout(timer);
      controller?.abort();
      document.removeEventListener("visibilitychange", handleVisibility);
    };
  }, [readSnapshot]);

  const allRows = useMemo(() => {
    const runtimeRows = snapshot?.data as Partial<AuctionRankingPayload["data"]> | undefined;
    const mode = runtimeRows?.view_mode ?? "formal";
    if (mode === "formal") {
      return toTableRows(Array.isArray(runtimeRows?.rows) ? runtimeRows.rows : []);
    }
    return toObservationRows(
      Array.isArray(runtimeRows?.observation_rows) ? runtimeRows.observation_rows : [],
      mode,
    );
  }, [snapshot?.data]);
  const viewMode: AuctionViewMode = snapshot?.data.view_mode ?? "formal";
  const isObservationView = viewMode === "observation" || viewMode === "preview";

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
      ? rows.filter((row) => row.kind !== "formal" && row.observation.tier === selectedTier)
      : rows,
    [isObservationView, rows, selectedTier],
  );
  const sectors = useMemo(
    () => Array.from(new Set(allRows.map((row) => row.sector).filter((sector): sector is string => Boolean(sector)))).sort((left, right) => left.localeCompare(right, "zh-CN")),
    [allRows],
  );
  const selected = selectedCode
    ? allRows.find((row) => row.code === selectedCode) ?? null
    : null;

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
          <div className="stock-cell"><div className="stock-name-line has-inline-code"><strong>{row.name}</strong><span className="stock-code-inline">{row.exchange} · {row.code}</span><WatchButton stock={{ code: row.code, exchange: row.exchange, name: row.name, score: row.score, confidence: null, risk_gate: riskGate, sector: row.sector, dimension_scores: {}, quote: row.quoteForDisplay }} source="radar" /></div></div>
        );
      },
    } satisfies RankingColumn<AuctionDisplayRow>;
    const leadingColumn = {
      id: "rank",
      label: viewMode === "preview" ? "预览排序" : viewMode === "observation" ? "观察排序" : "排名",
      width: rankWidth,
      stickyLeft: 0,
      sortValue: (row: AuctionDisplayRow) => row.rank,
      render: (row: AuctionDisplayRow) => <div className="rank-cell"><strong>{row.rank}</strong></div>,
    } satisfies RankingColumn<AuctionDisplayRow>;
    if (isObservationView) {
      return [
        leadingColumn,
        stockColumn,
        { id: "score", label: "观察评分", width: 112, align: "right" as const, sortValue: (row: AuctionDisplayRow) => row.score, render: (row: AuctionDisplayRow) => <strong className="score-value">{row.score.toFixed(2)}</strong> },
        ...(viewMode === "preview" ? [
          { id: "quote", label: "当前报价", width: 112, align: "right" as const, sortValue: (row: AuctionDisplayRow) => row.quoteForDisplay.price, render: (row: AuctionDisplayRow) => formatNumber(row.quoteForDisplay.price) },
          { id: "quote_change", label: "预览涨跌", width: 112, align: "right" as const, sortValue: (row: AuctionDisplayRow) => row.quoteForDisplay.pct, render: (row: AuctionDisplayRow) => <strong className={movementClass(row.quoteForDisplay.pct)}>{formatPct(row.quoteForDisplay.pct)}</strong> },
        ] : []),
        { id: "streak", label: "连板", width: 88, align: "right" as const, sortValue: (row: AuctionDisplayRow) => row.streak, render: (row: AuctionDisplayRow) => row.streak == null ? "--" : `${row.streak}板` },
        { id: "sector", label: "题材", width: 128, sortValue: (row: AuctionDisplayRow) => row.sector, render: (row: AuctionDisplayRow) => row.sector ?? "待映射" },
        { id: "pattern", label: "昨日形态", width: 154, sortValue: (row: AuctionDisplayRow) => row.previousPattern, render: (row: AuctionDisplayRow) => <span className="text-ellipsis" title={row.previousPattern}>{row.previousPattern}</span> },
        { id: "risk", label: "风险提示", width: 104, sortValue: (row: AuctionDisplayRow) => row.kind === "formal" ? row.signal.risk_gate : row.observation.risk_gate, render: (row: AuctionDisplayRow) => { const gate = row.kind === "formal" ? row.signal.risk_gate : row.observation.risk_gate; return <span className="auction-risk" data-risk={gate}>{auctionRiskLabels[gate]}</span>; } },
      ] satisfies RankingColumn<AuctionDisplayRow>[];
    }
    return [
      leadingColumn,
      stockColumn,
      { id: "score", label: "打板机会分", width: 112, align: "right" as const, sortValue: (row: AuctionDisplayRow) => row.score, render: (row: AuctionDisplayRow) => <strong className="score-value">{row.score.toFixed(2)}</strong> },
      { id: "auction_change", label: "竞价涨幅", width: 112, align: "right" as const, sortValue: (row: AuctionDisplayRow) => row.kind === "formal" ? row.auctionChangePct : null, render: (row: AuctionDisplayRow) => <strong className={movementClass(row.kind === "formal" ? row.auctionChangePct : null)}>{formatPct(row.kind === "formal" ? row.auctionChangePct : null)}</strong> },
      { id: "auction_amount", label: "竞价金额", width: 112, align: "right" as const, sortValue: (row: AuctionDisplayRow) => row.kind === "formal" ? row.auctionAmount : null, render: (row: AuctionDisplayRow) => compactAmount(row.kind === "formal" ? row.auctionAmount : null) },
      { id: "formal", label: "正式信号", width: 132, sortValue: (row: AuctionDisplayRow) => row.kind === "formal" ? row.signal.formal_state : null, render: (row: AuctionDisplayRow) => row.kind === "formal" ? <AuctionStatus state={row.signal.formal_state} /> : "--" },
      { id: "execution", label: "当前执行", width: 142, sortValue: (row: AuctionDisplayRow) => row.kind === "formal" ? row.execution_state : null, render: (row: AuctionDisplayRow) => row.kind === "formal" ? <ExecutionStatus state={row.execution_state} /> : "--" },
      { id: "streak", label: "连板", width: 88, align: "right" as const, sortValue: (row: AuctionDisplayRow) => row.streak, render: (row: AuctionDisplayRow) => row.streak == null ? "--" : `${row.streak}板` },
      { id: "sector", label: "题材", width: 128, sortValue: (row: AuctionDisplayRow) => row.sector, render: (row: AuctionDisplayRow) => row.sector ?? "待映射" },
      { id: "sector_strength", label: "板块强度", width: 108, align: "right" as const, sortValue: (row: AuctionDisplayRow) => row.kind === "formal" ? row.signal.breakdown.sector_strength : null, render: (row: AuctionDisplayRow) => row.kind === "formal" ? row.signal.breakdown.sector_strength?.toFixed(1) ?? "--" : "--" },
      { id: "pattern", label: "昨日形态 / 风险", width: 180, sortValue: (row: AuctionDisplayRow) => row.previousPattern, render: (row: AuctionDisplayRow) => <span className="text-ellipsis" title={row.previousPattern}>{row.previousPattern}</span> },
      { id: "risk", label: "风险状态", width: 104, sortValue: (row: AuctionDisplayRow) => row.kind === "formal" ? row.signal.risk_gate : null, render: (row: AuctionDisplayRow) => row.kind === "formal" ? <span className="auction-risk" data-risk={row.signal.risk_gate}>{auctionRiskLabels[row.signal.risk_gate]}</span> : "--" },
    ] satisfies RankingColumn<AuctionDisplayRow>[];
  }, [isObservationView, viewMode]);
  const sortOptions = useMemo(
    () => columns.filter((column) => column.sortValue).map((column) => ({ id: column.id, label: column.label })),
    [columns],
  );

  const handleRefresh = async () => {
    refreshingRef.current = true;
    setRefreshing(true);
    try {
      const result = await readSnapshot();
      if (result === null) return;
      setPerformanceRefreshKey((current) => current + 1);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "竞价策略刷新失败");
    } finally {
      refreshingRef.current = false;
      setRefreshing(false);
      setLoading(false);
    }
  };

  const meta = toMarketMeta(snapshot);
  const selectedDecision = selected
    ? selected.kind === "formal"
      ? auctionDecisionSnapshot(selected)
      : auctionObservationDecisionSnapshot(selected)
    : null;
  const stageCopy = viewMode === "observation"
    ? { eyebrow: "闭市筛选 · 次交易日观察", heading: "次日观察", notice: "观察池，不是买入信号" }
    : viewMode === "preview"
      ? { eyebrow: "09:15-09:24:59 · 盘前报价参考", heading: "竞价预览", notice: "预览排序仅供观察，未形成正式买入信号" }
      : { eyebrow: "Level-1 决策 · 高风险轻仓 · 09:25 正式冻结", heading: "竞价打板", notice: null };
  const coreCount = allRows.filter((row) => row.kind !== "formal" && row.observation.tier === "core").length;
  const reserveCount = allRows.filter((row) => row.kind !== "formal" && row.observation.tier === "reserve").length;
  const mobileLayout = (isObservationView ? observationAuctionMobileLayout : formalAuctionMobileLayout) as MobileRankingLayout<AuctionDisplayRow>;
  return (
    <>
      <MarketStatusBar
        meta={meta}
        dataMode={snapshot && ["auction_preview", "auction_final", "open_execution", "intraday"].includes(snapshot.phase) ? "live" : "previous_close"}
        refreshing={refreshing}
        onRefresh={() => void handleRefresh()}
        onOpenSettings={onOpenSettings}
      />
      <main className="workspace-content ranking-page auction-page">
        {modeTabs}
        <header className="ranking-heading auction-heading">
          <div><p>{stageCopy.eyebrow}</p><h1>{stageCopy.heading}</h1>{stageCopy.notice ? <span className="auction-stage-notice">{stageCopy.notice}</span> : null}</div>
          <dl className="ranking-stats">
            <div><dt>当前阶段</dt><dd>{snapshot ? auctionPhaseLabels[snapshot.phase] : "连接中"}</dd></div>
            <div><dt>刷新档位</dt><dd>{pollingTierLabel(snapshot)}</dd></div>
            {isObservationView ? <>
              <div><dt>核心池</dt><dd>{coreCount}</dd></div>
              <div><dt>储备池</dt><dd>{reserveCount}</dd></div>
            </> : <>
              <div><dt>正式触发</dt><dd>{allRows.filter((row) => row.kind === "formal" && row.signal.formal_state === "triggered").length}</dd></div>
              <div><dt>当前展示</dt><dd>{visibleRows.length}</dd></div>
            </>}
          </dl>
        </header>

        {!isObservationView ? <AuctionPerformance loadPerformance={loadPerformance} refreshKey={performanceRefreshKey} /> : null}

        {snapshot?.degraded || error ? (
          <div className="auction-degraded" role="status"><ShieldAlert aria-hidden="true" size={16} /><span>{error ?? "部分竞价来源暂不可用，当前展示最近有效快照。"}</span></div>
        ) : null}

        {isObservationView ? (
          <div className="auction-tier-tabs" role="tablist" aria-label="观察池层级">
            <button type="button" role="tab" aria-selected={selectedTier === "core"} onClick={() => setSelectedTier("core")}>核心池</button>
            <button type="button" role="tab" aria-selected={selectedTier === "reserve"} onClick={() => setSelectedTier("reserve")}>储备池</button>
          </div>
        ) : null}

        <AuctionFilterBar value={filters} sectors={sectors} sort={sort} sortOptions={sortOptions} showFormalFilters={!isObservationView} onChange={setFilters} onSortChange={setSort} />

        {loading && !snapshot ? (
          <div className="ranking-loading" role="status"><Cat aria-hidden="true" size={28} /><span>正在读取竞价策略快照...</span></div>
        ) : !snapshot ? (
          <div className="ranking-error" role="alert"><TriangleAlert aria-hidden="true" size={20} /><div><h2>竞价策略暂不可用</h2><p>{error ?? "服务器尚未生成快照"}</p></div></div>
        ) : visibleRows.length ? (
          <RankingTable
            rows={visibleRows}
            columns={columns}
            sort={sort}
            onSortChange={setSort}
            onSelect={(row) => setSelectedCode(row.code)}
            selectedCode={selectedCode}
            emptyMessage={isObservationView ? "当前层级暂无观察候选" : "当前条件下暂无竞价候选"}
            mobileLayout={mobileLayout}
            hideMobileSortControls
          />
        ) : (
          <div className="ranking-empty">{viewMode === "preview" ? "当前层级暂无竞价预览候选" : viewMode === "observation" ? "当前层级暂无次日观察候选" : "当前阶段暂无满足条件的竞价候选"}</div>
        )}
      </main>
      <StockDrawer
        row={selectedDecision}
        liveQuote={selected?.quoteForDisplay}
        loadKline={loadKline}
        onClose={() => setSelectedCode(null)}
        strategyContext={selected ? {
          tabLabel: selected.kind === "formal" ? "竞价" : "观察",
          summary: (
            <div className="drawer-summary-strip auction-summary-strip">
              <div><span>{selected.kind === "formal" ? "打板机会分" : "观察评分"}</span><strong>{selected.score.toFixed(2)}</strong></div>
              {selected.kind === "formal" ? <>
                <div><span>正式信号</span><strong><AuctionStatus state={selected.signal.formal_state} /></strong></div>
                <div><span>当前执行</span><strong><ExecutionStatus state={selected.execution_state} /></strong></div>
                <div><span>风险</span><strong>{auctionRiskLabels[selected.signal.risk_gate]}</strong></div>
              </> : <>
                <div><span>池位</span><strong>{selected.observation.tier === "core" ? "核心池" : "储备池"}</strong></div>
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
