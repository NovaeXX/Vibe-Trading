import type { KlineBar } from "../../lib/api";

export const MOVING_AVERAGE_PERIODS = [5, 10, 20, 30, 60, 200] as const;

export function calculateMovingAverage(
  bars: KlineBar[],
  period: number,
): Array<number | null> {
  if (!Number.isInteger(period) || period <= 0) {
    throw new Error("均线周期必须是正整数");
  }

  let sum = 0;
  return bars.map((bar, index) => {
    sum += bar.close;
    if (index >= period) sum -= bars[index - period].close;
    if (index < period - 1) return null;
    return Number((sum / period).toFixed(4));
  });
}
