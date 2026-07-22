import type { KlineBar, KlineSignal, KlineSignalKind } from "../../lib/api";

export const MOVING_AVERAGE_PERIODS = [5, 10, 20, 30, 60] as const;

export const KLINE_INSIDE_ZOOM_OPTIONS = {
  zoomOnMouseWheel: true,
  moveOnMouseMove: true,
  moveOnMouseWheel: false,
  zoomLock: false,
  preventDefaultMouseMove: true,
} as const;

export const MOVING_AVERAGE_COLORS = [
  "#F4F7F5",
  "#FFCB52",
  "#FF69B4",
  "#62D98C",
  "#4D9FFF",
] as const;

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

const signalLabels: Record<KlineSignalKind, string> = {
  trend_stabilizing: "趋势企稳",
  bull_confirmed: "多头确认",
  pullback_warning: "警惕回撤",
  trend_weakening: "趋势转弱",
};

const signalColors: Record<KlineSignalKind, string> = {
  trend_stabilizing: "#A7FF3F",
  bull_confirmed: "#62D98C",
  pullback_warning: "#FFCB52",
  trend_weakening: "#FF607D",
};

export interface KlineSignalAnnotation {
  name: string;
  coord: [number, number];
  value: string;
  symbol: "roundRect";
  symbolSize: [number, number];
  symbolOffset: [number, number];
  itemStyle: { color: string; borderColor: string; borderWidth: number };
  label: { show: true; color: string; fontSize: number; fontWeight: number };
}

export interface KlineSignalLayoutOptions {
  maxCount?: number;
  minBarGap?: number;
}

export function buildKlineSignalAnnotations(
  bars: KlineBar[],
  signals: KlineSignal[],
  options: KlineSignalLayoutOptions = {},
): KlineSignalAnnotation[] {
  const maxCount = Math.max(1, options.maxCount ?? 8);
  const minBarGap = Math.max(0, options.minBarGap ?? 6);
  const indexByTimestamp = new Map(
    bars.map((bar, index) => [Date.parse(bar.timestamp), index]),
  );
  const candidates = signals.flatMap((signal) => {
    const index = indexByTimestamp.get(Date.parse(signal.timestamp));
    if (index === undefined || !Number.isFinite(signal.price)) return [];
    const label = signalLabels[signal.kind];
    const color = signalColors[signal.kind];
    const firstVisibleIndex = Math.max(0, bars.length - 120);
    const horizontalOffset = bars.length < 30
      ? 0
      : index >= bars.length - 10
        ? -24
        : index <= firstVisibleIndex + 10
          ? 24
          : 0;
    return [{
      name: label,
      coord: [index, signal.price] as [number, number],
      value: label,
      symbol: "roundRect" as const,
      symbolSize: [64, 20] as [number, number],
      symbolOffset: [
        horizontalOffset,
        signal.position === "above" ? -18 : 18,
      ] as [number, number],
      itemStyle: {
        color: "#082726",
        borderColor: color,
        borderWidth: 1,
      },
      label: {
        show: true as const,
        color,
        fontSize: 9,
        fontWeight: 700,
      },
    }];
  });
  const selected: KlineSignalAnnotation[] = [];
  for (let index = candidates.length - 1; index >= 0; index -= 1) {
    const candidate = candidates[index];
    if (selected.every((item) => Math.abs(item.coord[0] - candidate.coord[0]) >= minBarGap)) {
      selected.push(candidate);
    }
    if (selected.length >= maxCount) break;
  }
  return selected.sort((left, right) => left.coord[0] - right.coord[0]);
}
