import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { AuctionBuyAlert } from "./auctionBuyAlerts";
import { AuctionBuyAlertBanner } from "./AuctionBuyAlertBanner";

const alerts: AuctionBuyAlert[] = Array.from({ length: 4 }, (_, index) => ({
  key: `2026-08-13:signal-${index}`,
  signalId: `signal-${index}`,
  tradeDate: "2026-08-13",
  code: `60000${index}`,
  exchange: "SH",
  name: `买入标的${index + 1}`,
  triggerLabel: index === 0 ? "集合竞价确认" : "盘中买入",
  priceLabel: index === 0 ? "挂单价" : "买入价",
  price: 10 + index,
  triggeredAt: `2026-08-13T09:3${index}:00+08:00`,
  stateLabel: "买入信号已确认",
}));

describe("AuctionBuyAlertBanner", () => {
  it("shows three signals by default and expands the remainder", () => {
    render(<AuctionBuyAlertBanner alerts={alerts} onDismiss={vi.fn()} onOpen={vi.fn()} />);

    expect(screen.getByText("4 个信号")).toBeInTheDocument();
    expect(screen.getByText(/买入标的3 · SH 600002/)).toBeInTheDocument();
    expect(screen.getAllByText("当前状态")).toHaveLength(3);
    expect(screen.getByText("09:32")).toBeInTheDocument();
    expect(screen.queryByText(/买入标的4 · SH 600003/)).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "展开其余 1 条" }));
    expect(screen.getByText(/买入标的4 · SH 600003/)).toBeInTheDocument();
  });

  it("opens an alert without conflating its dismiss action", () => {
    const onDismiss = vi.fn();
    const onOpen = vi.fn();
    render(<AuctionBuyAlertBanner alerts={[alerts[0]]} onDismiss={onDismiss} onOpen={onOpen} />);

    fireEvent.click(screen.getByRole("button", { name: "查看买入标的1详情" }));
    expect(onOpen).toHaveBeenCalledWith(alerts[0]);

    fireEvent.click(screen.getByRole("button", { name: "关闭买入标的1提醒" }));
    expect(onDismiss).toHaveBeenCalledWith("2026-08-13:signal-0");
    expect(onOpen).toHaveBeenCalledTimes(1);
  });
});
