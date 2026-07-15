import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { afterEach, describe, expect, it } from "vitest";

import { DEFAULT_RANKING_FILTERS, FilterBar } from "./FilterBar";

const originalMatchMedia = window.matchMedia;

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
  return (
    <FilterBar
      filters={filters}
      sectors={["半导体", "医药"]}
      showEntryState
      onChange={setFilters}
    />
  );
}

afterEach(() => {
  window.matchMedia = originalMatchMedia;
});

describe("FilterBar", () => {
  it("keeps mobile search compact and moves advanced filters into a bottom sheet", async () => {
    useMobileViewport();
    const user = userEvent.setup();
    render(<Harness />);

    expect(screen.getByRole("searchbox", { name: "搜索股票" })).toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: "筛选条件" })).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "打开筛选" }));
    expect(screen.getByRole("dialog", { name: "筛选条件" })).toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText("入场状态"), "ready");
    await user.click(screen.getByRole("button", { name: "完成筛选" }));

    expect(screen.queryByRole("dialog", { name: "筛选条件" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "打开筛选，已启用 1 项" })).toBeInTheDocument();
  });
});
