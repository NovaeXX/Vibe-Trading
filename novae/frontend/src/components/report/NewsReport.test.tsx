import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { structuredReport } from "../../test/fixtures/report";
import { NewsReport } from "./NewsReport";


describe("NewsReport", () => {
  it("groups investable news and exposes impact direction and evidence", () => {
    render(<NewsReport content={structuredReport} />);

    expect(screen.getByRole("heading", { name: "NOVAE A股新闻日报" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "公司与个股" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "大宗商品" })).toBeInTheDocument();
    const stockTarget = screen.getByText("中际旭创（300308）").closest(".news-target");
    expect(stockTarget).toHaveTextContent("看涨");
    expect(stockTarget).toHaveTextContent("股票");
    expect(screen.getAllByText("看涨")).toHaveLength(1);
    expect(screen.getAllByText("看跌")).toHaveLength(1);
    expect(screen.queryByLabelText("新闻影响摘要")).not.toBeInTheDocument();
    expect(screen.getByText("NOVAE 新闻情报")).toBeInTheDocument();
    expect(screen.queryByText("市场概览")).not.toBeInTheDocument();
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
    expect(screen.getAllByText("待判断")).toHaveLength(2);
    expect(screen.getByText("服务器 Codex 尚未登录")).toBeInTheDocument();
  });
});
