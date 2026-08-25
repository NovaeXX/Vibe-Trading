import type { QuantAccountKind, QuantAccountSummary as Account } from "../../lib/api";


const accountLabels: Record<QuantAccountKind, string> = {
  rsi: "RSI 反转",
  market_stabilization: "大盘企稳",
  composite_69: "69 复合评分",
};


function money(value: string | number | null): string {
  if (value === null) return "--";
  return new Intl.NumberFormat("zh-CN", {
    style: "currency", currency: "CNY", maximumFractionDigits: 0,
  }).format(Number(value));
}


export function AccountSummary({ account }: { account: Account }) {
  const equity = Number(account.equity ?? account.cash);
  const change = account.initialCash ? equity / Number(account.initialCash) - 1 : 0;
  return (
    <article className="quant-account-card" data-account={account.account}>
      <header><span>{accountLabels[account.account]}</span><small>{account.positionCount}/{account.maxPositions} 仓</small></header>
      <strong>{money(account.equity ?? account.cash)}</strong>
      <p data-movement={change >= 0 ? "up" : "down"}>{change >= 0 ? "+" : ""}{(change * 100).toFixed(2)}%</p>
      <footer><span>可用 {money(account.cash)}</span><span>今日买入 {account.dailyEntryCount}/{account.maxDailyEntries}</span></footer>
    </article>
  );
}

export { accountLabels };
