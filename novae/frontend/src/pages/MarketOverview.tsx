import { Cat, RotateCcw, TriangleAlert } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";

import {
  BoardTable,
  type RadarBoardFilter,
} from "../components/market/BoardTable";
import { IndexStrip } from "../components/market/IndexStrip";
import { MarketStatusBar } from "../components/market/MarketStatusBar";
import { SentimentPanel } from "../components/market/SentimentPanel";
import {
  getMarketOverview,
  type MarketOverviewLoader,
  type MarketOverviewPayload,
} from "../lib/api";

interface MarketOverviewProps {
  loadOverview?: MarketOverviewLoader;
  onOpenRadar?: (filter: RadarBoardFilter) => void;
  onOpenSettings?: () => void;
  refreshIntervalMs?: number;
}

function OverviewLoading({ showRunner }: { showRunner: boolean }) {
  return (
    <div className="overview-loading" role="status" aria-label="正在加载市场数据">
      <div className="loading-lines" aria-hidden="true">
        <span />
        <span />
        <span />
      </div>
      {showRunner && (
        <div className="cat-runner" aria-hidden="true">
          <span className="cat-track" />
          <Cat className="running-cat" size={28} strokeWidth={1.8} />
        </div>
      )}
    </div>
  );
}

export function MarketOverview({
  loadOverview = getMarketOverview,
  onOpenRadar,
  onOpenSettings,
  refreshIntervalMs = 30_000,
}: MarketOverviewProps) {
  const [overview, setOverview] = useState<MarketOverviewPayload | null>(null);
  const [initialLoading, setInitialLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [showRunner, setShowRunner] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const overviewRef = useRef<MarketOverviewPayload | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const requestIdRef = useRef(0);

  const load = useCallback(
    async (force: boolean) => {
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;
      const requestId = ++requestIdRef.current;
      if (overviewRef.current === null) setInitialLoading(true);
      setRefreshing(true);

      try {
        const next = await loadOverview({ force, signal: controller.signal });
        if (requestId !== requestIdRef.current) return;
        overviewRef.current = next;
        setOverview(next);
        setError(null);
      } catch (caught) {
        if (controller.signal.aborted || requestId !== requestIdRef.current) return;
        setError(caught instanceof Error ? caught.message : "市场数据暂时无法获取");
      } finally {
        if (requestId === requestIdRef.current) {
          setInitialLoading(false);
          setRefreshing(false);
        }
      }
    },
    [loadOverview],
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

  const hasStaleData =
    overview?.meta.cache_state === "stale" ||
    overview?.meta.cache_state === "unavailable" ||
    Object.values(overview?.sections ?? {}).some(
      (state) => state === "stale" || state === "unavailable",
    );

  return (
    <>
      <MarketStatusBar
        meta={overview?.meta ?? null}
        dataMode={overview?.data_mode ?? null}
        refreshing={refreshing}
        onRefresh={() => void load(true)}
        onOpenSettings={onOpenSettings}
      />

      <main className="workspace-content market-overview-page">
        <header className="overview-heading">
          <div>
            <p>当前位置</p>
            <h1>市场总览</h1>
          </div>
          <div className="overview-date">
            <span>数据日期</span>
            <strong>{overview?.meta.trade_date ?? "--"}</strong>
          </div>
        </header>

        {hasStaleData && (
          <div className="data-warning" role="alert">
            <TriangleAlert aria-hidden="true" size={17} />
            <span>部分数据可能已过期</span>
            {overview?.meta.warnings.length ? (
              <small>数据源异常 {overview.meta.warnings.length} 项</small>
            ) : null}
          </div>
        )}

        {error && overview && (
          <div className="data-warning" role="alert">
            <TriangleAlert aria-hidden="true" size={17} />
            <span>刷新失败，正在显示上次数据</span>
          </div>
        )}

        {initialLoading && !overview ? (
          <OverviewLoading showRunner={showRunner} />
        ) : error && !overview ? (
          <div className="overview-error" role="alert">
            <TriangleAlert aria-hidden="true" size={22} />
            <div>
              <h2>市场数据暂时无法获取</h2>
              <p>{error}</p>
            </div>
            <button type="button" onClick={() => void load(true)}>
              <RotateCcw aria-hidden="true" size={16} />
              重新加载
            </button>
          </div>
        ) : overview ? (
          <div className="overview-sections">
            <IndexStrip quotes={overview.indices} state={overview.sections.indices} />
            <SentimentPanel
              data={overview.sentiment}
              state={overview.sections.sentiment}
            />
            <div className="board-grid">
              <BoardTable
                title="行业轮动"
                eyebrow="涨幅排序"
                unavailableText="行业板块暂不可用"
                rows={overview.industries}
                state={overview.sections.industries}
                onSelect={onOpenRadar}
              />
              <BoardTable
                title="概念热度"
                eyebrow="主题方向"
                unavailableText="概念板块暂不可用"
                rows={overview.concepts}
                state={overview.sections.concepts}
                onSelect={onOpenRadar}
              />
            </div>
          </div>
        ) : null}
      </main>
    </>
  );
}

export type { RadarBoardFilter };
