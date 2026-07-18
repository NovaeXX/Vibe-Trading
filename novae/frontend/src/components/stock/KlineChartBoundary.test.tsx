import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { KlineChartBoundary } from "./KlineChartBoundary";

function BrokenChart({ error }: { error: Error }): ReactNode {
  throw error;
}

afterEach(() => {
  window.sessionStorage.clear();
  vi.restoreAllMocks();
});

describe("KlineChartBoundary", () => {
  it("contains an ordinary chart error and keeps a manual recovery action", async () => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    const reload = vi.fn();
    const user = userEvent.setup();

    render(
      <KlineChartBoundary reload={reload} resetKey="600001">
        <BrokenChart error={new Error("canvas failed")} />
      </KlineChartBoundary>,
    );

    expect(screen.getByRole("alert")).toHaveTextContent("图表暂时无法显示");
    expect(screen.getByText("股票详情的其他内容仍可继续查看。")).toBeInTheDocument();
    expect(reload).not.toHaveBeenCalled();

    await user.click(screen.getByRole("button", { name: "刷新页面" }));
    expect(reload).toHaveBeenCalledTimes(1);
  });

  it("automatically reloads a failed lazy chunk only once per session", () => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    const firstReload = vi.fn();
    const error = new Error("Failed to fetch dynamically imported module");
    const first = render(
      <KlineChartBoundary reload={firstReload} resetKey="600001">
        <BrokenChart error={error} />
      </KlineChartBoundary>,
    );

    expect(firstReload).toHaveBeenCalledTimes(1);
    expect(window.sessionStorage.getItem("novae:kline-chunk-retry")).toBe("1");
    first.unmount();

    const secondReload = vi.fn();
    render(
      <KlineChartBoundary reload={secondReload} resetKey="600001">
        <BrokenChart error={error} />
      </KlineChartBoundary>,
    );

    expect(secondReload).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "刷新页面" })).toBeInTheDocument();
  });
});
