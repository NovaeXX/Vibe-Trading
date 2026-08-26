import { readFileSync } from "node:fs";

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";

import type { RankingColumn, RankingSort } from "./RankingTable";
import { MobileRankingList, type MobileRankingLayout } from "./MobileRankingList";

type Row = {
  code: string;
  name: string;
  price: number;
  score: number;
  confidence: number;
  risk: string;
  sector: string;
};

const longCompanyName = "甲公司名称非常非常长需要在移动卡片中截断";
const styles = readFileSync("src/styles.css", "utf8");

function cssRule(selector: string) {
  const escapedSelector = selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  return styles.match(new RegExp(`${escapedSelector}\\s*\\{([^}]*)\\}`, "s"))?.[1] ?? "";
}

const rows: Row[] = [
  { code: "600001", name: longCompanyName, price: 12, score: 50, confidence: 72, risk: "需谨慎", sector: "半导体" },
  { code: "600002", name: "乙公司", price: 18, score: 80, confidence: 86, risk: "已阻断", sector: "银行" },
];

const columns: RankingColumn<Row>[] = [
  { id: "rank", label: "排名", width: 64, render: (_, index?: never) => "1" },
  {
    id: "stock",
    label: "股票",
    width: 160,
    render: (row) => (
      <div className="stock-cell">
        <div className="stock-name-line has-inline-code">
          <span className="stock-identity-copy">
            <strong>{row.name}</strong>
            <span className="stock-code-inline">SH · {row.code}</span>
          </span>
          <button className="watch-button" type="button" aria-label={`关注 ${row.name}`} onClick={(event) => event.stopPropagation()}>关注</button>
        </div>
      </div>
    ),
  },
  { id: "price", label: "价格", width: 100, sortValue: (row) => row.price, render: (row) => row.price },
  { id: "score", label: "评分", width: 100, sortValue: (row) => row.score, render: (row) => row.score },
  { id: "confidence", label: "确信度", width: 100, sortValue: (row) => row.confidence, render: (row) => row.confidence },
  { id: "risk", label: "风险", width: 100, render: (row) => row.risk },
  { id: "sector", label: "板块", width: 100, render: (row) => row.sector },
];

