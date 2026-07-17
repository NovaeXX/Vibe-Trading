import { useEffect, useMemo, useRef, useState } from "react";

import type { AiIndustryCategory, IndustryIndexSummary } from "../../lib/api";
import { formatNumber, formatPct, movementClass } from "../../lib/format";


function industryMethodLabel(industry: IndustryIndexSummary): string {
  if (industry.method === "official") return "板块指数";
  if (industry.market) return "成分代理";
  return "龙头综合";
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

function categoryElementId(categoryId: string): string {
  const encoded = Array.from(categoryId, (character) => (
    character.codePointAt(0)?.toString(36) ?? "0"
  )).join("-");
  return `ai-category-${encoded || "empty"}`;
}

export function AiIndustryBrowser({
  categories,
  onSelect,
}: AiIndustryBrowserProps) {
  const visibleCategories = useMemo(
    () => categories.filter((category) => category.industries.length > 0),
    [categories],
  );
  const [activeId, setActiveId] = useState(() => visibleCategories[0]?.id ?? "");
  const sectionRefs = useRef(new Map<string, HTMLElement>());

  useEffect(() => {
    setActiveId((current) => (
      visibleCategories.some((category) => category.id === current)
        ? current
        : visibleCategories[0]?.id ?? ""
    ));
  }, [visibleCategories]);

  useEffect(() => {
    if (typeof IntersectionObserver === "undefined") return undefined;

    const observer = new IntersectionObserver(
      (entries) => {
        const visibleEntry = entries
          .filter((entry) => entry.isIntersecting)
          .sort((left, right) => right.intersectionRatio - left.intersectionRatio)[0];
        const categoryId = visibleEntry?.target.getAttribute("data-ai-category-id");
        if (categoryId) setActiveId(categoryId);
      },
      {
        rootMargin: "-12% 0px -64% 0px",
        threshold: [0, 0.25, 0.5, 0.75],
      },
    );

    visibleCategories.forEach((category) => {
      const section = sectionRefs.current.get(category.id);
      if (section) observer.observe(section);
    });

    return () => observer.disconnect();
  }, [visibleCategories]);

  if (visibleCategories.length === 0) return null;

  const chooseCategory = (categoryId: string) => {
    setActiveId(categoryId);
    sectionRefs.current.get(categoryId)?.scrollIntoView({
      block: "start",
      behavior: "smooth",
    });
  };

  return (
    <div className="ai-industry-browser">
      <nav className="ai-industry-rail" aria-label="AI 产业链分类">
        {visibleCategories.map((category) => (
          <button
            key={category.id}
            type="button"
            aria-controls={categoryElementId(category.id)}
            aria-current={activeId === category.id ? "true" : undefined}
            onClick={() => chooseCategory(category.id)}
          >
            {category.name}
          </button>
        ))}
      </nav>

      <div className="ai-industry-sections">
        {visibleCategories.map((category) => (
          <section
            className="ai-category-section"
            data-ai-category-id={category.id}
            id={categoryElementId(category.id)}
            key={category.id}
            ref={(node) => {
              if (node) sectionRefs.current.set(category.id, node);
              else sectionRefs.current.delete(category.id);
            }}
          >
            <header>
              <h2>{category.name}</h2>
            </header>
            <div className="industry-index-grid">
              {category.industries.map((industry) => (
                <IndustryCard
                  key={industry.id}
                  industry={industry}
                  onSelect={onSelect}
                />
              ))}
            </div>
          </section>
        ))}
      </div>
    </div>
  );
}
