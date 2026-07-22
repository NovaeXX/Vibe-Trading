import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import {
  RankingTable,
  type RankingColumn,
  type RankingSort,
} from "./RankingTable";

type Row = { code: string; name: string; score: number };

const rows: Row[] = [
  { code: "600001", name: "甲公司", score: 50 },
  { code: "600002", name: "乙公司", score: 80 },
  { code: "600003", name: "丙公司", score: 60 },
];

const columns: RankingColumn<Row>[] = [
  {
    id: "stock",
    label: "股票",
    width: 160,
    render: (row) => <button type="button" onClick={(event) => event.stopPropagation()}>{`关注 ${row.name}`}</button>,
  },
  {
    id: "score",
    label: "综合评分",
    width: 120,
    sortValue: (row) => row.score,
    render: (row) => row.score,
  },
];

function Harness({ onSelect = () => undefined }: { onSelect?: (row: Row) => void }) {
  const [sort, setSort] = useState<RankingSort | null>(null);
  return (
    <RankingTable
      columns={columns}
      rows={rows}
      sort={sort}
      onSortChange={setSort}
      onSelect={onSelect}
    />
  );
}

function renderedOrder(): string[] {
  return screen.getAllByTestId("ranking-row").map((row) => row.textContent ?? "");
}

describe("RankingTable", () => {
  it("cycles sortable headers through descending, ascending and default", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    const header = screen.getByRole("button", { name: /综合评分/ });

    expect(renderedOrder()[0]).toContain("甲公司");
    await user.click(header);
    expect(renderedOrder()[0]).toContain("乙公司");
    await user.click(header);
    expect(renderedOrder()[0]).toContain("甲公司");
    await user.click(header);
    expect(renderedOrder()[0]).toContain("甲公司");
  });

  it("starts the first desktop data row directly below the sticky header", () => {
    render(<Harness />);

    expect(screen.getAllByTestId("ranking-row")[0]).toHaveStyle({
      transform: "translateY(0px)",
    });
  });

  it("fills the desktop viewport when the minimum column widths are narrower", () => {
    render(<Harness />);

    const header = screen.getAllByRole("row")[0];
    const firstRow = screen.getAllByTestId("ranking-row")[0];

    expect(header).toHaveStyle({ width: "100%", minWidth: "280px" });
    expect(firstRow).toHaveStyle({ width: "100%", minWidth: "280px" });
    expect(header.style.gridTemplateColumns).toContain("minmax(160px, 1fr)");
    expect(header.style.gridTemplateColumns).toContain("minmax(120px, 1fr)");
  });
  it("uses a card list instead of a horizontal table when matchMedia enters the mobile breakpoint", () => {
    const original = window.matchMedia;
    const listeners = new Set<(event: MediaQueryListEvent) => void>();
    const mediaQuery = {
      media: "(max-width: 767px)",
      matches: true,
      onchange: null,
      addEventListener: (_: "change", listener: (event: MediaQueryListEvent) => void) => listeners.add(listener),
      removeEventListener: (_: "change", listener: (event: MediaQueryListEvent) => void) => listeners.delete(listener),
      addListener: (listener: (event: MediaQueryListEvent) => void) => listeners.add(listener),
      removeListener: (listener: (event: MediaQueryListEvent) => void) => listeners.delete(listener),
      dispatchEvent: () => true,
    } as MediaQueryList;
    window.matchMedia = () => mediaQuery;

    render(<Harness />);

    expect(screen.queryByRole("table")).not.toBeInTheDocument();
    expect(screen.getAllByTestId("mobile-ranking-row")).toHaveLength(3);
    window.matchMedia = original;
  });

  it("does not open stock details when a nested desktop action handles the keyboard", async () => {
    const user = userEvent.setup();
    const onSelect = vi.fn();
    render(<Harness onSelect={onSelect} />);

    const action = screen.getByRole("button", { name: "关注 甲公司" });
    action.focus();
    await user.keyboard("{Enter}");
    await user.keyboard(" ");

    expect(onSelect).not.toHaveBeenCalled();
  });
});