function Harness({
  onVisibleCodes,
  onSelect,
  hideSortControls = false,
  mobileLayout,
}: {
  onVisibleCodes: (codes: string[]) => void;
  onSelect: (row: Row) => void;
  hideSortControls?: boolean;
  mobileLayout?: MobileRankingLayout<Row>;
}) {
  const [sort, setSort] = useState<RankingSort | null>(null);
  return <MobileRankingList rows={rows} columns={columns} sort={sort} onSortChange={setSort} onSelect={onSelect} onVisibleCodes={onVisibleCodes} selectedCode="600002" hideSortControls={hideSortControls} mobileLayout={mobileLayout} />;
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

    const action = screen.getByRole("button", { name: `关注 ${longCompanyName}` });
    action.focus();
    await user.keyboard("{Enter}");
    await user.keyboard(" ");

    expect(onSelect).not.toHaveBeenCalled();
  });

  it("uses fixed 156px rows with a synchronized 148px inner card", () => {
    const { container } = render(<Harness onVisibleCodes={() => undefined} onSelect={() => undefined} />);

    const [firstCard, secondCard] = screen.getAllByTestId("mobile-ranking-row");
    const list = container.querySelector<HTMLElement>(".mobile-ranking-list");
    expect(firstCard).toHaveAttribute("data-index", "0");
    expect(firstCard.style.height).toBe("156px");
    expect(secondCard.style.height).toBe("156px");
    expect(secondCard.style.transform).toBe("translateY(156px)");
    expect(list?.style.getPropertyValue("--mobile-ranking-row-height")).toBe("156px");
    expect(list?.style.getPropertyValue("--mobile-ranking-card-height")).toBe("148px");
    expect(cssRule(".mobile-ranking-card")).toContain("height: var(--mobile-ranking-row-height)");
    expect(cssRule(".mobile-ranking-card-inner")).toContain("height: var(--mobile-ranking-card-height)");
  });

  it("uses balanced card spacing and a 24px gap between the three decision groups", () => {
    render(<Harness onVisibleCodes={() => undefined} onSelect={() => undefined} />);

    const cardRule = cssRule(".mobile-ranking-card-inner");
    expect(cardRule).toContain("grid-template-rows: var(--mobile-ranking-heading-height) var(--mobile-ranking-primary-height) var(--mobile-ranking-meta-height)");
    expect(cardRule).toContain("padding: 8px 12px");
    const primaryRule = cssRule(".mobile-ranking-primary");
    expect(primaryRule).toContain("column-gap: 24px");
    expect(primaryRule).toContain("margin: 0");

    const narrowViewportStyles = styles.slice(styles.indexOf("@media (max-width: 359px)"));
    expect(narrowViewportStyles).not.toContain(".mobile-ranking-primary {");
    expect(narrowViewportStyles).not.toContain("column-gap: 12px");
  });

  it("aligns the stock, opportunity, and secondary rows to one content column", () => {
    render(<Harness onVisibleCodes={() => undefined} onSelect={() => undefined} />);

    const headingRule = cssRule(".mobile-ranking-card-heading");
    expect(headingRule).toContain("grid-template-columns: 24px minmax(0, 1fr)");
    expect(headingRule).toContain("align-items: start");
    expect(headingRule).toContain("gap: 4px");
    expect(cssRule(".mobile-ranking-primary")).toContain("margin-left: 28px");
    expect(cssRule(".mobile-ranking-meta")).toContain("margin-left: 28px");

    const rankRule = cssRule(".mobile-rank .rank-cell");
    expect(rankRule).toContain("grid-template-rows: 20px 14px");
    expect(rankRule).toContain("justify-items: start");

    const identityRule = cssRule(".mobile-stock .stock-name-line.has-inline-code");
    expect(identityRule).toContain("align-items: flex-start");
    expect(identityRule).not.toContain("align-items: center");
    expect(identityRule).toContain("position: relative");
    expect(cssRule(".mobile-stock .stock-identity-copy > strong")).toContain("line-height: 20px");
  });

  it("uses a taller fixed geometry only for portfolio cards", () => {
    const mobileLayout: MobileRankingLayout<Row> = {
      primaryColumnIds: ["score", "price", "confidence"],
      secondaryColumnId: "sector",
      variant: "portfolio",
    };
    const { container } = render(
      <Harness onVisibleCodes={() => undefined} onSelect={() => undefined} mobileLayout={mobileLayout} />,
    );

    const [firstCard, secondCard] = screen.getAllByTestId("mobile-ranking-row");
    const list = container.querySelector<HTMLElement>(".mobile-ranking-list");
    expect(firstCard.style.height).toBe("208px");
    expect(secondCard.style.transform).toBe("translateY(208px)");
    expect(list).toHaveAttribute("data-variant", "portfolio");
    expect(list?.style.getPropertyValue("--mobile-ranking-card-height")).toBe("200px");
  });

  it("keeps every variant's tracks, gaps, border, and padding inside its declared inner height", () => {
    const variants: Array<{ variant?: "auction" | "portfolio"; cardHeight: number; heading: number; primary: number; meta: number }> = [
      { cardHeight: 148, heading: 36, primary: 42, meta: 36 },
      { variant: "auction", cardHeight: 164, heading: 36, primary: 42, meta: 52 },
      { variant: "portfolio", cardHeight: 200, heading: 36, primary: 42, meta: 88 },
    ];

    const cardRule = cssRule(".mobile-ranking-card-inner");
    expect(cardRule).toContain("box-sizing: border-box");
    expect(cardRule).toContain("gap: 8px");
    expect(cardRule).toContain("padding: 8px 12px");

    for (const { variant, cardHeight, heading, primary, meta } of variants) {
      const mobileLayout: MobileRankingLayout<Row> = {
        primaryColumnIds: ["score", "price", "confidence"],
        secondaryColumnId: "sector",
        ...(variant ? { variant } : {}),
      };
      const { container, unmount } = render(
        <Harness onVisibleCodes={() => undefined} onSelect={() => undefined} mobileLayout={mobileLayout} />,
      );
      const list = container.querySelector<HTMLElement>(".mobile-ranking-list");
      expect(Number.parseInt(list?.style.getPropertyValue("--mobile-ranking-card-height") ?? "0", 10)).toBe(cardHeight);
      expect(Number.parseInt(list?.style.getPropertyValue("--mobile-ranking-heading-height") ?? "0", 10)).toBe(heading);
      expect(Number.parseInt(list?.style.getPropertyValue("--mobile-ranking-primary-height") ?? "0", 10)).toBe(primary);
      expect(Number.parseInt(list?.style.getPropertyValue("--mobile-ranking-meta-height") ?? "0", 10)).toBe(meta);
      expect(heading + primary + meta + (2 * 8) + (2 * 8) + (2 * 1)).toBe(cardHeight);
      unmount();
    }
  });

  it("uses dedicated geometry and compact labels for three-row auction cards", () => {
    const mobileLayout: MobileRankingLayout<Row> = {
      primaryColumnIds: ["score", "price", "confidence"],
      secondaryColumnIds: ["sector", "risk", "confidence"],
      variant: "auction",
      mobileLabels: {
        score: "打板分",
        price: "价格/涨跌",
        confidence: "执行状态",
      },
    };
    const { container } = render(
      <Harness onVisibleCodes={() => undefined} onSelect={() => undefined} mobileLayout={mobileLayout} />,
    );

    const [card] = screen.getAllByTestId("mobile-ranking-row");
    const list = container.querySelector<HTMLElement>(".mobile-ranking-list");
    expect(card.style.height).toBe("172px");
    expect(list?.style.getPropertyValue("--mobile-ranking-card-height")).toBe("164px");
    expect(list).toHaveAttribute("data-variant", "auction");
    expect(Array.from(card.querySelectorAll(".mobile-ranking-primary dt"), (term) => term.textContent)).toEqual([
      "打板分",
      "价格/涨跌",
      "执行状态",
    ]);
    expect(Array.from(card.querySelectorAll(".mobile-ranking-meta small"), (term) => term.textContent)).toEqual([
      "板块",
      "风险",
      "执行状态",
    ]);

    const auctionPrimaryRule = cssRule('.mobile-ranking-list[data-variant="auction"] .mobile-ranking-primary');
    const auctionMetaRule = cssRule('.mobile-ranking-list[data-variant="auction"] .mobile-ranking-meta');
    const auctionLayoutRule = cssRule('.mobile-ranking-list[data-variant="auction"]');
    expect(auctionLayoutRule).toContain(
      "--auction-mobile-columns: minmax(42px, 0.65fr) minmax(70px, 1.05fr) minmax(84px, 1.3fr)",
    );
    expect(auctionPrimaryRule).toContain("grid-template-columns: var(--auction-mobile-columns)");
    expect(auctionMetaRule).toContain("grid-template-columns: var(--auction-mobile-columns)");
    expect(auctionPrimaryRule).toContain("column-gap: 24px");
    expect(auctionMetaRule).toContain("gap: 24px");
    expect(cssRule(".mobile-ranking-primary dt")).toContain("white-space: nowrap");

    const fixedHorizontalSpace = (2 * 4) + (2 * 1) + (2 * 12) + 28;
    const minimumPrimaryWidth = 42 + 70 + 84 + (2 * 24);
    for (const viewportWidth of [320, 390, 430]) {
      expect(minimumPrimaryWidth).toBeLessThanOrEqual(viewportWidth - fixedHorizontalSpace);
    }
  });

  it("keeps long names truncatable and the watch action at a 44px touch target", async () => {
    const user = userEvent.setup();
    const onSelect = vi.fn();
    render(<Harness onVisibleCodes={() => undefined} onSelect={onSelect} />);

    const name = screen.getByText(longCompanyName);
    expect(name.tagName).toBe("STRONG");
    expect(name.parentElement).toHaveClass("stock-identity-copy");
    expect(name.parentElement?.parentElement).toHaveClass("stock-name-line", "has-inline-code");
    const nameRule = cssRule(".mobile-stock .stock-identity-copy > strong");
    expect(nameRule).toContain("overflow: hidden");
    expect(nameRule).toContain("text-overflow: ellipsis");
    expect(nameRule).toContain("white-space: nowrap");
    const watchRule = cssRule(".mobile-ranking-card .watch-button");
    expect(watchRule).toContain("width: 44px");
    expect(watchRule).toContain("min-width: 44px");
    expect(watchRule).toContain("height: 44px");
    expect(watchRule).toContain("max-width: 44px");
    expect(watchRule).toContain("border: 0");
    expect(watchRule).toContain("background: transparent");

    const activeWatchRule = cssRule('.mobile-ranking-card .watch-button[data-active="true"]');
    expect(activeWatchRule).toContain("border-color: transparent");
    expect(activeWatchRule).toContain("background: transparent");
    expect(activeWatchRule).toContain("box-shadow: none");

    const cardWatchRule = cssRule(".mobile-stock .stock-name-line.has-inline-code .watch-button");
    expect(cardWatchRule).toContain("position: absolute");
    expect(cardWatchRule).toContain("top: 50%");
    expect(cardWatchRule).toContain("transform: translateY(-50%)");

    await user.click(screen.getByRole("button", { name: `关注 ${longCompanyName}` }));
    expect(onSelect).not.toHaveBeenCalled();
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

  it("renders three primary metrics, one secondary field, and only visible alerts", () => {
    const mobileLayout: MobileRankingLayout<Row> = {
      primaryColumnIds: ["price", "score", "confidence"],
      secondaryColumnId: "sector",
      alert: {
        columnId: "risk",
        isVisible: (row) => row.risk === "已阻断",
      },
    };
    render(
      <Harness
        onVisibleCodes={() => undefined}
        onSelect={() => undefined}
        mobileLayout={mobileLayout}
      />,
    );

    const [firstCard, secondCard] = screen.getAllByTestId("mobile-ranking-row");
    expect(Array.from(firstCard.querySelectorAll(".mobile-ranking-primary dt"), (term) => term.textContent)).toEqual([
      "价格",
      "评分",
      "确信度",
    ]);
    expect(within(firstCard).getByText("板块")).toBeInTheDocument();
    expect(within(firstCard).getByText("半导体")).toBeInTheDocument();
    expect(firstCard.querySelector(".mobile-ranking-alert")).not.toBeInTheDocument();
    expect(within(firstCard).queryByText("需谨慎")).not.toBeInTheDocument();
    expect(secondCard.querySelector(".mobile-ranking-alert")).toHaveTextContent("已阻断");
  });
});
