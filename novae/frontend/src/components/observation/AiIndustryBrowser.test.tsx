import { readFileSync } from "node:fs";

import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { AiIndustryCategory, IndustryIndexSummary } from "../../lib/api";
import { AiIndustryBrowser, IndustryCard } from "./AiIndustryBrowser";


function industry(
  id: string,
  name: string,
  category: string,
): IndustryIndexSummary {
  return {
    id,
    name,
    value: 1024.6,
    change_pct: 2.4,
    unit: "点",
    category,
    method: "novae_basket",
    markets: ["A", "US"],
    coverage_pct: 100,
    missing_markets: [],
    stamp: {
      source: "novae_basket",
      as_of: "2026-07-17T02:00:00Z",
      availability: "live",
      delay_minutes: 0,
      message: null,
    },
  };
}

const categories: AiIndustryCategory[] = [
  {
    id: "interconnect",
    name: "高速互联",
    industries: [industry("cpo", "CPO / 共封装光学", "高速互联")],
  },
  {
    id: "empty",
    name: "空分类",
    industries: [],
  },
  {
    id: "storage",
    name: "存储系统",
    industries: [industry("hbm", "HBM", "存储系统")],
  },
];

const styles = readFileSync("src/styles.css", "utf8");

describe("AiIndustryBrowser", () => {
  it("flattens industries in catalog order without category navigation or titles", () => {
    render(<AiIndustryBrowser categories={categories} onSelect={vi.fn()} />);

    const cards = screen.getAllByRole("button", { name: /查看 .* 成分股/ });
    expect(cards.map((card) => card.getAttribute("aria-label"))).toEqual([
      "查看 CPO / 共封装光学 成分股",
      "查看 HBM 成分股",
    ]);
    expect(screen.queryByRole("navigation", { name: "AI 产业链分类" })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "高速互联" })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "存储系统" })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "空分类" })).not.toBeInTheDocument();
  });

  it("keeps industry selection connected to the existing detail flow", async () => {
    const user = userEvent.setup();
    const onSelect = vi.fn();
    render(<AiIndustryBrowser categories={categories} onSelect={onSelect} />);

    await user.click(
      screen.getByRole("button", { name: "查看 CPO / 共封装光学 成分股" }),
    );

    expect(onSelect).toHaveBeenCalledWith(categories[0].industries[0]);
  });

  it("uses concise user-facing labels without changing the underlying method", () => {
    const onSelect = vi.fn();
    const official = {
      ...industry("official-cpo", "官方 CPO", "高速互联"),
      method: "official" as const,
    };
    const marketIndex = {
      ...industry("a-cpo", "A股 CPO", "高速互联"),
      market: "A" as const,
    };
    const leaders = industry("global-cpo", "全球 CPO", "高速互联");

    render(
      <>
        <IndustryCard industry={official} onSelect={onSelect} />
        <IndustryCard industry={marketIndex} onSelect={onSelect} />
        <IndustryCard industry={leaders} onSelect={onSelect} />
      </>,
    );

    expect(screen.getByText("板块指数")).toBeInTheDocument();
    expect(screen.getByText("指数")).toBeInTheDocument();
    expect(screen.getByText("龙头")).toBeInTheDocument();
    expect(screen.queryByText("成分代理")).not.toBeInTheDocument();
    expect(screen.queryByText("龙头综合")).not.toBeInTheDocument();
    expect(marketIndex.method).toBe("novae_basket");
    expect(leaders.method).toBe("novae_basket");
  });

  it("falls back to one industry card column on very narrow screens", () => {
    expect(styles).toMatch(
      /@media \(max-width: 359px\)[\s\S]*?\.ai-industry-browser \.industry-index-grid\s*\{[\s\S]*?grid-template-columns: 1fr;/,
    );
  });

  it("keeps four-digit industry values readable in the 390px two-column layout", () => {
    expect(styles).toMatch(
      /@media \(max-width: 390px\)[\s\S]*?\.ai-industry-browser \.industry-index-card-value\s*\{[\s\S]*?gap: 2px;/,
    );
    expect(styles).toMatch(
      /@media \(max-width: 390px\)[\s\S]*?\.ai-industry-browser \.industry-index-card-value > strong\s*\{[\s\S]*?font-size: 14px;/,
    );
    expect(styles).toMatch(
      /@media \(max-width: 390px\)[\s\S]*?\.ai-industry-browser \.industry-index-card-value > span\s*\{[\s\S]*?font-size: 11px;/,
    );
  });
});
