import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import { App } from "./App";

const primaryEntries = ["市场总览", "实时雷达", "量化模拟", "高倍潜力", "自选股", "每日日报"];
const idleMarketLoader = () => new Promise<never>(() => undefined);

describe("NOVAE application shell", () => {
  beforeEach(() => {
    window.history.replaceState({}, "", "/?view=overview");
  });

  it("shows the brand, market status and six primary entries", () => {
    render(<App marketOverviewLoader={idleMarketLoader} />);

    expect(screen.getByRole("heading", { name: "NOVAE" })).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "市场状态" })).toBeInTheDocument();

    for (const entry of primaryEntries) {
      expect(screen.getByRole("button", { name: entry })).toBeInTheDocument();
    }
  });

  it("restores the workspace from the URL and browser history", async () => {
    const user = userEvent.setup();
    window.history.replaceState({}, "", "/?view=radar");
    render(<App marketOverviewLoader={idleMarketLoader} />);

    expect(screen.getByRole("heading", { name: "实时雷达", level: 1 })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "自选股" }));
    expect(window.location.search).toBe("?view=watchlist");

    window.history.back();
    await waitFor(() => expect(window.location.search).toBe("?view=radar"));

    expect(screen.getByRole("heading", { name: "实时雷达", level: 1 })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "NOVAE" })).toBeInTheDocument();
  });

  it("opens a usable watchlist workspace instead of a construction placeholder", async () => {
    window.localStorage.clear();
    const user = userEvent.setup();
    render(<App marketOverviewLoader={idleMarketLoader} />);

    await user.click(screen.getByRole("button", { name: "自选股" }));

    expect(screen.getByRole("heading", { name: "自选股", level: 1 })).toBeInTheDocument();
    expect(screen.getByText("还没有自选股")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "前往实时雷达" })).toBeInTheDocument();
    expect(screen.queryByText("功能即将接入")).not.toBeInTheDocument();
  });

  it("opens the daily report workspace instead of a construction placeholder", async () => {
    const user = userEvent.setup();
    render(<App marketOverviewLoader={idleMarketLoader} />);

    await user.click(screen.getByRole("button", { name: "每日日报" }));

    expect(screen.getByRole("heading", { name: "每日日报", level: 1 })).toBeInTheDocument();
    expect(screen.queryByText("功能即将接入")).not.toBeInTheDocument();
  });

  it("opens the daily report from the market overview heading", async () => {
    const user = userEvent.setup();
    render(<App marketOverviewLoader={idleMarketLoader} />);

    await user.click(screen.getByRole("button", { name: "打开每日日报" }));

    expect(window.location.search).toBe("?view=daily");
    expect(screen.getByRole("heading", { name: "每日日报", level: 1 })).toBeInTheDocument();
  });
});
