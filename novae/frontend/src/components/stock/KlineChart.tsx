import { BarChart, CandlestickChart, LineChart } from "echarts/charts";
import {
  DataZoomComponent,
  GridComponent,
  LegendComponent,
  MarkLineComponent,
} from "echarts/components";
import { init, use, type EChartsType } from "echarts/core";
import { CanvasRenderer } from "echarts/renderers";
import { useEffect, useRef } from "react";

import type { KlineBar, KlineSignal } from "../../lib/api";
import {
  buildKlineSignalAnnotations,
  calculateMovingAverage,
  calculatePinchZoomRange,
  KLINE_INSIDE_ZOOM_OPTIONS,
  MOVING_AVERAGE_COLORS,
  MOVING_AVERAGE_PERIODS,
} from "./klineMath";

use([
  BarChart,
  CandlestickChart,
  LineChart,
  DataZoomComponent,
  GridComponent,
  LegendComponent,
  MarkLineComponent,
  CanvasRenderer,
]);

interface KlineChartProps {
  bars: KlineBar[];
  signals?: KlineSignal[];
}

interface PinchEventLike {
  pinchScale?: number;
  pinchX?: number;
  __ecRoamConsumed?: boolean;
}

function readInsideZoomRange(chart: EChartsType): { start: number; end: number } {
  const option = chart.getOption() as unknown as {
    dataZoom?: Array<{ start?: number; end?: number }>;
  };
  const zoom = option.dataZoom?.[0];
  return {
    start: typeof zoom?.start === "number" ? zoom.start : 0,
    end: typeof zoom?.end === "number" ? zoom.end : 100,
  };
}

function formatDay(value: string): string {
  const date = new Date(value);
  return new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Shanghai",
    month: "2-digit",
    day: "2-digit",
  }).format(date);
}


