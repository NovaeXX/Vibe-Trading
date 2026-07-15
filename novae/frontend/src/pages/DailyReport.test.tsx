import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { DailyReportReadResponse, JobState, ReportVersion } from "../lib/api";
import { structuredReport } from "../test/fixtures/report";
import { DailyReportPage } from "./DailyReport";


const report: ReportVersion = {
  id: "report-1",
  owner_id: "owner",
  report_type: "daily",
  content_hash: "hash-1",
  status: "succeeded",
  content_markdown: "# NOVAE A股新闻日报",
  content: structuredReport,
  data_as_of: "2026-07-15T03:20:00Z",
  created_at: "2026-07-15T03:31:00Z",
  metadata: {
    window_start: structuredReport.window_start,
    window_end: structuredReport.window_end,
    source_news_count: 32,
    retained_event_count: 2,
    analysis_status: "completed",
  },
};

const succeededJob: JobState = {
  id: "job-1",
  kind: "daily_report:owner",
  status: "succeeded",
  started_at: "2026-07-15T03:30:00Z",
  finished_at: "2026-07-15T03:31:00Z",
  error: null,
  created_at: "2026-07-15T03:30:00Z",
  updated_at: "2026-07-15T03:31:00Z",
};

const runningJob: JobState = {
  ...succeededJob,
  status: "running",
  finished_at: null,
};

function latest(value: ReportVersion | null): DailyReportReadResponse {
  return { report: value, refresh_job: null, message: value ? null : "每日日报尚未生成" };
}

describe("DailyReportPage", () => {
  it("shows the structured news report and its useful summary", async () => {
    render(
      <DailyReportPage
        loadLatest={vi.fn().mockResolvedValue(latest(report))}
        ensureReport={vi.fn().mockResolvedValue(latest(report))}
        generateReport={vi.fn()}
        loadStatus={vi.fn()}
      />,
    );

    expect(await screen.findByRole("heading", { name: "NOVAE A股新闻日报" })).toBeInTheDocument();
    expect(screen.getByText("原始新闻")).toBeInTheDocument();
    expect(screen.getByText("32 条")).toBeInTheDocument();
    expect(screen.getByText("有效事件")).toBeInTheDocument();
    expect(screen.getByText("2 条")).toBeInTheDocument();
    expect(screen.getAllByText("AI 分析完成")).toHaveLength(2);
    expect(screen.queryByText("市场阶段")).not.toBeInTheDocument();
  });

  it("automatically ensures the latest report and reloads when complete", async () => {
    const loadLatest = vi
      .fn()
      .mockResolvedValueOnce(latest(null))
      .mockResolvedValueOnce(latest(report));
    const ensureReport = vi.fn().mockResolvedValue({
      report: null,
      refresh_job: runningJob,
      message: "正在根据最新新闻生成日报",
    });
    const loadStatus = vi.fn().mockResolvedValue(succeededJob);

    render(
      <DailyReportPage
        loadLatest={loadLatest}
        ensureReport={ensureReport}
        generateReport={vi.fn()}
        loadStatus={loadStatus}
        pollIntervalMs={10}
      />,
    );

    await waitFor(() => expect(ensureReport).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(loadStatus).toHaveBeenCalled());
    expect(await screen.findByRole("heading", { name: "NOVAE A股新闻日报" })).toBeInTheDocument();
    expect(loadLatest).toHaveBeenCalledTimes(2);
  });

  it("allows a manual refresh without hiding the old report", async () => {
    const user = userEvent.setup();
    const generateReport = vi.fn().mockResolvedValue(runningJob);
    render(
      <DailyReportPage
        loadLatest={vi.fn().mockResolvedValue(latest(report))}
        ensureReport={vi.fn().mockResolvedValue(latest(report))}
        generateReport={generateReport}
        loadStatus={vi.fn().mockResolvedValue(succeededJob)}
      />,
    );

    await user.click(await screen.findByRole("button", { name: "生成最新日报" }));

    expect(generateReport).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("heading", { name: "NOVAE A股新闻日报" })).toBeInTheDocument();
    expect(await screen.findByText("新日报正在生成，当前继续显示上一版本。")).toBeInTheDocument();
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
        ensureReport={vi.fn().mockResolvedValue({ report, refresh_job: failed, message: null })}
        generateReport={vi.fn()}
        loadStatus={vi.fn()}
      />,
    );

    expect(await screen.findByText("新闻数据不是最新状态")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "NOVAE A股新闻日报" })).toBeInTheDocument();
  });
});
