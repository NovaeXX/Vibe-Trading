import type { KlineBar } from "../../lib/api";

export function sanitizeKlineBars(bars: KlineBar[]): KlineBar[] {
  return bars.filter((bar) => {
    const prices = [bar.open, bar.high, bar.low, bar.close];
    const amountIsValid = bar.amount === null
      || (Number.isFinite(bar.amount) && bar.amount >= 0);
    return Number.isFinite(Date.parse(bar.timestamp))
      && prices.every((value) => Number.isFinite(value) && value > 0)
      && Number.isFinite(bar.volume)
      && bar.volume >= 0
      && amountIsValid
      && bar.high >= Math.max(bar.open, bar.close, bar.low)
      && bar.low <= Math.min(bar.open, bar.close, bar.high);
  });
}
