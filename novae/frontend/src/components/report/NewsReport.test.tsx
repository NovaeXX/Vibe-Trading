import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { structuredReport } from "../../test/fixtures/report";
import { NewsReport } from "./NewsReport";


describe("NewsReport", () => {
  it("groups investable news and exposes impact direction and evidence", () => {
    render(<NewsReport content={structuredReport} />);

    expect(screen.getByRole("heading", { name: "NOVAE A股新闻日报" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "重要事件总结" })).toBeInTheDocument();
    expect(screen.getByText("AI 数据中心需求增长，高速光模块出货预期上调。")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "产业公司" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "大宗跨市" })).toBeInTheDocument();
    const stockTarget = screen.getByText("中际旭创（300308）").closest(".news-target");
    expect(stockTarget).toHaveTextContent("股票·中际旭创（300308）·看涨");
    expect(stockTarget?.lastElementChild).toHaveTextContent("看涨");
    expect(screen.getAllByText("看涨")).toHaveLength(1);
    expect(screen.getAllByText("看跌")).toHaveLength(2);
    expect(screen.getByText("中际旭创表示，AI 数据中心客户需求继续增长，并上调高速光模块出货预期。")).toHaveClass("news-event-content");
    expect(screen.getByText("AI 数据中心需求增长，对高速光模块订单形成正向支撑。")).toHaveClass("news-event-analysis");
    expect(screen.queryByLabelText("新闻影响摘要")).not.toBeInTheDocument();
    expect(screen.getByText("NOVAE 新闻情报")).toBeInTheDocument();
    expect(screen.queryByText("市场概览")).not.toBeInTheDocument();
  });

  it("filters news through three compact business categories without refetching", async () => {
    const user = userEvent.setup();
    render(<NewsReport content={structuredReport} />);

    expect(screen.getByRole("tab", { name: "政策监管" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "产业公司" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "大宗跨市" })).toBeInTheDocument();

    await user.click(screen.getByRole("tab", { name: "产业公司" }));
    expect(screen.getByText("中际旭创上调高速光模块出货预期")).toBeInTheDocument();
    expect(screen.queryByText("布伦特原油在减产消息后走高")).not.toBeInTheDocument();

    await user.click(screen.getByRole("tab", { name: "大宗跨市" }));
    expect(screen.getByText("布伦特原油在减产消息后走高")).toBeInTheDocument();
    expect(screen.queryByText("中际旭创上调高速光模块出货预期")).not.toBeInTheDocument();
  });

  it("clearly labels a facts-only fallback", () => {
    render(
      <NewsReport
        content={{
          ...structuredReport,
          status: "facts_only",
          events: structuredReport.events.map((event) => ({
            ...event,
            direction: "unknown",
            strength: null,
            horizon: null,
          })),
          warnings: ["服务器 Codex 尚未登录"],
        }}
      />,
    );

    expect(screen.getByText("事实已收集，方向尚未完成分析")).toBeInTheDocument();
    expect(screen.queryByText("待判断")).not.toBeInTheDocument();
    expect(screen.queryByText("影响解读")).not.toBeInTheDocument();
    expect(screen.queryByText("仍需结合正式公告确认。")).not.toBeInTheDocument();
    expect(screen.getByText("中际旭创表示，AI 数据中心客户需求继续增长，并上调高速光模块出货预期。")).toBeInTheDocument();
    expect(screen.getByText("服务器 Codex 尚未登录")).toBeInTheDocument();
  });

  it("keeps historical reports readable when the content field is absent", () => {
    render(
      <NewsReport
        content={{
          ...structuredReport,
          events: structuredReport.events.map(({ content: _content, ...event }) => event),
        }}
      />,
    );

    expect(screen.getByText("AI 数据中心需求增长，对高速光模块订单形成正向支撑。")).toHaveClass("news-event-content");
    expect(screen.queryByText("影响解读")).not.toBeInTheDocument();
  });
});
