import { Cat, ChartNoAxesCombined, ScanSearch } from "lucide-react";

interface NovaeScoutLoaderProps {
  label: string;
  animated?: boolean;
  className?: string;
}

export function NovaeScoutLoader({
  label,
  animated = true,
  className = "",
}: NovaeScoutLoaderProps) {
  return (
    <div
      className={`novae-scout-loader ${className}`.trim()}
      data-animated={String(animated)}
      role="status"
      aria-label={label}
    >
      <div className="novae-scout-stage" aria-hidden="true">
        <ScanSearch className="novae-scout-scan" size={25} strokeWidth={1.7} />
        <Cat className="novae-scout-cat" size={36} strokeWidth={1.8} />
        <ChartNoAxesCombined className="novae-scout-chart" size={26} strokeWidth={1.7} />
      </div>
      <div className="novae-scout-copy">
        <strong>NOVAE 正在巡视数据</strong>
        <span>{animated ? "正在核验最新行情" : "正在准备数据通道"}</span>
      </div>
    </div>
  );
}
