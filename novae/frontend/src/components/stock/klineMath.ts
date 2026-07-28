import type {
  KlineBar,
  KlineSignal,
  KlineSignalKind,
  TechnicalSnapshot,
} from "../../lib/api";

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

export interface CandleGeometryInput {
  centerX: number;
  categoryWidth: number;
  openY: number;
  closeY: number;
  lowY: number;
  highY: number;
}

export interface CandleGeometry {
  wickX: number;
  wickTop: number;
  wickBottom: number;
  bodyX: number;
  bodyTop: number;
  bodyWidth: number;
  bodyHeight: number;
}

export interface FibonacciPriceReference {
  label: string;
  value: number;
}

export interface FibonacciGuidance {
  swingLow: number;
  swingHigh: number;
  zoneLow: number | null;
  zoneHigh: number | null;
  levels: FibonacciPriceReference[];
  primarySupport: FibonacciPriceReference | null;
  strongSupport: FibonacciPriceReference | null;
  nearestResistance: FibonacciPriceReference | null;
}

export type FibonacciPosition =
  NonNullable<TechnicalSnapshot["fibonacci_state"]>;

export interface CurrentFibonacciStateInput {
  technical: TechnicalSnapshot;
  currentPrice: number | null | undefined;
}

export const PINCH_SCALE_DEAD_ZONE = 0.015;

function clamp(value: number, minimum: number, maximum: number): number {
  return Math.min(maximum, Math.max(minimum, value));
}

export function buildCandleGeometry(input: CandleGeometryInput): CandleGeometry {
  const rawWidth = Math.max(1, Math.floor(input.categoryWidth * 0.58));
  const bodyWidth = rawWidth % 2 === 0 ? Math.max(1, rawWidth - 1) : rawWidth;
  const bodyTop = Math.min(input.openY, input.closeY);
  return {
    wickX: input.centerX,
    wickTop: Math.min(input.highY, input.lowY),
    wickBottom: Math.max(input.highY, input.lowY),
    bodyX: input.centerX - bodyWidth / 2,
    bodyTop,
    bodyWidth,
    bodyHeight: Math.max(1, Math.abs(input.closeY - input.openY)),
  };
}

function validReference(
  label: string,
  value: number | null | undefined,
): FibonacciPriceReference | null {
  return typeof value === "number" && Number.isFinite(value) && value > 0
    ? { label, value }
    : null;
}

export function buildFibonacciGuidance(
  technical: TechnicalSnapshot | null | undefined,
  currentPrice: number | null | undefined,
): FibonacciGuidance | null {
  const swingLow = technical?.fibonacci_swing_low;
  const swingHigh = technical?.fibonacci_swing_high;
  if (
    !technical
    || typeof currentPrice !== "number"
    || !Number.isFinite(currentPrice)
    || currentPrice <= 0
    || typeof swingLow !== "number"
    || !Number.isFinite(swingLow)
    || typeof swingHigh !== "number"
    || !Number.isFinite(swingHigh)
    || swingHigh <= swingLow
  ) {
    return null;
  }

  const levels = [
    validReference("波段低点", technical.fibonacci_swing_low),
    validReference("78.6%", technical.fibonacci_78_6),
    validReference("61.8%", technical.fibonacci_61_8),
    validReference("50%", technical.fibonacci_50),
    validReference("38.2%", technical.fibonacci_38_2),
    validReference("23.6%", technical.fibonacci_23_6),
    validReference("波段高点", technical.fibonacci_swing_high),
  ]
    .filter((item): item is FibonacciPriceReference => item !== null)
    .sort((left, right) => left.value - right.value)
    .filter(
      (item, index, values) =>
        index === 0 || Math.abs(item.value - values[index - 1].value) > 0.0001,
    );
  const priceTolerance = Math.max(Math.abs(currentPrice) * 1e-8, 1e-8);
  const supports = levels
    .filter((item) => item.value < currentPrice - priceTolerance)
    .sort((left, right) => right.value - left.value);
  const resistances = levels
    .filter((item) => item.value > currentPrice + priceTolerance)
    .sort((left, right) => left.value - right.value);
  const zoneValues = [
    validReference("38.2%", technical.fibonacci_38_2),
    validReference("61.8%", technical.fibonacci_61_8),
  ];
  const hasCompleteZone = zoneValues.every(
    (item): item is FibonacciPriceReference => item !== null,
  );

  return {
    swingLow,
    swingHigh,
    zoneLow: hasCompleteZone ? Math.min(zoneValues[0].value, zoneValues[1].value) : null,
    zoneHigh: hasCompleteZone ? Math.max(zoneValues[0].value, zoneValues[1].value) : null,
    levels,
    primarySupport: supports[0] ?? null,
    strongSupport: supports[1] ?? null,
    nearestResistance: resistances[0] ?? null,
  };
}

export function deriveCurrentFibonacciState({
  technical,
  currentPrice,
}: CurrentFibonacciStateInput): FibonacciPosition | null {
  const low = technical.fibonacci_swing_low;
  const high = technical.fibonacci_swing_high;
  if (
    typeof currentPrice !== "number"
    || !Number.isFinite(currentPrice)
    || typeof low !== "number"
    || typeof high !== "number"
    || high <= low
  ) {
    return null;
  }
  if (!technical.trend_state) return technical.fibonacci_state ?? null;
  if (currentPrice >= high) return "breakout";
  if (currentPrice < low) return "invalidated";
  if (technical.trend_state === "bear") return "bear_rebound";

  const retracement = (high - currentPrice) / (high - low);
  if (retracement <= 0.382) return "shallow_pullback";
  if (retracement <= 0.618) return "golden_pullback";
  if (retracement <= 0.786) return "deep_pullback";
  return "invalidated";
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
