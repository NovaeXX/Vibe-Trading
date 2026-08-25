import { FlaskConical, RefreshCw, TriangleAlert } from "lucide-react";
import { useEffect, useState } from "react";

import { AccountSummary } from "../components/quant/AccountSummary";
import { SourceHealth } from "../components/quant/SourceHealth";
import { StrategyTable, type QuantTab } from "../components/quant/StrategyTable";
import {
  getQuantDashboard,
  type QuantDashboard,
  type QuantDashboardLoader,
  type QuantMoney,
} from "../lib/api";


function percent(value: QuantMoney): string {
  return `${(Number(value) * 100).toFixed(2)}%`;
}


export function QuantStrategyPage({
  loadDashboard = getQuantDashboard,
}: { loadDashboard?: QuantDashboardLoader }) {
  const [dashboard, setDashboard] = useState<QuantDashboard | null>(null);
  const [activeTab, setActiveTab] = useState<QuantTab>("pending");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [refreshKey, setRefreshKey] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    void loadDashboard({ signal: controller.signal })
      .then(setDashboard)
      .catch((caught) => {
        if (!controller.signal.aborted) {
          setError(caught instanceof Error ? caught.message : "量化模拟数据读取失败");
        }
      })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [loadDashboard, refreshKey]);

  if (loading && dashboard === null) {
    return <main className="workspace-content quant-workspace"><div className="quant-page-state" role="status">正在读取模拟账本…</div></main>;
  }
  if (error && dashboard === null) {
    return <main className="workspace-content quant-workspace"><div className="quant-page-state is-error"><TriangleAlert aria-hidden="true" /><strong>量化工作区暂不可用</strong><span>{error}</span><button type="button" onClick={() => setRefreshKey((value) => value + 1)}>重试</button></div></main>;
  }
  if (dashboard === null) return null;

  return (
    <main className="workspace-content quant-workspace">
      <header className="quant-heading">
        <div><span className="quant-eyebrow"><FlaskConical aria-hidden="true" size={15} /> 影子运行</span><h1>A股量化模拟</h1><p>模拟交易，不代表真实持仓</p></div>
        <button className="quant-refresh" type="button" aria-label="刷新量化模拟" onClick={() => setRefreshKey((value) => value + 1)} disabled={loading}><RefreshCw aria-hidden="true" size={17} />刷新</button>
      </header>

      <SourceHealth health={dashboard.sourceHealth} />

      <section className="quant-account-grid" aria-label="策略账户">
        {dashboard.accounts.map((account) => <AccountSummary key={account.account} account={account} />)}
      </section>

      <StrategyTable activeTab={activeTab} onTabChange={setActiveTab} dashboard={dashboard} />

      <section className="quant-performance" aria-label="策略表现">
        <header><div><small>策略版本</small><strong>{dashboard.strategyVersion}</strong></div><span>截至 {dashboard.performance.asOf ?? "暂无净值日"}</span></header>
        <dl>
          <div><dt>累计净值</dt><dd>{Number(dashboard.performance.netValue).toFixed(4)}</dd></div>
          <div><dt>最大回撤</dt><dd>{percent(dashboard.performance.maxDrawdown)}</dd></div>
          <div><dt>已完成胜率</dt><dd>{percent(dashboard.performance.realizedWinRate)}</dd></div>
          <div><dt>已完成交易</dt><dd>{dashboard.performance.realizedTrades}</dd></div>
          <div><dt>插件覆盖</dt><dd>{percent(dashboard.performance.pluginCoverage)}</dd></div>
          <div><dt>备用源覆盖</dt><dd>{percent(dashboard.performance.fallbackCoverage)}</dd></div>
        </dl>
      </section>
    </main>
  );
}
