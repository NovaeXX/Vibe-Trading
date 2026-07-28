import { readFileSync } from "node:fs";

import { describe, expect, it } from "vitest";

import type { KlineBar, KlineSignal, TechnicalSnapshot } from "../../lib/api";
import {
  buildCandleGeometry,
  buildFibonacciGuidance,
  buildKlineSignalAnnotations,
  calculatePinchZoomRange,
  calculateMovingAverage,
  deriveCurrentFibonacciState,
  KLINE_INSIDE_ZOOM_OPTIONS,
  MOVING_AVERAGE_COLORS,
  MOVING_AVERAGE_PERIODS,
} from "./klineMath";

function makeBars(closes: number[]): KlineBar[] {
  return closes.map((close, index) => ({
    timestamp: `2026-01-${String(index + 1).padStart(2, "0")}T15:00:00+08:00`,
    open: close - 0.5,
    high: close + 1,
    low: close - 1,
    close,
    volume: 1_000 + index,
    amount: null,
  }));
}

describe("klineMath", () => {
  it("uses one exact horizontal center for the candle body and wick", () => {
    const geometry = buildCandleGeometry({
      centerX: 120,
      categoryWidth: 14,
      openY: 80,
      closeY: 64,
      lowY: 96,
      highY: 52,
    });

    expect(geometry.bodyWidth % 2).toBe(1);
    expect(geometry.wickX).toBe(120);
    expect(geometry.bodyX + geometry.bodyWidth / 2).toBe(geometry.wickX);
    expect(geometry.bodyTop).toBe(64);
    expect(geometry.bodyHeight).toBe(16);
  });

  it("derives the nearest Fibonacci support and resistance around the current price", () => {
    const technical: TechnicalSnapshot = {
      ma5: 130,
      ma10: 129,
      ma20: 128,
      atr14: 3,
      support: 99,
      resistance: 160,
      trend_score: 80,
      fibonacci_swing_low: 99,
      fibonacci_swing_high: 160,
      fibonacci_23_6: 145.6,
      fibonacci_38_2: 136.7,
      fibonacci_50: 129.5,
      fibonacci_61_8: 122.3,
      fibonacci_78_6: 112.05,
    };

    const guidance = buildFibonacciGuidance(technical, 130);

    expect(guidance?.zoneLow).toBe(122.3);
    expect(guidance?.zoneHigh).toBe(136.7);
    expect(guidance?.primarySupport).toEqual({ label: "50%", value: 129.5 });
    expect(guidance?.strongSupport).toEqual({ label: "61.8%", value: 122.3 });
    expect(guidance?.nearestResistance).toEqual({ label: "38.2%", value: 136.7 });
  });

  it("keeps support strictly below and resistance strictly above the current price", () => {
    const technical: TechnicalSnapshot = {
      ma5: 130,
      ma10: 129,
      ma20: 128,
      atr14: 3,
      support: 99,
      resistance: 160,
      trend_score: 80,
      fibonacci_swing_low: 99,
      fibonacci_swing_high: 160,
      fibonacci_23_6: 145.6,
      fibonacci_38_2: 136.7,
      fibonacci_50: 129.5,
      fibonacci_61_8: 122.3,
      fibonacci_78_6: 112.05,
    };

    const atLevel = buildFibonacciGuidance(technical, 129.5);
    expect(atLevel?.primarySupport).toEqual({ label: "61.8%", value: 122.3 });
    expect(atLevel?.nearestResistance).toEqual({ label: "38.2%", value: 136.7 });

    const crossedLevel = buildFibonacciGuidance(technical, 137);
    expect(crossedLevel?.primarySupport).toEqual({ label: "38.2%", value: 136.7 });
    expect(crossedLevel?.nearestResistance).toEqual({ label: "23.6%", value: 145.6 });

    expect(buildFibonacciGuidance(technical, 161)?.nearestResistance).toBeNull();
    expect(buildFibonacciGuidance(technical, 98)?.primarySupport).toBeNull();
  });

  it("keeps available support and resistance when one optional Fibonacci level is missing", () => {
    const technical: TechnicalSnapshot = {
      ma5: 130,
      ma10: 129,
      ma20: 128,
      atr14: 3,
      support: 99,
      resistance: 160,
      trend_score: 80,
      fibonacci_swing_low: 99,
      fibonacci_swing_high: 160,
      fibonacci_23_6: 145.6,
      fibonacci_38_2: null,
      fibonacci_50: 129.5,
      fibonacci_61_8: 122.3,
      fibonacci_78_6: 112.05,
    };

    const guidance = buildFibonacciGuidance(technical, 130);

    expect(guidance?.primarySupport).toEqual({ label: "50%", value: 129.5 });
    expect(guidance?.nearestResistance).toEqual({ label: "23.6%", value: 145.6 });
    expect(guidance?.zoneLow).toBeNull();
    expect(guidance?.zoneHigh).toBeNull();
  });

  it("does not reuse a stale Fibonacci state when the current price is invalid", () => {
    expect(deriveCurrentFibonacciState({
      technical: {
        ma5: 130,
        ma10: 129,
        ma20: 128,
        atr14: 3,
        support: 99,
        resistance: 160,
        trend_score: 80,
        fibonacci_state: "golden_pullback",
        fibonacci_swing_low: 99,
        fibonacci_swing_high: 160,
      },
      currentPrice: null,
    })).toBeNull();
  });

  it("re-evaluates the Fibonacci position with the live price and stable anchors", () => {
    const technical: TechnicalSnapshot = {
      ma5: 150,
      ma10: 145,
      ma20: 140,
      atr14: 3,
      support: 99,
      resistance: 160,
      trend_state: "bull",
      trend_score: 80,
      fibonacci_swing_low: 99,
      fibonacci_swing_high: 160,
      fibonacci_23_6: 145.6,
      fibonacci_38_2: 136.7,
      fibonacci_50: 129.5,
      fibonacci_61_8: 122.3,
      fibonacci_78_6: 112.05,
    };

    expect(deriveCurrentFibonacciState({ technical, currentPrice: 150 })).toBe(
      "shallow_pullback",
    );
    expect(deriveCurrentFibonacciState({ technical, currentPrice: 161 })).toBe(
      "breakout",
    );
    expect(
      deriveCurrentFibonacciState({
        technical: { ...technical, trend_state: "range" },
        currentPrice: 161,
      }),
    ).toBe("breakout");
    expect(
      deriveCurrentFibonacciState({
        technical: { ...technical, trend_state: "bear" },
        currentPrice: 98,
      }),
    ).toBe("invalidated");
  });

  it("uses the five expected daily moving-average periods", () => {
    expect(MOVING_AVERAGE_PERIODS).toEqual([5, 10, 20, 30, 60]);
  });

  it("uses the approved moving-average colors", () => {
    expect(MOVING_AVERAGE_COLORS).toEqual([
      "#F4F7F5",
      "#FFCB52",
      "#FF69B4",
      "#62D98C",
      "#4D9FFF",
    ]);
  });

  it("maps strategy signals to static labels near the matching daily bar", () => {
    const bars = makeBars([10, 11]);
    const signals: KlineSignal[] = [{
      timestamp: bars[1].timestamp,
      kind: "bull_confirmed",
      price: 11,
      position: "below",
    }];

    expect(buildKlineSignalAnnotations(bars, signals)).toEqual([
      expect.objectContaining({
        name: "多头确认",
        targetCoord: [1, 11],
        labelCoord: expect.any(Array),
        lineStyle: expect.objectContaining({ type: "dashed" }),
        label: expect.objectContaining({ borderWidth: 0 }),
      }),
    ]);
  });
  it("limits dense signal labels while keeping them separated", () => {
    const bars = makeBars(Array.from({ length: 20 }, (_, index) => 10 + index));
    const signals: KlineSignal[] = bars.map((bar, index) => ({
      timestamp: bar.timestamp,
      kind: index % 2 === 0 ? "bull_confirmed" : "trend_weakening",
      price: bar.close,
      position: index % 2 === 0 ? "below" : "above",
    }));
    const annotations = buildKlineSignalAnnotations(bars, signals, {
      maxCount: 3,
      minBarGap: 4,
    });

    expect(annotations).toHaveLength(3);
    expect(annotations.at(-1)?.targetCoord[0]).toBe(19);
    expect(annotations[1].targetCoord[0] - annotations[0].targetCoord[0]).toBeGreaterThanOrEqual(4);
    expect(annotations[2].targetCoord[0] - annotations[1].targetCoord[0]).toBeGreaterThanOrEqual(4);
  });

  it("shifts recent edge labels inward so their text remains visible", () => {
    const bars = makeBars(Array.from({ length: 40 }, (_, index) => 10 + index));
    const signal: KlineSignal = {
      timestamp: bars.at(-1)!.timestamp,
      kind: "pullback_warning",
      price: bars.at(-1)!.close,
      position: "above",
    };

    expect(buildKlineSignalAnnotations(bars, [signal])[0].label.align).toBe("right");
  });

  it("separates zoom and pan gestures across desktop and mobile", () => {
    expect(KLINE_INSIDE_ZOOM_OPTIONS).toMatchObject({
      zoomOnMouseWheel: true,
      moveOnMouseMove: true,
      moveOnMouseWheel: false,
      zoomLock: false,
      preventDefaultMouseMove: true,
    });
  });

  it("keeps the visible range fixed while two pinch points remain still", () => {
    expect(calculatePinchZoomRange(
      { start: 40, end: 100 },
      1,
      0.5,
    )).toEqual({ start: 40, end: 100 });

    expect(calculatePinchZoomRange(
      { start: 40, end: 100 },
      1.01,
      0.5,
    )).toEqual({ start: 40, end: 100 });
  });

  it("zooms around the pinch center only after a meaningful distance change", () => {
    expect(calculatePinchZoomRange(
      { start: 40, end: 100 },
      1.2,
      0.5,
    )).toEqual({ start: 45, end: 95 });
  });

  it("keeps the daily chart free of hover and tap overlays", () => {
    const source = readFileSync("src/components/stock/KlineChart.tsx", "utf8");

    expect(source).not.toContain("TooltipComponent");
    expect(source).toMatch(/tooltip:\s*\{\s*show:\s*false/);
    expect(source).toContain("MarkLineComponent");
    expect(source).not.toContain("MarkPointComponent");
  });

  it("draws custom centered candles with current-price support and resistance lines", () => {
    const source = readFileSync("src/components/stock/KlineChart.tsx", "utf8");

    expect(source).toContain("CustomChart");
    expect(source).toMatch(/type:\s*"custom"/);
    expect(source).toContain('name: "当前价"');
    expect(source).toContain("fibonacciGuidance?.primarySupport");
    expect(source).toContain("fibonacciGuidance?.nearestResistance");
    expect(source).not.toContain("MarkAreaComponent");
    expect(source).not.toContain("markArea:");
  });

  it("returns gaps until a complete window exists and then rolls forward", () => {
    expect(calculateMovingAverage(makeBars([10, 11, 12, 13, 14]), 3)).toEqual([
      null,
      null,
      11,
      12,
      13,
    ]);
  });
});
