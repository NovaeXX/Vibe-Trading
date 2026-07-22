import { readFileSync } from "node:fs";

import { describe, expect, it } from "vitest";

import type { KlineBar, KlineSignal } from "../../lib/api";
import {
  buildKlineSignalAnnotations,
  calculatePinchZoomRange,
  calculateMovingAverage,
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
