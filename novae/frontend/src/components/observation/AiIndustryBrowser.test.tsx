import { readFileSync } from "node:fs";

import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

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

let intersectionCallback: IntersectionObserverCallback;
const observe = vi.fn();
const disconnect = vi.fn();
const scrollIntoView = vi.fn();
const styles = readFileSync("src/styles.css", "utf8");

describe("AiIndustryBrowser", () => {
  beforeEach(() => {
    observe.mockClear();
    disconnect.mockClear();
    scrollIntoView.mockClear();

    vi.stubGlobal(
      "IntersectionObserver",
      class IntersectionObserverMock implements IntersectionObserver {
        readonly root = null;
        readonly rootMargin = "0px";
        readonly thresholds = [0];

        constructor(callback: IntersectionObserverCallback) {
          intersectionCallback = callback;
        }

        disconnect = disconnect;
        observe = observe;
        takeRecords = () => [];
        unobserve = vi.fn();
      },
    );
    Object.defineProperty(HTMLElement.prototype, "scrollIntoView", {
      configurable: true,
      value: scrollIntoView,
    });
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("only exposes categories that contain industry data", () => {
    render(<AiIndustryBrowser categories={categories} onSelect={vi.fn()} />);

    expect(
      screen.getByRole("navigation", { name: "AI 产业链分类" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "高速互联" })).toHaveAttribute(
      "aria-current",
      "true",
    );
    expect(screen.queryByRole("button", { name: "空分类" })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "空分类" })).not.toBeInTheDocument();
  });

  it("scrolls to a chosen category and follows the visible section", async () => {
    const user = userEvent.setup();
    render(<AiIndustryBrowser categories={categories} onSelect={vi.fn()} />);

    const storageButton = screen.getByRole("button", { name: "存储系统" });
    await user.click(storageButton);

    expect(scrollIntoView).toHaveBeenCalledWith({
      block: "start",
      behavior: "smooth",
    });
    expect(storageButton).toHaveAttribute("aria-current", "true");

    const interconnectSection = screen
      .getByRole("heading", { name: "高速互联" })
      .closest("section");
    expect(interconnectSection).not.toBeNull();
    if (!interconnectSection) throw new Error("高速互联分类区块未渲染");
    const rect = new DOMRect();
    act(() => {
      intersectionCallback(
        [
          {
            target: interconnectSection,
            isIntersecting: true,
            intersectionRatio: 0.8,
            boundingClientRect: rect,
            intersectionRect: rect,
            rootBounds: rect,
            time: 0,
          },
        ],
        {} as IntersectionObserver,
      );
    });

    expect(screen.getByRole("button", { name: "高速互联" })).toHaveAttribute(
      "aria-current",
      "true",
    );
    expect(storageButton).not.toHaveAttribute("aria-current");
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

  it("keeps category controls linked when an API id contains unsafe DOM characters", () => {
    const unsafeCategories: AiIndustryCategory[] = [
      {
        ...categories[0],
        id: "高速互联 / CPO",
      },
    ];

    render(<AiIndustryBrowser categories={unsafeCategories} onSelect={vi.fn()} />);

    const control = screen.getByRole("button", { name: "高速互联" });
    const controlledId = control.getAttribute("aria-controls");
    expect(controlledId).toMatch(/^ai-category-[a-z0-9-]+$/);
    expect(document.getElementById(controlledId ?? "")).toBeInTheDocument();
  });

  it("still scrolls by click when IntersectionObserver is unavailable", async () => {
    vi.stubGlobal("IntersectionObserver", undefined);
    const user = userEvent.setup();
    render(<AiIndustryBrowser categories={categories} onSelect={vi.fn()} />);

    await user.click(screen.getByRole("button", { name: "存储系统" }));

    expect(scrollIntoView).toHaveBeenCalledWith({
      block: "start",
      behavior: "smooth",
    });
    expect(screen.getByRole("button", { name: "存储系统" })).toHaveAttribute(
      "aria-current",
      "true",
    );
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
