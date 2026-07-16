import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";

import type { RankingColumn, RankingSort } from "./RankingTable";
import { MobileRankingList } from "./MobileRankingList";

type Row = { code: string; name: string; price: number; score: number; confidence: number; risk: string };

const rows: Row[] = [
  { code: "600001", name: "甲公司", price: 12, score: 50, confidence: 72, risk: "需谨慎" },
  { code: "600002", name: "乙公司", price: 18, score: 80, confidence: 86, risk: "已通过" },
];

const columns: RankingColumn<Row>[] = [
  { id: "rank", label: "排名", width: 64, render: (_, index?: never) => "1" },
  { id: "stock", label: "股票", width: 160, render: (row) => <button type="button" onClick={(event) => event.stopPropagation()}>{`关注 ${row.name}`}</button> },
  { id: "price", label: "价格", width: 100, sortValue: (row) => row.price, render: (row) => row.price },
  { id: "score", label: "评分", width: 100, sortValue: (row) => row.score, render: (row) => row.score },
  { id: "confidence", label: "确信度", width: 100, sortValue: (row) => row.confidence, render: (row) => row.confidence },
  { id: "risk", label: "风险", width: 100, render: (row) => row.risk },
];

function Harness({
  onVisibleCodes,
  onSelect,
  hideSortControls = false,
  mobileColumnIds,
}: {
  onVisibleCodes: (codes: string[]) => void;
  onSelect: (row: Row) => void;
  hideSortControls?: boolean;
  mobileColumnIds?: string[];
}) {
  const [sort, setSort] = useState<RankingSort | null>(null);
  return <MobileRankingList rows={rows} columns={columns} sort={sort} onSortChange={setSort} onSelect={onSelect} onVisibleCodes={onVisibleCodes} selectedCode="600002" hideSortControls={hideSortControls} mobileColumnIds={mobileColumnIds} />;
}

describe("MobileRankingList", () => {
  it("sorts, exposes visible codes, and opens the selected stock by click or keyboard", async () => {
    const user = userEvent.setup();
    const onVisibleCodes = vi.fn();
    const onSelect = vi.fn();
    render(<Harness onVisibleCodes={onVisibleCodes} onSelect={onSelect} />);

    await waitFor(() => expect(onVisibleCodes).toHaveBeenCalledWith(expect.arrayContaining(["600001", "600002"])));
    expect(screen.getByTestId("mobile-ranking-row-600002").parentElement).toHaveAttribute("data-selected", "true");

    expect(screen.queryByRole("dialog", { name: "排序方式" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "打开排序" }));
    await user.selectOptions(screen.getByLabelText("移动榜单排序"), "score");
    expect(screen.getAllByTestId("mobile-ranking-row")[0]).toHaveTextContent("乙公司");

    await user.click(screen.getByRole("button", { name: "切换排序方向" }));
    expect(screen.getAllByTestId("mobile-ranking-row")[0]).toHaveTextContent("甲公司");

    await user.click(screen.getByRole("button", { name: "完成排序" }));
    expect(screen.queryByRole("dialog", { name: "排序方式" })).not.toBeInTheDocument();

    await user.click(screen.getByTestId("mobile-ranking-row-600002"));
    expect(onSelect).toHaveBeenLastCalledWith(rows[1]);
    (screen.getByTestId("mobile-ranking-row-600001").parentElement as HTMLElement).focus();
    await user.keyboard("{Enter}");
    expect(onSelect).toHaveBeenLastCalledWith(rows[0]);
  });

  it("does not open stock details when a nested action is used from the keyboard", async () => {
    const user = userEvent.setup();
    const onSelect = vi.fn();
    render(<Harness onVisibleCodes={() => undefined} onSelect={onSelect} />);

    const action = screen.getByRole("button", { name: "关注 甲公司" });
    action.focus();
    await user.keyboard("{Enter}");
    await user.keyboard(" ");

    expect(onSelect).not.toHaveBeenCalled();
  });

  it("lets the virtualizer measure each card instead of forcing an estimated height", () => {
    render(<Harness onVisibleCodes={() => undefined} onSelect={() => undefined} />);

    const [firstCard] = screen.getAllByTestId("mobile-ranking-row");
    expect(firstCard).toHaveAttribute("data-index", "0");
    expect(firstCard.style.height).toBe("");
  });

  it("can defer mobile sorting to the shared filter toolbar", () => {
    const { container } = render(
      <Harness
        onVisibleCodes={() => undefined}
        onSelect={() => undefined}
        hideSortControls
      />,
    );

    expect(container.querySelector(".mobile-ranking-controls")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "打开排序" })).not.toBeInTheDocument();
  });

  it("uses the configured mobile metric order without appending other columns", () => {
    render(
      <Harness
        onVisibleCodes={() => undefined}
        onSelect={() => undefined}
        mobileColumnIds={["price", "score", "confidence"]}
      />,
    );

    const firstCard = screen.getAllByTestId("mobile-ranking-row")[0];
    expect(Array.from(firstCard.querySelectorAll("dt"), (term) => term.textContent)).toEqual([
      "价格",
      "评分",
      "确信度",
    ]);
    expect(firstCard).not.toHaveTextContent("风险需谨慎");
  });
});