export function KlineChart({ bars, signals = [] }: KlineChartProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<EChartsType | null>(null);
  const barsLengthRef = useRef(bars.length);
  barsLengthRef.current = bars.length;

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;
    const chart = init(container, undefined, { renderer: "canvas" });
    chartRef.current = chart;
    const zr = chart.getZr();
    let accumulatedPinchScale = 1;
    let lastPinchAt = 0;
    const handlePinch = (rawEvent: unknown) => {
      const event = rawEvent as PinchEventLike;
      event.__ecRoamConsumed = true;
      const scale = event.pinchScale;
      if (typeof scale !== "number" || !Number.isFinite(scale) || scale <= 0) {
        return;
      }

      const now = performance.now();
      if (now - lastPinchAt > 240) accumulatedPinchScale = 1;
      lastPinchAt = now;
      accumulatedPinchScale *= scale;

      const plotWidth = Math.max(chart.getWidth() - 68, 1);
      const anchorRatio = Math.min(
        1,
        Math.max(0, ((event.pinchX ?? chart.getWidth() / 2) - 52) / plotWidth),
      );
      const currentRange = readInsideZoomRange(chart);
      const minSpan = Math.min(
        100,
        Math.max(1, 500 / Math.max(barsLengthRef.current, 1)),
      );
      const nextRange = calculatePinchZoomRange(
        currentRange,
        accumulatedPinchScale,
        anchorRatio,
        minSpan,
      );
      if (
        nextRange.start === currentRange.start
        && nextRange.end === currentRange.end
      ) {
        return;
      }

      accumulatedPinchScale = 1;
      chart.dispatchAction({
        type: "dataZoom",
        dataZoomIndex: 0,
        start: nextRange.start,
        end: nextRange.end,
      });
    };
    zr.on("pinch", handlePinch);
    const resize = () => chart.resize();
    const observer =
      typeof ResizeObserver === "undefined" ? null : new ResizeObserver(resize);
    observer?.observe(container);
    window.addEventListener("resize", resize);
    return () => {
      observer?.disconnect();
      window.removeEventListener("resize", resize);
      zr.off("pinch", handlePinch);
      chart.dispose();
      chartRef.current = null;
    };
  }, []);

  useEffect(() => {
    const chart = chartRef.current;
    if (!chart || bars.length === 0) return;
    const labels = bars.map((bar) => formatDay(bar.timestamp));
    const visibleBars = Math.min(120, bars.length);
    const visibleStart = Math.max(0, 100 - (visibleBars / bars.length) * 100);
    const movingAverageSeries = MOVING_AVERAGE_PERIODS.map((period, index) => ({
      name: `MA${period}`,
      type: "line" as const,
      data: calculateMovingAverage(bars, period),
      showSymbol: false,
      smooth: false,
      connectNulls: false,
      silent: true,
      lineStyle: {
        width: 1,
        color: MOVING_AVERAGE_COLORS[index],
      },
      z: 4,
    }));
    const compactSignals = chart.getWidth() <= 640;
    const signalAnnotations = buildKlineSignalAnnotations(bars, signals, {
      maxCount: compactSignals ? 4 : 8,
      minBarGap: compactSignals ? 26 : 7,
    });
    chart.setOption(
      {
        animation: false,
        backgroundColor: "transparent",
        textStyle: {
          color: "#f1f7f3",
          fontFamily: '"Manrope Variable", "PingFang SC", "Microsoft YaHei", sans-serif',
        },
        legend: {
          top: 4,
          left: 48,
          right: 12,
          data: MOVING_AVERAGE_PERIODS.map((period) => `MA${period}`),
          itemWidth: 17,
          itemHeight: 3,
          itemGap: 10,
          textStyle: { color: "#b8c8c3", fontSize: 10 },
        },
        grid: [
          { left: 52, right: 16, top: 42, height: "58%" },
          { left: 52, right: 16, top: "76%", height: "14%" },
        ],
        tooltip: {
          show: false,
        },
        xAxis: [
          {
            type: "category",
            data: labels,
            boundaryGap: true,
            axisLine: { lineStyle: { color: "#2a5450" } },
            axisTick: { lineStyle: { color: "#2a5450" } },
            axisLabel: {
              color: "#9aada8",
              fontSize: 10,
              interval: Math.max(0, Math.floor(visibleBars / 6) - 1),
            },
          },
          {
            type: "category",
            gridIndex: 1,
            data: labels,
            boundaryGap: true,
            axisLine: { lineStyle: { color: "#2a5450" } },
            axisLabel: { show: false },
          },
        ],
        yAxis: [
          {
            scale: true,
            splitLine: { lineStyle: { color: "#173b3b" } },
            axisLabel: { color: "#9aada8", fontSize: 10 },
          },
          {
            scale: true,
            gridIndex: 1,
            splitNumber: 2,
            splitLine: { show: false },
            axisLabel: {
              color: "#68817c",
              fontSize: 9,
              formatter: (value: number) => `${Math.round(value / 10_000)}万`,
            },
          },
        ],
        dataZoom: [
          {
            type: "inside",
            xAxisIndex: [0, 1],
            start: visibleStart,
            end: 100,
            ...KLINE_INSIDE_ZOOM_OPTIONS,
          },
        ],
        series: [
          {
            name: "日K线",
            type: "candlestick",
            silent: true,
            data: bars.map((bar) => [bar.open, bar.close, bar.low, bar.high]),
            itemStyle: {
              color: "#ff607d",
              color0: "#35d3a1",
              borderColor: "#ff607d",
              borderColor0: "#35d3a1",
            },
            markLine: {
              silent: true,
              animation: false,
              symbol: ["none", "circle"],
              symbolSize: [0, 5],
              data: signalAnnotations.map((annotation) => ([
                {
                  name: annotation.name,
                  coord: annotation.labelCoord,
                  symbol: "none",
                  lineStyle: annotation.lineStyle,
                  label: annotation.label,
                },
                {
                  coord: annotation.targetCoord,
                  symbol: "circle",
                  symbolSize: 5,
                  itemStyle: { color: annotation.color },
                  label: { show: false },
                },
              ])),
            },
          },
          ...movingAverageSeries,
          {
            name: "成交量",
            type: "bar",
            silent: true,
            xAxisIndex: 1,
            yAxisIndex: 1,
            data: bars.map((bar, index) => ({
              value: bar.volume,
              itemStyle: {
                color:
                  bar.close >= bar.open
                    ? "rgba(255, 96, 125, 0.5)"
                    : "rgba(53, 211, 161, 0.5)",
              },
              id: index,
            })),
            barWidth: "60%",
          },
        ],
      },
      true,
    );
  }, [bars, signals]);

  return (
    <div
      className="kline-chart"
      ref={containerRef}
      role="img"
      aria-label={`日K线，共 ${bars.length} 个交易日数据`}
    />
  );
}
