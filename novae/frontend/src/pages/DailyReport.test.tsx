import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { DailyReportReadResponse, JobState, ReportVersion } from "../lib/api";
import { DailyReportPage } from "./DailyReport";


const report: ReportVersion = {
  id: "report-1",
  owner_id: "owner",
  report_type: "daily",
  content_hash: "hash-1",
  status: "succeeded",
  content_markdown: "# NOVAE A股每日日报\n\n## 今日先看\n\n- 新闻总量：12 条。",
  data_as_of: "2026-07-13T08:30:00Z",
  created_at: "2026-07-13T08:31:00Z",
  metadata: {
    window_start: "2026-07-10T15:00:00+08:00",
    window_end: "2026-07-13T16:30:00+08:00",
    news_count: 12,
    important_news_count: 3,
    market_phase_label: "盘中",
    ai_status: "not_requested",
  },
};

const succeededJob: JobState = {
  id: "job-1",
  kind: "daily_report",
  status: "succeeded",
  started_at: "2026-07-13T08:30:00Z",
  finished_at: "2026-07-13T08:31:00Z",
  error: null,
  created_at: "2026-07-13T08:30:00Z",
  updated_at: "2026-07-13T08:31:00Z",
};

function latest(value: ReportVersion | null): DailyReportReadResponse {
  return { report: value, refresh_job: null, message: value ? null : "每日日报尚未生成" };
}

describe("DailyReportPage", () => {
  it("shows the latest successful report instead of a placeholder", async () => {
    render(
      <DailyReportPage
        loadLatest={vi.fn().mockResolvedValue(latest(report))}
        generateReport={vi.fn()}
        loadStatus={vi.fn()}
      />,
    );

    expect(await screen.findByRole("heading", { name: "NOVAE A股每日日报" })).toBeInTheDocument();
    expect(screen.getByText("新闻总量：12 条。")).toBeInTheDocument();
    expect(screen.getByText("盘中")).toBeInTheDocument();
    expect(screen.queryByText("功能即将接入")).not.toBeInTheDocument();
  });

  it("generates from the empty state and reloads the completed report", async () => {
    const user = userEvent.setup();
    const loadLatest = vi
      .fn()
      .mockResolvedValueOnce(latest(null))
      .mockResolvedValueOnce(latest(report));
    const generateReport = vi.fn().mockResolvedValue({
      ...succeededJob,
      status: "running",
      finished_at: null,
    });
    const loadStatus = vi.fn().mockResolvedValue(succeededJob);

    render(
      <DailyReportPage
        loadLatest={loadLatest}
        generateReport={generateReport}
        loadStatus={loadStatus}
        pollIntervalMs={10}
      />,
    );

    await user.click(await screen.findByRole("button", { name: "生成最新日报" }));

    await waitFor(() => expect(loadStatus).toHaveBeenCalled());
    expect(await screen.findByRole("heading", { name: "NOVAE A股每日日报" })).toBeInTheDocument();
    expect(loadLatest).toHaveBeenCalledTimes(2);
  });

  it("keeps the old report visible when generation fails", async () => {
    const failed: JobState = {
      ...succeededJob,
      status: "failed",
      error: "新闻数据不是最新状态",
    };
    render(
      <DailyReportPage
        loadLatest={vi.fn().mockResolvedValue({
          report,
          refresh_job: failed,
          message: null,
        })}
        generateReport={vi.fn()}
        loadStatus={vi.fn()}
      />,
    );

    expect(await screen.findByText("新闻数据不是最新状态")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "NOVAE A股每日日报" })).toBeInTheDocument();
  });
});
