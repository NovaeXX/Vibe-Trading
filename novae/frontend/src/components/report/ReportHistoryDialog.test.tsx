import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { ReportVersion } from "../../lib/api";
import { structuredReport } from "../../test/fixtures/report";
import { ReportHistoryDialog } from "./ReportHistoryDialog";


const summary: ReportVersion = {
  id: "report-1",
  owner_id: "owner",
  report_type: "daily",
  content_hash: "hash-1",
  status: "succeeded",
  content_markdown: null,
  content: null,
  data_as_of: "2026-07-15T03:20:00Z",
  created_at: "2026-07-15T03:31:00Z",
  metadata: { source_news_count: 32, retained_event_count: 2, analysis_status: "completed" },
};

describe("ReportHistoryDialog", () => {
  it("shows an index on the left and the selected structured report on the right", async () => {
    const user = userEvent.setup();
    render(
      <ReportHistoryDialog
        open
        onClose={vi.fn()}
        loadHistory={vi.fn().mockResolvedValue({ reports: [summary] })}
        loadDetail={vi.fn().mockResolvedValue({
          ...summary,
          content_markdown: "# legacy fallback",
          content: structuredReport,
        })}
      />,
    );

    await user.click(await screen.findByRole("button", { name: /2026年7月15日/ }));

    expect(await screen.findByRole("heading", { name: "NOVAE A股新闻日报" })).toBeInTheDocument();
    expect(screen.getByText("中际旭创上调高速光模块出货预期")).toBeInTheDocument();
    expect(screen.queryByText("研究方向")).not.toBeInTheDocument();
    expect(screen.queryByText("填写值")).not.toBeInTheDocument();
  });

  it("still opens reports created before structured storage was added", async () => {
    render(
      <ReportHistoryDialog
        open
        onClose={vi.fn()}
        loadHistory={vi.fn().mockResolvedValue({ reports: [summary] })}
        loadDetail={vi.fn().mockResolvedValue({
          ...summary,
          content_markdown: "# 旧版日报\n\n旧版正文",
          content: null,
        })}
      />,
    );

    expect(await screen.findByRole("heading", { name: "旧版日报" })).toBeInTheDocument();
    expect(screen.getByText("旧版正文")).toBeInTheDocument();
  });
});
