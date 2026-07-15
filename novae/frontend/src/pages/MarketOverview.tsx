import {
  Cat,
  RefreshCw,
  RotateCcw,
  Settings,
  TriangleAlert,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { IndustryDetailPanel } from "../components/observation/IndustryDetailPanel";
import { InfoPopover } from "../components/observation/InfoPopover";
import {
  getGlobalIndustry,
  getGlobalObservation,
  type GlobalIndustryLoader,
  type GlobalObservationLoader,
  type GlobalObservationPayload,
  type IndustryIndexDetail,
  type IndustryIndexSummary,
  type ObservationValue,
} from "../lib/api";
import { formatNumber, formatPct, movementClass } from "../lib/format";
import {
  filterObservationsForMarket,
  OBSERVATION_MARKETS,
  observationMarketLabels,
  projectIndustryForMarket,
  resolveInitialObservationMarket,
  storeObservationMarket,
  type ObservationMarket,
} from "../lib/observationMarket";


type ObservationTab = "global" | "ai";

interface MarketOverviewProps {
  loadObservation?: GlobalObservationLoader;
  loadIndustry?: GlobalIndustryLoader;
  onOpenSettings?: () => void;
  refreshIntervalMs?: number;
}

function generatedTime(value: string | undefined): string {
  if (!value) return "--";
  const date = new Date(value);
  if (Number.isNaN(date.valueOf())) return "--";
  return new Intl.DateTimeFormat("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(date);
}

function ObservationLoading({ showRunner }: { showRunner: boolean }) {
  return (
    <div
      className="observation-loading"
      role="status"
      aria-label="正在加载全球市场数据"
    >
      <div className="loading-lines" aria-hidden="true">
        <span />
        <span />
        <span />
      </div>
      {showRunner ? (
        <div className="cat-runner" aria-hidden="true">
          <span className="cat-track" />
          <Cat className="running-cat" size={30} strokeWidth={1.8} />
        </div>
      ) : null}
    </div>
  );
}

function ObservationCard({ value }: { value: ObservationValue }) {
  return (
    <article className="observation-value-card" data-availability={value.stamp.availability}>
      <header>
        <strong>{value.name}</strong>
      </header>
      <div className="observation-value-line">
        <span>{formatNumber(value.value)}</span>
        <strong className={movementClass(value.change_pct)}>
          {formatPct(value.change_pct)}
        </strong>
      </div>
    </article>
  );
}

function IndustryCard({
  industry,
  onSelect,
}: {
  industry: IndustryIndexSummary;
  onSelect: (industry: IndustryIndexSummary) => void;
}) {
  return (
    <button
      className="industry-index-card"
      data-availability={industry.stamp.availability}
      data-method={industry.method}
      type="button"
      aria-label={`查看 ${industry.name} 成分股`}
      onClick={() => onSelect(industry)}
    >
      <span className="industry-index-card-header">
        <strong>{industry.name}</strong>
        <span className="industry-method-badge">
          {industry.method === "official" ? "板块指数" : "龙头综合"}
        </span>
      </span>
      <span className="industry-index-card-value">
        <strong>{formatNumber(industry.value)}</strong>
        <span className={movementClass(industry.change_pct)}>
          {formatPct(industry.change_pct)}
        </span>
      </span>
    </button>
  );
}

function MarketTabs({
  value,
  onChange,
}: {
  value: ObservationMarket;
  onChange: (market: ObservationMarket) => void;
}) {
  return (
    <div className="observation-market-tabs" role="tablist" aria-label="观察市场">
      {OBSERVATION_MARKETS.map((market) => (
        <button
          key={market}
          type="button"
          role="tab"
          aria-selected={value === market}
          data-active={value === market}
          onClick={() => onChange(market)}
        >
          {observationMarketLabels[market]}
        </button>
      ))}
    </div>
  );
}

function SectionHeading({
  title,
  infoLabel,
  children,
}: {
  title: string;
  infoLabel: string;
  children: React.ReactNode;
}) {
  return (
    <header className="observation-section-heading">
      <h2>{title}</h2>
      <InfoPopover label={infoLabel}>{children}</InfoPopover>
    </header>
  );
}

export function MarketOverview({
  loadObservation = getGlobalObservation,
  loadIndustry = getGlobalIndustry,
  onOpenSettings,
  refreshIntervalMs = 30_000,
}: MarketOverviewProps) {
  const [tab, setTab] = useState<ObservationTab>("global");
  const [market, setMarket] = useState<ObservationMarket>(() =>
    typeof window === "undefined"
      ? "ALL"
      : resolveInitialObservationMarket(window.localStorage, new Date()),
  );
  const [snapshot, setSnapshot] = useState<GlobalObservationPayload | null>(null);
  const [initialLoading, setInitialLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [showRunner, setShowRunner] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [selectedIndustry, setSelectedIndustry] = useState<IndustryIndexSummary | null>(null);
  const [industryDetail, setIndustryDetail] = useState<IndustryIndexDetail | null>(null);
  const [industryLoading, setIndustryLoading] = useState(false);
  const [industryError, setIndustryError] = useState<string | null>(null);
  const snapshotRef = useRef<GlobalObservationPayload | null>(null);
  const selectedIndustryRef = useRef<IndustryIndexSummary | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const industryAbortRef = useRef<AbortController | null>(null);
  const requestIdRef = useRef(0);

  const loadSelectedIndustry = useCallback(
    async (industry: IndustryIndexSummary, force: boolean) => {
      industryAbortRef.current?.abort();
      const controller = new AbortController();
      industryAbortRef.current = controller;
      setIndustryLoading(true);
      setIndustryError(null);
      try {
        const detail = await loadIndustry(
          industry.id,
          industry.category,
          {
            force,
            signal: controller.signal,
          },
        );
        const selected = selectedIndustryRef.current;
        if (
          controller.signal.aborted
          || selected?.id !== industry.id
          || selected.category !== industry.category
        ) return;
        setIndustryDetail(detail);
      } catch (caught) {
        if (controller.signal.aborted) return;
        setIndustryError(caught instanceof Error ? caught.message : "产业成分数据暂时无法获取");
      } finally {
        if (!controller.signal.aborted) setIndustryLoading(false);
      }
    },
    [loadIndustry],
  );

  const load = useCallback(
    async (force: boolean) => {
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;
      const requestId = ++requestIdRef.current;
      if (snapshotRef.current === null) setInitialLoading(true);
      setRefreshing(true);

      try {
        const next = await loadObservation({ force, signal: controller.signal });
        if (controller.signal.aborted || requestId !== requestIdRef.current) return;
        snapshotRef.current = next;
        setSnapshot(next);
        setError(null);
        const selected = selectedIndustryRef.current;
        if (selected) void loadSelectedIndustry(selected, force);
      } catch (caught) {
        if (controller.signal.aborted || requestId !== requestIdRef.current) return;
        setError(caught instanceof Error ? caught.message : "全球市场数据暂时无法获取");
      } finally {
        if (requestId === requestIdRef.current) {
          setInitialLoading(false);
          setRefreshing(false);
        }
      }
    },
    [loadObservation, loadSelectedIndustry],
  );

  useEffect(() => {
    void load(false);
    const interval = window.setInterval(() => {
      if (document.visibilityState === "visible") void load(false);
    }, refreshIntervalMs);
    const handleVisibility = () => {
      if (document.visibilityState === "visible") void load(false);
    };
    document.addEventListener("visibilitychange", handleVisibility);
    return () => {
      window.clearInterval(interval);
      document.removeEventListener("visibilitychange", handleVisibility);
      abortRef.current?.abort();
      industryAbortRef.current?.abort();
    };
  }, [load, refreshIntervalMs]);

  useEffect(() => {
    if (!initialLoading) {
      setShowRunner(false);
      return;
    }
    const timer = window.setTimeout(() => setShowRunner(true), 800);
    return () => window.clearTimeout(timer);
  }, [initialLoading]);

  const selectIndustry = (industry: IndustryIndexSummary) => {
    selectedIndustryRef.current = industry;
    setSelectedIndustry(industry);
    setIndustryDetail(null);
    void loadSelectedIndustry(industry, false);
  };

  const closeIndustry = () => {
    industryAbortRef.current?.abort();
    selectedIndustryRef.current = null;
    setSelectedIndustry(null);
    setIndustryDetail(null);
    setIndustryError(null);
    setIndustryLoading(false);
  };

  const changeMarket = (next: ObservationMarket) => {
    closeIndustry();
    setMarket(next);
    try {
      storeObservationMarket(window.localStorage, next);
    } catch {
      // The selected market still applies for this session when storage is unavailable.
    }
  };

  const visibleMacroFactors = useMemo(
    () => filterObservationsForMarket(snapshot?.macro_factors ?? [], market),
    [market, snapshot?.macro_factors],
  );
  const visibleGlobalIndustries = useMemo(
    () => (snapshot?.global_industries ?? [])
      .map((industry) => projectIndustryForMarket(industry, market))
      .filter((industry): industry is IndustryIndexSummary => industry !== null),
    [market, snapshot?.global_industries],
  );
  const visibleAiCategories = useMemo(
    () => (snapshot?.ai_categories ?? [])
      .map((category) => ({
        ...category,
        industries: category.industries
          .map((industry) => projectIndustryForMarket(industry, market))
          .filter((industry): industry is IndustryIndexSummary => industry !== null),
      }))
      .filter((category) => category.industries.length > 0),
    [market, snapshot?.ai_categories],
  );
  const displayedIndustryDetail = useMemo(() => {
    if (!industryDetail || market === "ALL") return industryDetail;
    return {
      ...industryDetail,
      summary: selectedIndustry ?? industryDetail.summary,
      constituents: industryDetail.constituents.filter(
        (item) => item.instrument.market === market,
      ),
    };
  }, [industryDetail, market, selectedIndustry]);

  const warningCount = snapshot?.warnings.length ?? 0;
  const statusText = refreshing
    ? "正在刷新"
    : warningCount > 0
      ? "部分数据延迟"
      : snapshot
        ? "数据已更新"
        : "正在连接";

  return (
    <>
      <header className="topbar observation-topbar">
        <section className="market-status" aria-label="市场状态">
          <div className="market-identity">
            <span className="market-badge">全球观察</span>
            <span className={warningCount ? "connection-state is-stale" : "connection-state"}>
              <span className="environment-dot" aria-hidden="true" />
              {statusText}
            </span>
          </div>
          <dl className="status-metadata observation-status-metadata">
            <div>
              <dt>刷新频率</dt>
              <dd>30 秒</dd>
            </div>
            <div>
              <dt>生成时间</dt>
              <dd>{generatedTime(snapshot?.generated_at)}</dd>
            </div>
          </dl>
        </section>
        <div className="topbar-actions">
          <button
            className="icon-button"
            type="button"
            aria-label="刷新全球市场数据"
            title="刷新全球市场数据"
            disabled={refreshing}
            onClick={() => void load(true)}
          >
            <RefreshCw className={refreshing ? "is-spinning" : ""} aria-hidden="true" size={18} />
          </button>
          <button
            className="icon-button"
            type="button"
            aria-label="打开设置"
            title="打开设置"
            onClick={onOpenSettings}
          >
            <Settings aria-hidden="true" size={18} />
          </button>
        </div>
      </header>

      <main className="workspace-content market-overview-page global-observation-page">
        <header className="overview-heading observation-heading">
          <div>
            <p>跨市场产业信号</p>
            <h1>市场总览</h1>
          </div>
          <span className="observation-updated-at">
            最近更新 {generatedTime(snapshot?.generated_at)}
          </span>
        </header>

        <div className="observation-tabs" role="tablist" aria-label="市场总览视图">
          <button
            type="button"
            role="tab"
            aria-selected={tab === "global"}
            data-active={tab === "global"}
            onClick={() => setTab("global")}
          >
            全球市场
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === "ai"}
            data-active={tab === "ai"}
            onClick={() => setTab("ai")}
          >
            AI 产业链
          </button>
        </div>
        <MarketTabs value={market} onChange={changeMarket} />

        {warningCount > 0 ? (
          <div className="data-warning" role="status">
            <TriangleAlert aria-hidden="true" size={17} />
            <span>部分数据使用缓存或暂不可用</span>
            <small>{warningCount} 项数据提示</small>
          </div>
        ) : null}
        {error && snapshot ? (
          <div className="data-warning" role="alert">
            <TriangleAlert aria-hidden="true" size={17} />
            <span>刷新失败，继续显示上次成功数据</span>
          </div>
        ) : null}

        {initialLoading && !snapshot ? (
          <ObservationLoading showRunner={showRunner} />
        ) : error && !snapshot ? (
          <div className="overview-error" role="alert">
            <TriangleAlert aria-hidden="true" size={22} />
            <div>
              <h2>全球市场数据暂时无法获取</h2>
              <p>{error}</p>
            </div>
            <button type="button" onClick={() => void load(true)}>
              <RotateCcw aria-hidden="true" size={16} />
              重新加载
            </button>
          </div>
        ) : snapshot ? (
          <>
            {tab === "global" ? (
              <div className="observation-tab-panel" role="tabpanel" aria-label="全球市场">
                <section className="observation-section">
                  <SectionHeading
                    title="全球宏观因子"
                    infoLabel="查看全球宏观因子的计算方法和来源"
                  >
                    <strong>来源</strong>
                    <p>布油、VIX 和美债来自 FRED；美元指数、黄金和白银来自新浪财经；市场指数来自腾讯财经、新浪和日韩公开行情回退源。</p>
                  </SectionHeading>
                  <div className="observation-value-grid">
                    {visibleMacroFactors.map((factor) => (
                      <ObservationCard key={factor.id} value={factor} />
                    ))}
                  </div>
                </section>

                <section className="observation-section">
                  <SectionHeading
                    title="全球产业数据"
                    infoLabel="查看全球产业数据的计算方法和来源"
                  >
                    <strong>市场权重</strong>
                    <p>常规产业按美股 35%、A股 30%、韩股 20%、日股 15% 建模；存储与 HBM 提高韩股权重。仅结构性纳入的市场会显示。</p>
                    <strong>成分权重</strong>
                    <p>核心标的权重为跟踪标的的两倍，单一标的最高 15%。覆盖不足 60% 时不输出指数值。</p>
                  </SectionHeading>
                  <div className="industry-index-grid global-industry-grid">
                    {visibleGlobalIndustries.map((industry) => (
                      <IndustryCard key={industry.id} industry={industry} onSelect={selectIndustry} />
                    ))}
                  </div>
                </section>
              </div>
            ) : (
              <div className="observation-tab-panel ai-chain-panel" role="tabpanel" aria-label="AI 产业链">
                <div className="ai-chain-heading">
                  <h2>AI 产业链指数</h2>
                  <InfoPopover label="查看 AI 产业链指数的计算方法和来源">
                    <strong>分类方法</strong>
                    <p>按算力芯片、存储系统、高速互联、服务器与网络、半导体制造、核心元件、数据中心基础设施、算力服务八类组织。</p>
                  </InfoPopover>
                </div>
                {visibleAiCategories.map((category) => (
                  <section className="ai-category-section" key={category.id}>
                    <header>
                      <h2>{category.name}</h2>
                    </header>
                    <div className="industry-index-grid">
                      {category.industries.map((industry) => (
                        <IndustryCard key={industry.id} industry={industry} onSelect={selectIndustry} />
                      ))}
                    </div>
                  </section>
                ))}
                {visibleAiCategories.length === 0 ? (
                  <div className="observation-empty-state" role="status">
                    <span>{observationMarketLabels[market]}暂无可展示的产业指数</span>
                    <button type="button" aria-label="刷新市场数据" onClick={() => void load(true)}>
                      <RotateCcw aria-hidden="true" size={16} />
                      刷新数据
                    </button>
                  </div>
                ) : null}
              </div>
            )}
          </>
        ) : null}
      </main>

      <IndustryDetailPanel
        summary={selectedIndustry}
        detail={displayedIndustryDetail}
        loading={industryLoading}
        error={industryError}
        onClose={closeIndustry}
      />
    </>
  );
}

export type { RadarBoardFilter } from "../components/market/BoardTable";
