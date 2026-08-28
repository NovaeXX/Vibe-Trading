import { ExternalLink, FileText, LoaderCircle, RefreshCw, TriangleAlert, X } from "lucide-react";
import { lazy, Suspense, useEffect, useRef, useState, type ReactNode } from "react";

import {
  getAnnouncementContent,
  getStockAnnouncements,
  getStockKline,
  type Announcement,
  type AnnouncementContent,
  type AnnouncementLoader,
  type AnnouncementRiskSummary,
  type DecisionSnapshot,
  type DiagnosisLoader,
  type EntryPlan,
  type KlineLoader,
  type KlineInterval,
  type KlineSeries,
  type HistoricalPerformance,
  type MarketQuote,
  type PotentialRow,
  type RadarRow,
  type StockAnnouncementsLoader,
  type TechnicalSnapshot,
} from "../../lib/api";
import { formatMarketCap, formatNumber, formatPct, movementClass } from "../../lib/format";
import { entryDetailStateLabels } from "../../lib/ranking";
import { WatchButton } from "../watchlist/WatchButton";
import { InfoPopover } from "../observation/InfoPopover";
import { DiagnosisPanel } from "./DiagnosisPanel";
import { KlineChartBoundary } from "./KlineChartBoundary";
import {
  buildFibonacciGuidance,
  deriveCurrentFibonacciState,
  type FibonacciPriceReference,
} from "./klineMath";
import { sanitizeKlineBars } from "./klineValidation";

const KlineChart = lazy(() =>
  import("./KlineChart").then((module) => ({ default: module.KlineChart })),
);

const KLINE_INTERVALS: Array<{ value: KlineInterval; label: string; limit: number }> = [
  { value: "1m", label: "1分", limit: 240 },
  { value: "5m", label: "5分", limit: 240 },
  { value: "15m", label: "15分", limit: 240 },
  { value: "30m", label: "30分", limit: 240 },
  { value: "60m", label: "60分", limit: 240 },
  { value: "1d", label: "日K", limit: 260 },
  { value: "1w", label: "周K", limit: 120 },
  { value: "1M", label: "月K", limit: 60 },
];

function compactAmount(value: number | null | undefined): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "--";
  if (value >= 100_000_000) return `${(value / 100_000_000).toFixed(2)}亿`;
  if (value >= 10_000) return `${(value / 10_000).toFixed(2)}万`;
  return value.toFixed(0);
}

export type StockDetailRow = RadarRow | PotentialRow | DecisionSnapshot;

function isPotentialRow(row: StockDetailRow): row is PotentialRow {
  return "fundamentals" in row;
}

function isRadarRow(row: StockDetailRow): row is RadarRow {
  return "risk_data_complete" in row;
}

function historicalRate(value: number | null | undefined) {
  return value == null ? "--" : value.toFixed(2) + "%";
}

const dimensionLabels: Record<string, string> = {
  market_sentiment: "市场情绪",
  momentum: "价格与成交动量",
  sector_strength: "板块强度",
  previous_board: "昨日板型",
  final_auction: "最终竞价",
  popularity_fund: "人气资金",
  fund_flow: "主力资金",
  trend_structure: "趋势结构",
  historical_performance: "历史信号表现",
  catalyst: "新闻与公告催化",
  liquidity: "流动性与可交易性",
  industry_space: "行业空间与景气",
  growth_quality: "营收利润成长质量",
  financial_safety: "现金流与财务安全",
  valuation_space: "估值与市值空间",
  competitive_advantage: "竞争优势代理",
  trend_confirmation: "趋势确认",
};

const riskLabels = {
  passed: "已通过",
  caution: "需谨慎",
  blocked: "已阻断",
} as const;

export interface PendingStockDetail {
  code: string;
  exchange: "SH" | "SZ";
  name: string;
  error?: string | null;
  onRetry?: () => void;
}

export interface StockDrawerStrategyContext {
  tabLabel: string;
  summary: ReactNode;
  panel: ReactNode;
  hideScoreTab?: boolean;
}

interface StockDrawerProps {
  row: StockDetailRow | null;
  pending?: PendingStockDetail | null;
  liveQuote?: MarketQuote;
  onClose: () => void;
  loadKline?: KlineLoader;
  loadAnnouncement?: AnnouncementLoader;
  loadStockAnnouncements?: StockAnnouncementsLoader;
  diagnose?: DiagnosisLoader;
  strategyContext?: StockDrawerStrategyContext;
}

