import type { SparklinePoint } from "../../lib/api";

interface SparklineProps {
  points: SparklinePoint[] | undefined;
  label: string;
}

export function Sparkline({ points, label }: SparklineProps) {
  if (!points || points.length < 2) {
    return <span className="sparkline-empty">加载中</span>;
  }
  const width = 104;
  const height = 28;
  const prices = points.map((point) => point.price);
  const minimum = Math.min(...prices);
  const maximum = Math.max(...prices);
  const range = maximum - minimum || 1;
  const line = prices
    .map((price, index) => {
      const x = (index / (prices.length - 1)) * width;
      const y = height - 2 - ((price - minimum) / range) * (height - 4);
      return `${x.toFixed(2)},${y.toFixed(2)}`;
    })
    .join(" ");
  const change = prices[prices.length - 1] - prices[0];

  return (
    <svg
      className={`sparkline ${change > 0 ? "is-up" : change < 0 ? "is-down" : "is-flat"}`}
      viewBox={`0 0 ${width} ${height}`}
      role="img"
      aria-label={`${label}当日分时走势`}
      preserveAspectRatio="none"
    >
      <polyline fill="none" points={line} vectorEffect="non-scaling-stroke" />
    </svg>
  );
}
