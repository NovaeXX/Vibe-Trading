import type { QuantDashboard, QuantFill, QuantIntent } from "../../lib/api";
import { accountLabels } from "./AccountSummary";


export type QuantTab = "candidates" | "pending" | "positions" | "trades";

const tabs: Array<{ id: QuantTab; label: string }> = [
  { id: "candidates", label: "候选" },
  { id: "pending", label: "待处理" },
  { id: "positions", label: "持仓" },
  { id: "trades", label: "成交记录" },
];

function shortDate(value: string): string { return value.slice(0, 10); }

function intentState(intent: QuantIntent): string {
  if (intent.state === "deferred_exit") return "退出已触发，等待成交";
  if (intent.state === "blocked") return `成交受阻：${intent.reason}`;
  if (intent.state === "pending") return intent.side === "buy" ? "等待买入" : "等待卖出";
  if (intent.state === "expired") return "本交易日未成交";
  return "已成交";
}

function intentReason(intent: QuantIntent): string {
  if (intent.reason.includes("LIMIT_DOWN")) return "跌停受阻，等待可成交日";
  if (intent.reason.includes("LIMIT_UP")) return "涨停受阻，未虚构成交";
  if (intent.reason.includes("SUSPENDED")) return "停牌，未虚构成交";
  return intent.reason;
}

function fillSource(fill: QuantFill): string {
  const source = String(fill.provenance.source ?? "未知来源");
  return source.includes("tonghuasun_plugin") ? "同花顺插件 · 成交证据已冻结" : `${source} · 备用来源`;
}

function EmptyRows({ label }: { label: string }) {
  return <div className="quant-table-empty">暂无{label}</div>;
}

export function StrategyTable({ activeTab, onTabChange, dashboard }: {
  activeTab: QuantTab;
  onTabChange: (tab: QuantTab) => void;
  dashboard: QuantDashboard;
}) {
  const pending = [...dashboard.buyIntents, ...dashboard.pendingExits];
  return (
    <section className="quant-strategy-table" aria-label="量化策略明细">
      <div className="quant-tabs" role="tablist" aria-label="策略记录分类">
        {tabs.map((tab) => <button key={tab.id} type="button" role="tab" aria-selected={activeTab === tab.id} data-active={activeTab === tab.id} onClick={() => onTabChange(tab.id)}>{tab.label}</button>)}
      </div>
      <div className="quant-rows" role="tabpanel">
        {activeTab === "candidates" && (dashboard.candidates.length ? dashboard.candidates.map((item) => (
          <article className="quant-row" key={item.id}>
            <div><strong>{item.name}</strong><span>{item.fullCode}</span></div>
            <div><small>策略账户</small><span>{accountLabels[item.account]}</span></div>
            <div><small>信号日 / 来源</small><span>{item.signalDate} · 同花顺股票池 · 已冻结</span></div>
            <div><small>评分 / 原因</small><span>{item.score.toFixed(1)} · {item.reasons.join("；")}</span></div>
          </article>
        )) : <EmptyRows label="候选股票" />)}
        {activeTab === "pending" && (pending.length ? pending.map((item) => (
          <article className="quant-row" key={item.id} data-state={item.state}>
            <div><strong>{item.fullCode}</strong><span>{intentState(item)}</span></div>
            <div><small>策略账户</small><span>{accountLabels[item.account]}</span></div>
            <div><small>触发日 / 状态</small><span>{shortDate(item.triggerAt)} · 策略引擎已冻结</span></div>
            <div><small>原因</small><span>{intentReason(item)}</span></div>
          </article>
        )) : <EmptyRows label="待处理指令" />)}
        {activeTab === "positions" && (dashboard.positions.length ? dashboard.positions.map((item) => (
          <article className="quant-row" key={item.id}>
            <div><strong>{item.fullCode}</strong><span>{item.quantity} 股 · 可卖 {item.sellableQuantity} 股</span></div>
            <div><small>策略账户</small><span>{accountLabels[item.account]}</span></div>
            <div><small>买入日 / 来源</small><span>{item.entryTradeDate} · 模拟账本已冻结</span></div>
            <div><small>止损 / 止盈</small><span>{Number(item.stopPrice).toFixed(2)} / {Number(item.targetPrice).toFixed(2)}</span></div>
          </article>
        )) : <EmptyRows label="模拟持仓" />)}
        {activeTab === "trades" && (dashboard.trades.length ? dashboard.trades.map((item) => (
          <article className="quant-row" key={item.id}>
            <div><strong>{item.fullCode}</strong><span>{item.side === "buy" ? "模拟买入" : "模拟卖出"} {item.quantity} 股</span></div>
            <div><small>策略账户</small><span>{accountLabels[item.account]}</span></div>
            <div><small>成交日 / 来源</small><span>{item.tradeDate} · {fillSource(item)}</span></div>
            <div><small>价格 / 费用</small><span>{Number(item.price).toFixed(2)} / {Number(item.fee).toFixed(2)}</span></div>
          </article>
        )) : <EmptyRows label="模拟成交记录" />)}
      </div>
    </section>
  );
}