interface AnnouncementReadState {
  loading: boolean;
  content?: AnnouncementContent;
  error?: string;
}

function formatCompactAmount(value: number | null | undefined) {
  if (value === null || value === undefined) return "--";
  const absolute = Math.abs(value);
  if (absolute >= 100_000_000) return `${(value / 100_000_000).toFixed(2)} 亿`;
  if (absolute >= 10_000) return `${(value / 10_000).toFixed(1)} 万`;
  return formatNumber(value, 0);
}

type CompleteTradePlan = EntryPlan & {
  entry_low: number;
  entry_high: number;
  target_low: number;
  target_high: number;
  stop_loss: number;
  risk_reward_ratio: number;
};

function hasCompleteTradePlan(plan: EntryPlan): plan is CompleteTradePlan {
  return [
    plan.entry_low,
    plan.entry_high,
    plan.target_low,
    plan.target_high,
    plan.stop_loss,
    plan.risk_reward_ratio,
  ].every((value) => typeof value === "number" && Number.isFinite(value));
}

function TradePlan({ plan }: { plan: EntryPlan }) {
  if (!hasCompleteTradePlan(plan)) {
    const values = [
      plan.entry_low,
      plan.entry_high,
      plan.target_low,
      plan.target_high,
      plan.stop_loss,
      plan.risk_reward_ratio,
    ];
    const allMissing = values.every((value) => value == null);
    const missingMessage = !allMissing
      ? "交易区间数据不完整，请等待下一次更新"
      : plan.state === "insufficient_data"
        ? "日 K 数据不足，暂不能计算交易区间"
        : plan.state === "blocked"
          ? "风险条件未通过，暂不生成交易区间"
          : plan.state === "do_not_chase"
            ? "当前价格不宜追入，暂不生成交易区间"
            : "入场条件尚未形成，暂不生成交易区间";
    return <p className="entry-plan-missing">{missingMessage}</p>;
  }

  return (
    <section className="entry-plan-section" aria-label="交易计划">
      <header>
        <h3>交易计划</h3>
      </header>
      <div className="entry-plan-grid">
        <div><span>参考买入区 </span><strong>{plan.entry_low.toFixed(2)}–{plan.entry_high.toFixed(2)}</strong></div>
        <div><span>风险线 </span><strong>{plan.stop_loss.toFixed(2)}</strong></div>
        <div><span>分批止盈区 </span><strong>{plan.target_low.toFixed(2)}–{plan.target_high.toFixed(2)}</strong></div>
      </div>
    </section>
  );
}

const trendStateLabels = {
  bull: "多头",
  bear: "空头",
  range: "震荡",
} as const;

const rsiStateLabels = {
  extreme_oversold: "极度超卖",
  recovering: "超卖修复",
  pullback: "健康回踩",
  strong: "强势",
  overheated: "过热",
} as const;

const fibonacciStateLabels = {
  breakout: "突破确认",
  shallow_pullback: "浅回撤",
  golden_pullback: "黄金回撤区",
  deep_pullback: "深度回撤",
  bear_rebound: "空头反弹",
  invalidated: "结构失效",
} as const;

function formatFibonacciReference(
  reference: FibonacciPriceReference | null,
): string {
  return reference ? `${reference.label} · ${reference.value.toFixed(2)}` : "待形成";
}

function formatRsiGuidance(technical: TechnicalSnapshot): string {
  const state = technical.rsi_state ? rsiStateLabels[technical.rsi_state] : "待确认";
  return technical.rsi14 == null ? state : `${state} · ${technical.rsi14.toFixed(2)}`;
}

