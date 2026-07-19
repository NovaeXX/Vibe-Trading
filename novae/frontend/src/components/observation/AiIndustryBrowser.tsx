import { useMemo } from "react";

import type { AiIndustryCategory, IndustryIndexSummary } from "../../lib/api";
import { formatNumber, formatPct, movementClass } from "../../lib/format";


function industryMethodLabel(industry: IndustryIndexSummary): string {
  if (industry.method === "official") return "板块指数";
  if (industry.market) return "指数";
  return "龙头";
}

export function IndustryCard({
  industry,
  onSelect,
}: {
  industry: IndustryIndexSummary;
  onSelect: (industry: IndustryIndexSummary) => void;
}) {
  return (
    <button
      className="industry-index-card"
      data-availability={industry.stamp.availability}
      data-method={industry.method}
      type="button"
      aria-label={`查看 ${industry.name} 成分股`}
      onClick={() => onSelect(industry)}
    >
      <span className="industry-index-card-header">
        <strong>{industry.name}</strong>
        <span className="industry-method-badge">
          {industryMethodLabel(industry)}
        </span>
      </span>
      <span className="industry-index-card-value">
        <strong>{formatNumber(industry.value)}</strong>
        <span className={movementClass(industry.change_pct)}>
          {formatPct(industry.change_pct)}
        </span>
      </span>
    </button>
  );
}

interface AiIndustryBrowserProps {
  categories: AiIndustryCategory[];
  onSelect: (industry: IndustryIndexSummary) => void;
}

export function AiIndustryBrowser({
  categories,
  onSelect,
}: AiIndustryBrowserProps) {
  const industries = useMemo(
    () => categories.flatMap((category) => category.industries),
    [categories],
  );
  if (industries.length === 0) return null;

  return (
    <div className="ai-industry-browser">
      <div className="industry-index-grid">
        {industries.map((industry) => (
          <IndustryCard
            key={`${industry.category}:${industry.id}`}
            industry={industry}
            onSelect={onSelect}
          />
        ))}
      </div>
    </div>
  );
}
