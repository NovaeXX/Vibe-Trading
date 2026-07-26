import { readFileSync } from "node:fs";

import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { afterEach, describe, expect, it } from "vitest";

import { DEFAULT_RANKING_FILTERS, FilterBar } from "./FilterBar";
import type { RankingSort } from "./RankingTable";

const originalMatchMedia = window.matchMedia;
const styles = readFileSync("src/styles.css", "utf8");

function cssRule(selector: string) {
  const escapedSelector = selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  return styles.match(new RegExp(`${escapedSelector}\\s*\\{([^}]*)\\}`, "s"))?.[1] ?? "";
}

function useMobileViewport() {
  const mediaQuery = {
    media: "(max-width: 767px)",
    matches: true,
    onchange: null,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
    addListener: () => undefined,
    removeListener: () => undefined,
    dispatchEvent: () => true,
  } as MediaQueryList;
  window.matchMedia = () => mediaQuery;
}

function Harness() {
  const [filters, setFilters] = useState(DEFAULT_RANKING_FILTERS);
  const [sort, setSort] = useState<RankingSort | null>(null);
  return (
    <FilterBar
      filters={filters}
      sectors={["半导体", "医药"]}
      showEntryState
      onChange={setFilters}
      mobileSort={{
        options: [{ id: "score", label: "综合评分" }],
        value: sort,
        onChange: setSort,
      }}
    />
  );
}

afterEach(() => {
  window.matchMedia = originalMatchMedia;
});

describe("FilterBar", () => {
  it("centers the search icon and text on the same vertical axis", () => {
    render(<Harness />);

    const iconRule = cssRule(".ranking-search > svg");
    expect(iconRule).toContain("top: 50%");
    expect(iconRule).toContain("transform: translateY(-50%)");
    expect(iconRule).not.toContain("bottom:");
    expect(cssRule(".ranking-search input")).toContain("line-height: 1");
  });

  it("keeps mobile search compact and moves advanced filters into a bottom sheet", async () => {
    useMobileViewport();
    const user = userEvent.setup();
    render(<Harness />);

    expect(screen.getByRole("searchbox", { name: "搜索股票" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "打开排序" })).toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: "筛选条件" })).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "打开筛选" }));
    expect(screen.getByRole("dialog", { name: "筛选条件" })).toBeInTheDocument();

    const entryState = screen.getByLabelText("操作建议");
    expect(Array.from(entryState.querySelectorAll("option"), (option) => option.textContent)).toEqual([
      "全部建议",
      "可入场",
      "等待机会",
      "暂不参与",
      "风险回避",
    ]);

    await user.selectOptions(entryState, "ready");
    await user.click(screen.getByRole("button", { name: "完成筛选" }));

    expect(screen.queryByRole("dialog", { name: "筛选条件" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "打开筛选，已启用 1 项" })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "打开排序" }));
    await user.selectOptions(screen.getByLabelText("移动榜单排序"), "score");
    expect(screen.getByRole("button", { name: "完成排序" })).toBeInTheDocument();
  });
});