function TechnicalStrategy({
  technical,
  currentPrice,
  riskRewardRatio,
}: {
  technical: TechnicalSnapshot | null | undefined;
  currentPrice: number | null | undefined;
  riskRewardRatio?: number | null;
}) {
  if (!technical) return null;
  const fibonacci = buildFibonacciGuidance(technical, currentPrice);
  const fibonacciState = deriveCurrentFibonacciState({
    technical,
    currentPrice,
  });
  return (
    <section className="technical-strategy" aria-label="ATR RSI 斐波那契策略状态">
      <header>
        <h3>技术策略</h3>
        <InfoPopover label="查看技术策略计算方法">
          <strong>ATR + RSI + 斐波那契日线策略</strong>
          <span>斐波那契使用上一交易日及更早的日 K 波段锚点，判断回撤位置并参与机会分；盘中未收盘 K 线不会改变波段锚点。</span>
          <span>ATR(14) {technical.atr14.toFixed(2)}</span>
          <span>ATR 区间 {formatNumber(technical.atr_lower)}–{formatNumber(technical.atr_upper)}</span>
          <span>黄金回撤区 {technical.fibonacci_61_8 && technical.fibonacci_38_2 ? `${technical.fibonacci_61_8.toFixed(2)}–${technical.fibonacci_38_2.toFixed(2)}` : "待形成"}</span>
          <span>波段区间 {fibonacci ? `${fibonacci.swingLow.toFixed(2)}–${fibonacci.swingHigh.toFixed(2)}` : "待形成"}</span>
          {typeof riskRewardRatio === "number" && Number.isFinite(riskRewardRatio) ? (
            <span>收益风险比 {riskRewardRatio.toFixed(2)}</span>
          ) : null}
        </InfoPopover>
      </header>
      <dl>
        <div><dt>趋势状态</dt><dd>{technical.trend_state ? trendStateLabels[technical.trend_state] : "待确认"}</dd></div>
        <div><dt>RSI 状态</dt><dd>{formatRsiGuidance(technical)}</dd></div>
        <div><dt>斐波那契位置</dt><dd>{fibonacciState ? fibonacciStateLabels[fibonacciState] : "待确认"}</dd></div>
        <div><dt>最近支撑</dt><dd>{formatFibonacciReference(fibonacci?.primarySupport ?? null)}</dd></div>
        <div><dt>最近压力</dt><dd>{formatFibonacciReference(fibonacci?.nearestResistance ?? null)}</dd></div>
      </dl>
    </section>
  );
}

const announcementRiskLabels = {
  info: "信息",
  caution: "谨慎",
  blocked: "阻断",
} as const;

type AnnouncementSummary = Pick<
  Announcement,
  "id" | "title" | "category" | "published_at" | "url" | "pdf_url"
>;

interface AnnouncementArticleProps {
  announcement: AnnouncementSummary;
  readState?: AnnouncementReadState;
  riskLevel?: AnnouncementRiskSummary["risk_level"];
  onRead: (announcementId: string) => void;
}

function AnnouncementArticle({
  announcement,
  readState,
  riskLevel,
  onRead,
}: AnnouncementArticleProps) {
  const sourceUrl = readState?.content?.source_url ?? announcement.pdf_url ?? announcement.url;
  return (
    <article className="announcement-item" data-risk={riskLevel ?? "info"}>
      <header>
        <span>{riskLevel ? announcementRiskLabels[riskLevel] : announcement.category ?? "公司公告"}</span>
        <time dateTime={announcement.published_at}>{announcement.published_at.slice(0, 10)}</time>
      </header>
      <h4>{announcement.title}</h4>
      <div className="announcement-actions">
        <button type="button" disabled={readState?.loading} onClick={() => onRead(announcement.id)}>
          {readState?.loading ? <LoaderCircle aria-hidden="true" size={14} /> : <FileText aria-hidden="true" size={14} />}
          {readState?.loading ? "正在读取" : "读取公告全文"}
        </button>
        <a href={sourceUrl} target="_blank" rel="noreferrer">
          在巨潮资讯查看原文<ExternalLink aria-hidden="true" size={13} />
        </a>
      </div>
      <div className={`announcement-read-state${readState ? " is-active" : ""}`} aria-live="polite">
        {readState?.loading ? <p>正在解析公告全文...</p> : null}
        {readState?.content?.status === "ready" && readState.content.text ? (
          <div className="announcement-content" tabIndex={0}>{readState.content.text}</div>
        ) : null}
        {readState?.content?.status === "unparseable" ? <p>该公告为扫描版，暂不能提取文字</p> : null}
        {readState?.content?.status === "failed" ? <p>公告全文读取失败：{readState.content.error ?? "请打开原文查看"}</p> : null}
        {readState?.error ? <p>公告全文读取失败：{readState.error}</p> : null}
      </div>
    </article>
  );
}

