import type { KlineBar, KlineSignal, KlineSignalKind } from "../../lib/api";

export const MOVING_AVERAGE_PERIODS = [5, 10, 20, 30, 60] as const;

export const KLINE_INSIDE_ZOOM_OPTIONS = {
  zoomOnMouseWheel: true,
  moveOnMouseMove: true,
  moveOnMouseWheel: false,
  zoomLock: false,
  preventDefaultMouseMove: true,
} as const;

export interface KlineZoomRange {
  start: number;
  end: number;
}

export const PINCH_SCALE_DEAD_ZONE = 0.015;

function clamp(value: number, minimum: number, maximum: number): number {
  return Math.min(maximum, Math.max(minimum, value));
}

export function calculatePinchZoomRange(
  range: KlineZoomRange,
  scale: number,
  anchorRatio: number,
  minSpan = 2,
): KlineZoomRange {
  if (
    !Number.isFinite(scale)
    || scale <= 0
    || Math.abs(Math.log(scale)) < PINCH_SCALE_DEAD_ZONE
  ) {
    return range;
  }

  const start = clamp(range.start, 0, 100);
  const end = clamp(range.end, start, 100);
  const span = end - start;
  const nextSpan = clamp(span / scale, clamp(minSpan, 0, 100), 100);
  const anchor = clamp(anchorRatio, 0, 1);
  const anchorValue = start + span * anchor;
  let nextStart = anchorValue - nextSpan * anchor;
  let nextEnd = nextStart + nextSpan;

  if (nextStart < 0) {
    nextEnd -= nextStart;
    nextStart = 0;
  }
  if (nextEnd > 100) {
    nextStart -= nextEnd - 100;
    nextEnd = 100;
  }

  return {
    start: Number(clamp(nextStart, 0, 100).toFixed(4)),
    end: Number(clamp(nextEnd, 0, 100).toFixed(4)),
  };
}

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
  targetCoord: [number, number];
  labelCoord: [number, number];
  color: string;
  lineStyle: {
    color: string;
    type: "dashed";
    width: number;
    opacity: number;
  };
  label: {
    show: true;
    formatter: string;
    position: "start";
    color: string;
    fontSize: number;
    fontWeight: number;
    lineHeight: number;
    backgroundColor: string;
    padding: [number, number];
    borderRadius: number;
    borderWidth: 0;
    align: "left" | "center" | "right";
  };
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
  const firstVisibleIndex = Math.max(0, bars.length - 120);
  const visibleBars = bars.slice(firstVisibleIndex);
  const visibleHigh = visibleBars.length
    ? Math.max(...visibleBars.map((bar) => bar.high))
    : 0;
  const visibleLow = visibleBars.length
    ? Math.min(...visibleBars.map((bar) => bar.low))
    : 0;
  const visibleRange = Math.max(visibleHigh - visibleLow, 0.01);
  const candidates = signals.flatMap((signal) => {
    const index = indexByTimestamp.get(Date.parse(signal.timestamp));
    if (index === undefined || !Number.isFinite(signal.price)) return [];
    const label = signalLabels[signal.kind];
    const color = signalColors[signal.kind];
    const connectorGap = Math.max(visibleRange * 0.075, Math.abs(signal.price) * 0.012, 0.04);
    const align = index >= bars.length - 10
      ? "right" as const
      : index <= firstVisibleIndex + 10
        ? "left" as const
        : "center" as const;
    return [{
      name: label,
      targetCoord: [index, signal.price] as [number, number],
      labelCoord: [
        index,
        signal.position === "above"
          ? signal.price + connectorGap
          : signal.price - connectorGap,
      ] as [number, number],
      color,
      lineStyle: {
        color,
        type: "dashed" as const,
        width: 1.2,
        opacity: 0.86,
      },
      label: {
        show: true as const,
        formatter: label,
        position: "start" as const,
        color,
        fontSize: 10,
        fontWeight: 700,
        lineHeight: 14,
        backgroundColor: "rgba(4, 23, 25, 0.86)",
        padding: [3, 5] as [number, number],
        borderRadius: 3,
        borderWidth: 0 as const,
        align,
      },
    }];
  });
  const selected: KlineSignalAnnotation[] = [];
  for (let index = candidates.length - 1; index >= 0; index -= 1) {
    const candidate = candidates[index];
    if (
      selected.every(
        (item) => Math.abs(item.targetCoord[0] - candidate.targetCoord[0]) >= minBarGap,
      )
    ) {
      selected.push(candidate);
    }
    if (selected.length >= maxCount) break;
  }
  return selected.sort(
    (left, right) => left.targetCoord[0] - right.targetCoord[0],
  );
}
