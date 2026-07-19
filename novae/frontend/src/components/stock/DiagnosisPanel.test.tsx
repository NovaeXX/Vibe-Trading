import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { StockDiagnosis } from "../../lib/api";
import { DiagnosisPanel } from "./DiagnosisPanel";

const diagnosis: StockDiagnosis = {
  code: "600001",
  exchange: "SH",
  name: "甲公司",
  current_price: 12,
  generated_at: "2026-07-19T15:01:00+08:00",
  data_as_of: "2026-07-19T15:00:00+08:00",
  overall_score: 73,
  conclusion: "趋势回踩后进入可执行区，但仍需控制风险。",
  dimensions: [
    {
      code: "technical",
      name: "技术面",
      score: 82,
      conclusion: "趋势保持多头。",
      evidence: ["RSI(14) 42.5", "ATR(14) 0.68"],
      as_of: "2026-07-19T15:00:00+08:00",
      completeness_pct: 100,
      sources: ["mootdx"],
    },
    {
      code: "news",
      name: "消息面",
      score: null,
      conclusion: "近期消息样本不足。",
      evidence: [],
      completeness_pct: 0,
      sources: [],
      unavailable_reason: "暂无有效新闻",
    },
  ],
  technical: null,
  entry_plan: {
    state: "ready",
    setup: "trend_pullback",
    entry_low: 11.8,
    entry_high: 12.1,
    target_low: 13,
    target_high: 13.6,
    stop_loss: 11.2,
    trailing_stop: 11.5,
    risk_reward_ratio: 1.8,
    break_even_win_rate: 35.7,
    missing_conditions: [],
    trigger: "回踩区企稳",
    rationale: "趋势、位置与风险收益比同时满足。",
  },
  warnings: [],
  cached: false,
};

describe("DiagnosisPanel", () => {
  it("does not consume diagnosis resources until the user starts it", async () => {
    const user = userEvent.setup();
    const diagnose = vi.fn().mockResolvedValue(diagnosis);
    render(<DiagnosisPanel code="600001" diagnose={diagnose} />);

    expect(diagnose).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "开始五维诊股" }));

    expect(await screen.findByText("趋势回踩后进入可执行区，但仍需控制风险。")).toBeInTheDocument();
    expect(screen.getByText("入场信号已确认")).toBeInTheDocument();
    expect(screen.getByText("技术面")).toBeInTheDocument();
    expect(screen.getByText("消息面")).toBeInTheDocument();
    expect(diagnose).toHaveBeenCalledWith("600001", { forceRefresh: false });
  });

  it("can explicitly refresh an existing diagnosis", async () => {
    const user = userEvent.setup();
    const diagnose = vi.fn().mockResolvedValue(diagnosis);
    render(<DiagnosisPanel code="600001" diagnose={diagnose} />);

    await user.click(screen.getByRole("button", { name: "开始五维诊股" }));
    await screen.findByText("技术面");
    await user.click(screen.getByRole("button", { name: "重新诊股" }));

    expect(diagnose).toHaveBeenLastCalledWith("600001", { forceRefresh: true });
  });
});
