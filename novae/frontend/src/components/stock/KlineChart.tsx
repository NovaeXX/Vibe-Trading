import { BarChart, CandlestickChart } from "echarts/charts";
import {
  DataZoomComponent,
  GridComponent,
  TooltipComponent,
} from "echarts/components";
import { init, use, type EChartsType } from "echarts/core";
import { CanvasRenderer } from "echarts/renderers";
import { useEffect, useRef } from "react";

import type { KlineBar } from "../../lib/api";

use([
  BarChart,
  CandlestickChart,
  DataZoomComponent,
  GridComponent,
  TooltipComponent,
  CanvasRenderer,
]);

interface KlineChartProps {
  bars: KlineBar[];
}

function formatMinute(value: string): string {
  const date = new Date(value);
  return new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Shanghai",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(date);
}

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
    const labels = bars.map((bar) => formatMinute(bar.timestamp));
    const visibleStart = Math.max(0, 100 - (80 / bars.length) * 100);
    chart.setOption(
      {
        animation: false,
        grid: [
          { left: 52, right: 16, top: 18, height: "63%" },
          { left: 52, right: 16, top: "76%", height: "14%" },
        ],
        tooltip: {
          trigger: "axis",
          axisPointer: { type: "cross" },
          borderColor: "#c7ccd4",
          backgroundColor: "rgba(255,255,255,.98)",
          textStyle: { color: "#343a44", fontSize: 12 },
        },
        xAxis: [
          {
            type: "category",
            data: labels,
            boundaryGap: true,
            axisLine: { lineStyle: { color: "#c7ccd4" } },
            axisLabel: { color: "#667085", fontSize: 10, interval: 39 },
          },
          {
            type: "category",
            gridIndex: 1,
            data: labels,
            boundaryGap: true,
            axisLine: { lineStyle: { color: "#c7ccd4" } },
            axisLabel: { show: false },
          },
        ],
        yAxis: [
          {
            scale: true,
            splitLine: { lineStyle: { color: "#eceef1" } },
            axisLabel: { color: "#667085", fontSize: 10 },
          },
          {
            scale: true,
            gridIndex: 1,
            splitNumber: 2,
            splitLine: { show: false },
            axisLabel: {
              color: "#8a919d",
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
            borderColor: "#dfe2e7",
            fillerColor: "rgba(189,48,43,.08)",
            handleStyle: { color: "#bd302b", borderColor: "#bd302b" },
            textStyle: { color: "#667085", fontSize: 9 },
          },
        ],
        series: [
          {
            name: "1分钟K线",
            type: "candlestick",
            data: bars.map((bar) => [bar.open, bar.close, bar.low, bar.high]),
            itemStyle: {
              color: "#bd302b",
              color0: "#167a55",
              borderColor: "#bd302b",
              borderColor0: "#167a55",
            },
          },
          {
            name: "成交量",
            type: "bar",
            xAxisIndex: 1,
            yAxisIndex: 1,
            data: bars.map((bar, index) => ({
              value: bar.volume,
              itemStyle: {
                color: bar.close >= bar.open ? "rgba(189,48,43,.55)" : "rgba(22,122,85,.55)",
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
      aria-label={`1分钟K线，共 ${bars.length} 个数据点`}
    />
  );
}
