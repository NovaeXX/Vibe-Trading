import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { StockDrawerBoundary } from "./StockDrawerBoundary";

function BrokenDetail(): never {
  throw new Error("invalid detail payload");
}

describe("StockDrawerBoundary", () => {
  it("keeps a closeable detail shell visible when an unexpected render error occurs", async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    const log = vi.spyOn(console, "error").mockImplementation(() => undefined);

    render(
      <StockDrawerBoundary resetKey="A:600000" onClose={onClose}>
        <BrokenDetail />
      </StockDrawerBoundary>,
    );

    expect(screen.getByRole("dialog", { name: "详情暂时无法显示" })).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("列表数据不受影响");
    await user.click(screen.getAllByRole("button", { name: "关闭股票详情" })[0]);
    expect(onClose).toHaveBeenCalledTimes(1);
    log.mockRestore();
  });
});
