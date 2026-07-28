import { render } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const chart = vi.hoisted(() => ({
  dispatchAction: vi.fn(),
  dispose: vi.fn(),
  getOption: vi.fn(),
  getWidth: vi.fn(() => 800),
  getZr: vi.fn(() => ({
    off: vi.fn(),
    on: vi.fn(),
  })),
  resize: vi.fn(),
  setOption: vi.fn(),
}));

vi.mock("echarts/charts", () => ({
  BarChart: {},
  CustomChart: {},
  LineChart: {},
}));

vi.mock("echarts/components", () => ({
  DataZoomComponent: {},
  GridComponent: {},
  LegendComponent: {},
  MarkLineComponent: {},
}));

vi.mock("echarts/core", () => ({
  init: vi.fn(() => chart),
  use: vi.fn(),
}));

vi.mock("echarts/renderers", () => ({
  CanvasRenderer: {},
}));

import { KlineChart } from "./KlineChart";

describe("KlineChart", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    chart.getOption.mockReturnValue(undefined);
  });

  it("renders its initial option before ECharts has an existing option", () => {
    expect(() =>
      render(
        <KlineChart
          bars={[
            {
              timestamp: "2026-07-28T15:00:00+08:00",
              open: 10,
              close: 10.5,
              high: 10.8,
              low: 9.9,
              volume: 100_000,
              amount: 1_025_000,
            },
          ]}
          currentPrice={10.6}
          signals={[
            {
              timestamp: "2026-07-28T15:00:00+08:00",
              kind: "bull_confirmed",
              price: 10.5,
              position: "below",
            },
          ]}
          technical={{
            ma5: 10.4,
            ma10: 10.2,
            ma20: 10,
            atr14: 0.5,
            support: 9,
            resistance: 12,
            trend_score: 70,
            fibonacci_swing_low: 9,
            fibonacci_swing_high: 12,
            fibonacci_23_6: 11.29,
            fibonacci_38_2: 10.85,
            fibonacci_50: 10.5,
            fibonacci_61_8: 10.15,
            fibonacci_78_6: 9.64,
          }}
        />,
      ),
    ).not.toThrow();

    expect(chart.setOption).toHaveBeenCalledOnce();
    const option = chart.setOption.mock.calls[0][0] as {
      dataZoom: Array<{ start: number; end: number }>;
      series: Array<{
        name: string;
        markArea?: unknown;
        markLine?: {
          data: Array<{
            name: string;
            yAxis: number;
            label: { position: string };
          }>;
        };
      }>;
    };
    expect(option.dataZoom[0]).toMatchObject({ start: 0, end: 100 });
    const priceReference = option.series.find(
      (series) => series.name === "价格参考",
    );
    expect(priceReference?.markArea).toBeUndefined();
    expect(priceReference?.markLine?.data).toEqual([
      expect.objectContaining({
        name: "当前价",
        yAxis: 10.6,
        label: expect.objectContaining({ position: "insideStartTop" }),
      }),
      expect.objectContaining({
        name: "支撑 50%",
        yAxis: 10.5,
        label: expect.objectContaining({ position: "insideEndBottom" }),
      }),
      expect.objectContaining({
        name: "压力 38.2%",
        yAxis: 10.85,
        label: expect.objectContaining({ position: "insideEndTop" }),
      }),
    ]);
    expect(option.series).toEqual(
      expect.arrayContaining([
        expect.objectContaining({ name: "价格参考" }),
        expect.objectContaining({ name: "日K线" }),
        expect.objectContaining({
          name: "信号参考",
          markLine: expect.any(Object),
        }),
        expect.objectContaining({ name: "MA5" }),
      ]),
    );
  });
});
