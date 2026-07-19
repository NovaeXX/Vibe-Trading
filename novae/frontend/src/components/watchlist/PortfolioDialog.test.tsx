import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { PortfolioPosition } from "../../lib/api";
import { PortfolioDialog } from "./PortfolioDialog";

const position: PortfolioPosition = {
  id: "position-1",
  market: "A",
  symbol: "600001",
  code: "600001",
  name: "甲公司",
  quantity: 500,
  average_cost: 10.2,
  latest_price: 12,
  market_value: 6000,
  unrealized_pnl: 900,
  return_percent: 17.65,
  quote_available: true,
  quote_as_of: "2026-07-19T15:00:00+08:00",
  created_at: "2026-07-19T15:00:00+08:00",
  updated_at: "2026-07-19T15:00:00+08:00",
};

describe("PortfolioDialog", () => {
  it("collects only broker statement fields and leaves live values read-only", async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn().mockResolvedValue(undefined);
    render(<PortfolioDialog open position={position} onClose={vi.fn()} onSubmit={onSubmit} />);

    expect(screen.getByLabelText("股票代码")).toBeDisabled();
    expect(screen.getByLabelText("股票名称")).toBeDisabled();
    expect(screen.getByText("现价").nextElementSibling).toHaveTextContent("12.00");
    expect(screen.getByText("持有市值").nextElementSibling).toHaveTextContent("6,000.00");

    await user.clear(screen.getByLabelText("持仓数量"));
    await user.type(screen.getByLabelText("持仓数量"), "600");
    await user.click(screen.getByRole("button", { name: "保存持仓" }));

    expect(onSubmit).toHaveBeenCalledWith({
      market: "A",
      symbol: "600001",
      name: "甲公司",
      quantity: 600,
      average_cost: 10.2,
    });
  });

  it("rejects invalid A-share codes before making a request", async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn();
    render(<PortfolioDialog open position={null} onClose={vi.fn()} onSubmit={onSubmit} />);

    await user.type(screen.getByLabelText("股票代码"), "123");
    await user.type(screen.getByLabelText("持仓数量"), "100");
    await user.type(screen.getByLabelText("平均成本"), "10");
    await user.click(screen.getByRole("button", { name: "添加持仓" }));

    expect(screen.getByRole("alert")).toHaveTextContent("请输入 6 位 A 股代码");
    expect(onSubmit).not.toHaveBeenCalled();
  });
});
