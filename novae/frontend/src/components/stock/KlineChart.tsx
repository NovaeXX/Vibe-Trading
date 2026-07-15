import { BarChart, CandlestickChart, LineChart } from "echarts/charts";
import {
  DataZoomComponent,
  GridComponent,
  LegendComponent,
  TooltipComponent,
} from "echarts/components";
import { init, use, type EChartsType } from "echarts/core";
import { CanvasRenderer } from "echarts/renderers";
import { useEffect, useRef } from "react";

import type { KlineBar } from "../../lib/api";
import { calculateMovingAverage, MOVING_AVERAGE_PERIODS } from "./klineMath";

use([
  BarChart,
  CandlestickChart,
  LineChart,
  DataZoomComponent,
  GridComponent,
  LegendComponent,
  TooltipComponent,
  CanvasRenderer,
]);

interface KlineChartProps {
  bars: KlineBar[];
}

function formatDay(value: string): string {
  const date = new Date(value);
  return new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Shanghai",
    month: "2-digit",
    day: "2-digit",
  }).format(date);
}

const movingAverageColors = [
  "#a7ff3f",
  "#ffcb52",
  "#5cc8ff",
  "#ff7aa8",
  "#d6a4ff",
  "#dce8e4",
];

export function KlineChart({ bars }: KlineChartProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<EChartsType | null>(null);

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;
    const chart = init(container, undefined, { renderer: "canvas" });
    chartRef.current = chart;
    const resize = () => chart.resize();
    const observer =
      typeof ResizeObserver === "undefined" ? null : new ResizeObserver(resize);
    observer?.observe(container);
    window.addEventListener("resize", resize);
    return () => {
      observer?.disconnect();
      window.removeEventListener("resize", resize);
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
      lineStyle: {
        width: period === 200 ? 1.4 : 1,
        color: movingAverageColors[index],
      },
      emphasis: { focus: "series" as const },
      z: 4,
    }));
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
          trigger: "axis",
          axisPointer: {
            type: "cross",
            lineStyle: { color: "#a7ff3f", opacity: 0.55 },
            crossStyle: { color: "#a7ff3f", opacity: 0.55 },
            label: { color: "#153000", backgroundColor: "#a7ff3f" },
          },
          borderColor: "#2a5450",
          backgroundColor: "rgba(8, 35, 36, 0.98)",
          textStyle: { color: "#f1f7f3", fontSize: 12 },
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
          { type: "inside", xAxisIndex: [0, 1], start: visibleStart, end: 100 },
          {
            type: "slider",
            xAxisIndex: [0, 1],
            bottom: 2,
            height: 15,
            start: visibleStart,
            end: 100,
            showDetail: false,
            borderColor: "#173b3b",
            backgroundColor: "#061b1c",
            fillerColor: "rgba(167, 255, 63, 0.1)",
            dataBackground: {
              lineStyle: { color: "#2a5450" },
              areaStyle: { color: "#0d3231" },
            },
            selectedDataBackground: {
              lineStyle: { color: "#a7ff3f" },
              areaStyle: { color: "rgba(167, 255, 63, 0.12)" },
            },
            handleStyle: { color: "#a7ff3f", borderColor: "#a7ff3f" },
            moveHandleStyle: { color: "#2a5450" },
            emphasis: {
              handleStyle: { color: "#d5ff8a", borderColor: "#d5ff8a" },
              moveHandleStyle: { color: "#a7ff3f" },
            },
            textStyle: { color: "#9aada8", fontSize: 9 },
          },
        ],
        series: [
          {
            name: "日K线",
            type: "candlestick",
            data: bars.map((bar) => [bar.open, bar.close, bar.low, bar.high]),
            itemStyle: {
              color: "#ff607d",
              color0: "#35d3a1",
              borderColor: "#ff607d",
              borderColor0: "#35d3a1",
            },
          },
          ...movingAverageSeries,
          {
            name: "成交量",
            type: "bar",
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
  }, [bars]);

  return (
    <div
      className="kline-chart"
      ref={containerRef}
      role="img"
      aria-label={`日K线，共 ${bars.length} 个交易日数据`}
    />
  );
}
