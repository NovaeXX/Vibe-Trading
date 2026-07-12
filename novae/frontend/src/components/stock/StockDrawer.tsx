import { TriangleAlert, X } from "lucide-react";
import { lazy, Suspense, useEffect, useState } from "react";

import {
  getStockKline,
  type KlineLoader,
  type KlineSeries,
  type MarketQuote,
  type PotentialRow,
  type RadarRow,
} from "../../lib/api";
import { formatMarketCap, formatNumber, formatPct, movementClass } from "../../lib/format";

const KlineChart = lazy(() =>
  import("./KlineChart").then((module) => ({ default: module.KlineChart })),
);

export type StockDetailRow = RadarRow | PotentialRow;

const dimensionLabels: Record<string, string> = {
  momentum: "价格与成交动量",
  sector_strength: "板块强度",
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

interface StockDrawerProps {
  row: StockDetailRow | null;
  liveQuote?: MarketQuote;
  onClose: () => void;
  loadKline?: KlineLoader;
}

export function StockDrawer({
  row,
  liveQuote,
  onClose,
  loadKline = getStockKline,
}: StockDrawerProps) {
  const [activeTab, setActiveTab] = useState<"chart" | "score" | "risk">("chart");
  const [kline, setKline] = useState<KlineSeries | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!row) return;
    setActiveTab("chart");
    setKline(null);
    setError(null);
    const controller = new AbortController();
    setLoading(true);
    void loadKline(row.code, { signal: controller.signal })
      .then((result) => setKline(result))
      .catch((caught) => {
        if (!controller.signal.aborted) {
          setError(caught instanceof Error ? caught.message : "K 线暂不可用");
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [loadKline, row]);

  useEffect(() => {
    if (!row) return;
    const handleKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    document.addEventListener("keydown", handleKey);
    return () => document.removeEventListener("keydown", handleKey);
  }, [onClose, row]);

  if (!row) return null;
  const quote = liveQuote ?? row.quote;
  const isPotential = "fundamentals" in row;

  return (
    <div className="stock-drawer-layer">
      <button
        className="drawer-backdrop"
        type="button"
        aria-label="关闭股票详情"
        onClick={onClose}
      />
      <aside className="stock-drawer" role="dialog" aria-modal="true" aria-labelledby="stock-drawer-title">
        <header className="stock-drawer-header">
          <div>
            <span>{row.exchange} · {row.code}</span>
            <h2 id="stock-drawer-title">{row.name}</h2>
          </div>
          <div className="drawer-quote">
            <strong>{formatNumber(quote.price)}</strong>
            <span className={movementClass(quote.pct)}>{formatPct(quote.pct)}</span>
          </div>
          <button className="icon-button" type="button" aria-label="关闭股票详情" title="关闭" onClick={onClose}>
            <X aria-hidden="true" size={18} />
          </button>
        </header>

        <div className="drawer-summary-strip">
          <div><span>综合分</span><strong>{row.score.toFixed(2)}</strong></div>
          <div><span>确信度</span><strong>{row.confidence.toFixed(1)}</strong></div>
          <div><span>总市值</span><strong>{formatMarketCap(quote.market_cap)}</strong></div>
          <div><span>风险</span><strong data-risk={row.risk_gate}>{riskLabels[row.risk_gate]}</strong></div>
        </div>

        <div className="drawer-tabs" role="tablist" aria-label="股票详情视图">
          <button type="button" role="tab" aria-selected={activeTab === "chart"} onClick={() => setActiveTab("chart")}>1分钟K线</button>
          <button type="button" role="tab" aria-selected={activeTab === "score"} onClick={() => setActiveTab("score")}>评分拆解</button>
          <button type="button" role="tab" aria-selected={activeTab === "risk"} onClick={() => setActiveTab("risk")}>风险与缺失</button>
        </div>

        <div className="stock-drawer-body">
          {activeTab === "chart" ? (
            <section className="drawer-chart-panel" aria-label="1分钟K线">
              {loading ? <div className="drawer-loading" role="status">正在读取真实 K 线...</div> : null}
              {error ? (
                <div className="drawer-error" role="alert">
                  <TriangleAlert aria-hidden="true" size={18} />
                  <span>{error}</span>
                </div>
              ) : null}
              {kline ? (
                <Suspense fallback={<div className="drawer-loading" role="status">正在准备图表...</div>}>
                  <KlineChart bars={kline.bars} />
                </Suspense>
              ) : null}
              {isPotential ? (
                <p className="drawer-research-summary">{row.research_summary}</p>
              ) : (
                <div className="entry-plan-summary">
                  <span>当前入场状态</span>
                  <strong>{row.entry_plan.trigger}</strong>
                  <p>{row.entry_plan.rationale}</p>
                </div>
              )}
            </section>
          ) : null}

          {activeTab === "score" ? (
            <section className="score-breakdown" aria-label="评分拆解">
              {Object.entries(row.dimension_scores).map(([key, value]) => (
                <div key={key}>
                  <span>{dimensionLabels[key] ?? key}</span>
                  <div className="score-meter" aria-hidden="true">
                    <span style={{ width: `${value ?? 0}%` }} />
                  </div>
                  <strong>{value === null ? "缺失" : value.toFixed(1)}</strong>
                  <small>贡献 {row.contributions[key]?.toFixed(2) ?? "0.00"}</small>
                </div>
              ))}
            </section>
          ) : null}

          {activeTab === "risk" ? (
            <section className="drawer-risk-panel" aria-label="风险与缺失">
              <div>
                <h3>风险闸门</h3>
                {row.risk_flags.length ? (
                  <ul>{row.risk_flags.map((flag) => <li key={flag}>{flag}</li>)}</ul>
                ) : (
                  <p>当前已接入的风险项未发现异常。</p>
                )}
              </div>
              <div>
                <h3>缺失维度</h3>
                {row.missing_dimensions.length ? (
                  <ul>{row.missing_dimensions.map((item) => <li key={item}>{dimensionLabels[item] ?? item}：按 0 分处理</li>)}</ul>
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
                  <p>{row.historical.note}，样本数 {row.historical.sample_count}。</p>
                </div>
              )}
            </section>
          ) : null}
        </div>
      </aside>
    </div>
  );
}