export function StockDrawer({
  row,
  pending = null,
  liveQuote,
  onClose,
  loadKline = getStockKline,
  loadAnnouncement = getAnnouncementContent,
  loadStockAnnouncements = getStockAnnouncements,
  diagnose,
  strategyContext,
}: StockDrawerProps) {
  const hasStrategyContext = Boolean(strategyContext);
  const [activeTab, setActiveTab] = useState<"strategy" | "chart" | "score" | "diagnosis" | "risk" | "announcements">(hasStrategyContext ? "strategy" : "chart");
  const [kline, setKline] = useState<KlineSeries | null>(null);
  const [klineInterval, setKlineInterval] = useState<KlineInterval>("1d");
  const [klineRefresh, setKlineRefresh] = useState(0);
  const [showMovingAverages, setShowMovingAverages] = useState(true);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [announcementReads, setAnnouncementReads] = useState<Record<string, AnnouncementReadState>>({});
  const [companyAnnouncements, setCompanyAnnouncements] = useState<Announcement[]>([]);
  const [companyAnnouncementWarnings, setCompanyAnnouncementWarnings] = useState<string[]>([]);
  const [companyAnnouncementsLoading, setCompanyAnnouncementsLoading] = useState(false);
  const [companyAnnouncementsError, setCompanyAnnouncementsError] = useState<string | null>(null);
  const [companyAnnouncementsCode, setCompanyAnnouncementsCode] = useState<string | null>(null);
  const drawerRef = useRef<HTMLElement>(null);
  const closeButtonRef = useRef<HTMLButtonElement>(null);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;

  useEffect(() => {
    if (!row) return;
    setActiveTab(hasStrategyContext ? "strategy" : "chart");
    setKlineInterval("1d");
    setKlineRefresh(0);
    setShowMovingAverages(true);
    setKline(null);
    setError(null);
    setAnnouncementReads({});
    setCompanyAnnouncements([]);
    setCompanyAnnouncementWarnings([]);
    setCompanyAnnouncementsError(null);
    setCompanyAnnouncementsCode(null);
  }, [hasStrategyContext, row?.code]);

  useEffect(() => {
    if (!row) return;
    const controller = new AbortController();
    const selected = KLINE_INTERVALS.find(
      (item) => item.value === klineInterval
    ) ?? KLINE_INTERVALS[5];
    setKline(null);
    setError(null);
    setLoading(true);
    void loadKline(row.code, {
      signal: controller.signal,
      interval: klineInterval,
      limit: selected.limit,
    })
      .then((result) => {
        const bars = sanitizeKlineBars(result.bars);
        if (bars.length === 0) {
          setKline(null);
          setError("K 线数据格式异常，暂时无法显示图表。");
          return;
        }
        setKline({ ...result, bars });
      })
      .catch((caught) => {
        if (!controller.signal.aborted) {
          setError(caught instanceof Error ? caught.message : "K 线暂不可用");
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [klineInterval, klineRefresh, loadKline, row?.code]);

  useEffect(() => {
    if (
      activeTab !== "announcements"
      || !row
      || companyAnnouncementsCode === row.code
    ) return;
    const controller = new AbortController();
    setCompanyAnnouncementsLoading(true);
    setCompanyAnnouncementsError(null);
    void loadStockAnnouncements(row.code, 20, { signal: controller.signal })
      .then((result) => {
        if (controller.signal.aborted) return;
        setCompanyAnnouncements(result.announcements);
        setCompanyAnnouncementWarnings(result.warnings);
        setCompanyAnnouncementsCode(row.code);
      })
      .catch((caught) => {
        if (controller.signal.aborted) return;
        setCompanyAnnouncementsError(
          caught instanceof Error ? caught.message : "公司公告暂不可用",
        );
        setCompanyAnnouncementsCode(row.code);
      })
      .finally(() => {
        if (!controller.signal.aborted) setCompanyAnnouncementsLoading(false);
      });
    return () => controller.abort();
  }, [activeTab, companyAnnouncementsCode, loadStockAnnouncements, row]);

  useEffect(() => {
    if (!row && !pending) return;
    const previousFocus = document.activeElement instanceof HTMLElement
      ? document.activeElement
      : null;
    closeButtonRef.current?.focus();
    const handleKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        onCloseRef.current();
        return;
      }
      if (event.key !== "Tab" || !drawerRef.current) return;
      const focusable = Array.from(drawerRef.current.querySelectorAll<HTMLElement>(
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
    };
    document.addEventListener("keydown", handleKey);
    return () => {
      document.removeEventListener("keydown", handleKey);
      previousFocus?.focus();
    };
  }, [pending?.code, row?.code]);

  const readAnnouncement = async (announcementId: string) => {
    setAnnouncementReads((current) => ({
      ...current,
      [announcementId]: { loading: true },
    }));
    try {
      const content = await loadAnnouncement(announcementId);
      setAnnouncementReads((current) => ({
        ...current,
        [announcementId]: { loading: false, content },
      }));
    } catch (caught) {
      setAnnouncementReads((current) => ({
        ...current,
        [announcementId]: {
          loading: false,
          error: caught instanceof Error ? caught.message : "公告全文暂不可用",
        },
      }));
    }
  };

  if (!row) {
    if (!pending) return null;
    return (
      <div className="stock-drawer-layer">
        <button
          className="drawer-backdrop"
          type="button"
          aria-label="关闭股票详情"
          onClick={onClose}
        />
        <aside ref={drawerRef} className="stock-drawer" role="dialog" aria-modal="true" aria-labelledby="stock-drawer-pending-title">
          <header className="stock-drawer-header">
            <div>
              <span>{pending.exchange} · {pending.code}</span>
              <h2 id="stock-drawer-pending-title">{pending.name}</h2>
            </div>
            <button ref={closeButtonRef} className="icon-button" type="button" aria-label="关闭股票详情" title="关闭" autoFocus onClick={onClose}>
              <X aria-hidden="true" size={18} />
            </button>
          </header>
          <div className="stock-drawer-body">
            {pending.error ? (
              <div className="drawer-error" role="alert">
                <TriangleAlert aria-hidden="true" size={18} />
                <span>{pending.error}</span>
                {pending.onRetry ? (
                  <button type="button" onClick={pending.onRetry}>
                    <RefreshCw aria-hidden="true" size={15} />
                    重新加载
                  </button>
                ) : null}
              </div>
            ) : (
              <div className="drawer-loading" role="status">
                <LoaderCircle aria-hidden="true" size={18} />
                正在加载最新详情...
              </div>
            )}
          </div>
        </aside>
      </div>
    );
  }
  const isValidPrice = (value: number | null | undefined): value is number =>
    typeof value === "number" && Number.isFinite(value) && value > 0;
  const quote = isValidPrice(liveQuote?.price) ? liveQuote : row.quote;
  const currentPrice = isValidPrice(liveQuote?.price)
    ? liveQuote.price
    : isValidPrice(row.quote.price)
      ? row.quote.price
      : kline?.bars.at(-1)?.close ?? null;
  const isPotential = isPotentialRow(row);
  const isRadar = isRadarRow(row);
  const dimensionScores = row.dimension_scores ?? {};
  const dimensionStatuses = "dimension_statuses" in row
    ? row.dimension_statuses ?? {}
    : {};
  const contributions = "contributions" in row ? row.contributions : {};
  const missingDimensions = "missing_dimensions" in row
    ? row.missing_dimensions
    : Object.entries(dimensionScores)
      .filter(([, value]) => value === null)
      .map(([key]) => key);
  const historical: HistoricalPerformance | undefined = "historical" in row
    ? row.historical
    : undefined;
  const displayScore = isRadar && row.opportunity
    ? row.opportunity.current_opportunity_score
    : row.score;
  const watchableStock = {
    code: row.code,
    exchange: row.exchange,
    name: row.name,
    score: row.score,
    confidence: row.confidence,
    risk_gate: row.risk_gate,
    sector: row.sector ?? null,
    dimension_scores: dimensionScores,
    quote: row.quote,
  };

  return (
    <div className="stock-drawer-layer">
      <button
        className="drawer-backdrop"
        type="button"
        aria-label="关闭股票详情"
        onClick={onClose}
      />
      <aside ref={drawerRef} className="stock-drawer" role="dialog" aria-modal="true" aria-labelledby="stock-drawer-title">
        <header className="stock-drawer-header">
          <div>
            <span>{row.exchange} · {row.code}</span>
            <h2 id="stock-drawer-title">{row.name}</h2>
          </div>
          <div className="drawer-quote">
            <strong>{formatNumber(currentPrice)}</strong>
            <span className={movementClass(quote.pct)}>{formatPct(quote.pct)}</span>
          </div>
          <WatchButton stock={watchableStock} source={isPotential ? "potential" : "radar"} />
          <button ref={closeButtonRef} className="icon-button" type="button" aria-label="关闭股票详情" title="关闭" autoFocus onClick={onClose}>
            <X aria-hidden="true" size={18} />
          </button>
        </header>

        {strategyContext ? strategyContext.summary : <div className="drawer-summary-strip">
          <div><span>{isPotential ? "潜力评分" : "当前机会分"}</span><strong>{displayScore?.toFixed(2) ?? "--"}</strong></div>
          {isRadar ? <div><span>基础价值分</span><strong>{row.opportunity?.base_value_score.toFixed(2) ?? row.score.toFixed(2)}</strong></div> : null}
          <div><span>确信度</span><strong>{row.confidence.toFixed(1)}</strong></div>
          {isPotential ? <div><span>总市值</span><strong>{formatMarketCap(quote.market_cap)}</strong></div> : null}
          <div><span>风险</span><strong data-risk={row.risk_gate}>{riskLabels[row.risk_gate]}</strong></div>
        </div>}

        <div className="drawer-tabs" role="tablist" aria-label="股票详情视图">
          {strategyContext ? <button type="button" role="tab" aria-selected={activeTab === "strategy"} onClick={() => setActiveTab("strategy")}>{strategyContext.tabLabel}</button> : null}
          <button type="button" role="tab" aria-selected={activeTab === "chart"} onClick={() => setActiveTab("chart")}>K线图</button>
          {!strategyContext?.hideScoreTab ? <button type="button" role="tab" aria-selected={activeTab === "score"} onClick={() => setActiveTab("score")}>评分拆解</button> : null}
          <button type="button" role="tab" aria-selected={activeTab === "diagnosis"} onClick={() => setActiveTab("diagnosis")}>五维诊股</button>
          <button type="button" role="tab" aria-selected={activeTab === "risk"} onClick={() => setActiveTab("risk")}>风险与缺失</button>
          <button type="button" role="tab" aria-selected={activeTab === "announcements"} onClick={() => setActiveTab("announcements")}>公司公告</button>
        </div>

        <div className="stock-drawer-body">
          {activeTab === "strategy" ? strategyContext?.panel : null}
          {activeTab === "chart" ? (
            <section className="drawer-chart-panel" aria-label="同花顺K线图">
              <div className="ths-kline-shell">
                <header className="ths-kline-toolbar">
                  <div>
                    <strong>{row.name}</strong>
                    <span>{row.code}.{row.exchange}</span>
                  </div>
                  <div className="ths-kline-periods" role="tablist" aria-label="K线周期">
                    {KLINE_INTERVALS.map((item) => (
                      <button
                        key={item.value}
                        type="button"
                        role="tab"
                        aria-selected={klineInterval === item.value}
                        onClick={() => setKlineInterval(item.value)}
                      >
                        {item.label}
                      </button>
                    ))}
                    <button
                      type="button"
                      data-active={showMovingAverages}
                      aria-pressed={showMovingAverages}
                      onClick={() => setShowMovingAverages((value) => !value)}
                    >MA</button>
                    <button
                      type="button"
                      aria-label="刷新K线"
                      onClick={() => setKlineRefresh((value) => value + 1)}
                    ><RefreshCw aria-hidden="true" size={13} />刷新</button>
                  </div>
                </header>
                {kline?.bars.at(-1) ? (
                  <dl className="ths-kline-summary">
                    <div><dt>开</dt><dd>{formatNumber(kline.bars.at(-1)?.open)}</dd></div>
                    <div><dt>高</dt><dd>{formatNumber(kline.bars.at(-1)?.high)}</dd></div>
                    <div><dt>低</dt><dd>{formatNumber(kline.bars.at(-1)?.low)}</dd></div>
                    <div><dt>成交量</dt><dd>{compactAmount(kline.bars.at(-1)?.volume)}</dd></div>
                    <div><dt>成交额</dt><dd>{compactAmount(kline.bars.at(-1)?.amount)}</dd></div>
                  </dl>
                ) : null}
              {loading ? <div className="drawer-loading" role="status">正在读取真实 K 线...</div> : null}
              {error ? (
                <div className="drawer-error" role="alert">
                  <TriangleAlert aria-hidden="true" size={18} />
                  <span>{error}</span>
                </div>
              ) : null}
              {kline ? (
                <KlineChartBoundary resetKey={row.code}>
                  <Suspense fallback={<div className="drawer-loading" role="status">正在准备图表...</div>}>
                    <KlineChart
                      bars={kline.bars}
                      interval={kline.interval}
                      currentPrice={currentPrice}
                      signals={kline.signals ?? []}
                      technical={row.technical}
                      showMovingAverages={showMovingAverages}
                    />
                  </Suspense>
                </KlineChartBoundary>
              ) : null}
                {kline ? (
                  <footer className="ths-kline-source">
                    <span>{KLINE_INTERVALS.find((item) => item.value === kline.interval)?.label ?? kline.interval} · {kline.bars.length} 根</span>
                    <span>{kline.meta.source.includes("tonghuasun_plugin") ? "同花顺主数据" : `灾备数据 · ${kline.meta.source}`}</span>
                  </footer>
                ) : null}
              </div>
              {strategyContext ? null : isPotential ? (
                <>
                  <TechnicalStrategy
                    technical={row.technical}
                    currentPrice={currentPrice}
                  />
                  <p className="drawer-research-summary">{row.research_summary}</p>
                </>
              ) : (
                <>
                  <TechnicalStrategy
                    technical={row.technical}
                    currentPrice={currentPrice}
                    riskRewardRatio={row.entry_plan.risk_reward_ratio}
                  />
                  <TradePlan plan={row.entry_plan} />
                  <div className="entry-plan-summary">
                    <div>
                      <span>当前入场状态</span>
                      <strong>{entryDetailStateLabels[row.entry_plan.state]}</strong>
                    </div>
                    <p>{row.entry_plan.rationale}</p>
                    <div className="entry-plan-trigger">
                      <span>条件触发规则</span>
                      <strong>{row.entry_plan.trigger}</strong>
                    </div>
                  </div>
                </>
              )}
            </section>
          ) : null}

          {activeTab === "score" ? (
            <section className="score-breakdown" aria-label="评分拆解">
              {Object.entries(dimensionScores).map(([key, value]) => (
                <div key={key}>
                  <span>{dimensionLabels[key] ?? key}</span>
                  <div className="score-meter" aria-hidden="true">
                    <span style={{ width: `${value ?? 0}%` }} />
                  </div>
                  <strong>{value == null ? dimensionStatuses[key] ?? "暂不可用" : value.toFixed(1)}</strong>
                  {contributions[key] !== undefined ? (
                    <small>贡献 {contributions[key].toFixed(2)}</small>
                  ) : null}
                </div>
              ))}
            </section>
          ) : null}

          {activeTab === "diagnosis" ? (
            <DiagnosisPanel code={row.code} diagnose={diagnose} />
          ) : null}

          {activeTab === "risk" ? (
            <section className="drawer-risk-panel" aria-label="风险与缺失">
              <div>
                <h3>风险结论</h3>
                {row.risk_flags.length ? (
                  <ul>{row.risk_flags.map((flag) => <li key={flag}>{flag}</li>)}</ul>
                ) : (
                  <p>当前已接入的风险项未发现异常。</p>
                )}
                {isRadar && !row.risk_data_complete ? (
                  <p className="risk-data-note"><TriangleAlert aria-hidden="true" size={14} />风险数据未完整核验，当前结论需谨慎。</p>
                ) : null}
              </div>
              {isRadar ? (
                <>
                  <div className="risk-evidence-section">
                    <h3>龙虎榜</h3>
                    {row.dragon_tiger ? (
                      <div className="risk-evidence-metrics">
                        <strong>20日上榜 {row.dragon_tiger.appearances_20d} 次</strong>
                        <span>累计净额 {formatCompactAmount(row.dragon_tiger.net_buy)}</span>
                        <span>最近上榜 {row.dragon_tiger.latest_date}</span>
                        <span>机构净额 {formatCompactAmount(row.dragon_tiger.institutional_net)}</span>
                        {row.dragon_tiger.reasons.length ? <small>{row.dragon_tiger.reasons.join("；")}</small> : null}
                      </div>
                    ) : (
                      <p>{row.risk_data_complete ? "近 20 个交易日未发现龙虎榜记录。" : "龙虎榜数据未完整核验。"}</p>
                    )}
                  </div>
                  <div className="risk-evidence-section">
                    <h3>未来解禁</h3>
                    {row.unlock ? (
                      <div className="risk-evidence-metrics">
                        <strong>解禁比例 {row.unlock.ratio.toFixed(2)}%</strong>
                        <span>日期 {row.unlock.next_date}</span>
                        <span>数量 {formatCompactAmount(row.unlock.shares)} 股</span>
                        <span>{row.unlock.stock_type ?? "解禁类型未标注"}</span>
                      </div>
                    ) : (
                      <p>{row.risk_data_complete ? "未来 90 天未发现结构化解禁记录。" : "解禁数据未完整核验。"}</p>
                    )}
                  </div>
                  <div className="risk-evidence-section">
                    <h3>近期风险公告</h3>
                    {row.announcements.length ? (
                      <div className="announcement-list">
                        {row.announcements.map((announcement) => {
                          const readState = announcementReads[announcement.id];
                          return (
                            <AnnouncementArticle
                              announcement={announcement}
                              readState={readState}
                              riskLevel={announcement.risk_level}
                              onRead={(announcementId) => void readAnnouncement(announcementId)}
                              key={announcement.id}
                            />
                          );
                        })}
                      </div>
                    ) : (
                      <p>{row.risk_data_complete ? "近期未发现命中风险关键词的公告。" : "公告风险数据未完整核验。"}</p>
                    )}
                  </div>
                </>
              ) : null}
              <div>
                <h3>缺失维度</h3>
                {missingDimensions.length ? (
                  <ul>{missingDimensions.map((item) => <li key={item}>{dimensionLabels[item] ?? item}：按 0 分处理</li>)}</ul>
                ) : (
                  <p>当前评分维度完整。</p>
                )}
              </div>
              {isPotential ? (
                <div>
                  <h3>财务数据</h3>
                  <p>报告期 {row.fundamentals.report_period ?? "未知"}，共 {row.fundamentals.financial_periods} 期。</p>
                </div>
              ) : (
                <div>
                  <h3>历史样本</h3>
                  {historical ? (
                    <p>
                      {historical.note}，样本数 {historical.sample_count}。
                      1日 {historicalRate(historical.win_rate_1d)} ·
                      3日 {historicalRate(historical.win_rate_3d)} ·
                      5日 {historicalRate(historical.win_rate_5d)}
                    </p>
                  ) : (
                    <p>尚未形成可用的历史信号样本；这不会阻止查看当前技术策略。</p>
                  )}
                </div>
              )}
            </section>
          ) : null}

          {activeTab === "announcements" ? (
            <section className="drawer-announcement-panel" aria-label="公司公告">
              <header>
                <div>
                  <h3>公司公告</h3>
                  <p>最近 {companyAnnouncements.length || 20} 条 · 巨潮资讯</p>
                </div>
                <button
                  className="icon-button"
                  type="button"
                  aria-label="刷新公司公告"
                  title="刷新公司公告"
                  onClick={() => setCompanyAnnouncementsCode(null)}
                >
                  <RefreshCw aria-hidden="true" size={16} />
                </button>
              </header>
              {companyAnnouncementsLoading ? (
                <div className="drawer-loading" role="status">
                  <LoaderCircle aria-hidden="true" size={16} />正在读取公司公告...
                </div>
              ) : null}
              {companyAnnouncementsError ? (
                <div className="drawer-error" role="alert">
                  <TriangleAlert aria-hidden="true" size={18} />
                  <span>{companyAnnouncementsError}</span>
                </div>
              ) : null}
              {companyAnnouncementWarnings.length ? (
                <p className="announcement-source-warning">{companyAnnouncementWarnings.join("；")}</p>
              ) : null}
              {!companyAnnouncementsLoading && !companyAnnouncementsError && !companyAnnouncements.length ? (
                <p className="announcement-empty">暂无可展示的公司公告。</p>
              ) : null}
              {companyAnnouncements.length ? (
                <div className="announcement-list">
                  {companyAnnouncements.map((announcement) => (
                    <AnnouncementArticle
                      announcement={announcement}
                      readState={announcementReads[announcement.id]}
                      onRead={(announcementId) => void readAnnouncement(announcementId)}
                      key={announcement.id}
                    />
                  ))}
                </div>
              ) : null}
            </section>
          ) : null}
        </div>
      </aside>
    </div>
  );
}
