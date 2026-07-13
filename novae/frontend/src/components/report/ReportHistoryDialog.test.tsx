import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { ReportVersion } from "../../lib/api";
import { ReportHistoryDialog } from "./ReportHistoryDialog";


const summary: ReportVersion = {
  id: "report-1",
  owner_id: "owner",
  report_type: "daily",
  content_hash: "hash-1",
  status: "succeeded",
  content_markdown: null,
  data_as_of: "2026-07-13T08:30:00Z",
  created_at: "2026-07-13T08:31:00Z",
  metadata: { market_phase_label: "盘中", news_count: 12 },
};

describe("ReportHistoryDialog", () => {
  it("shows an index on the left and only the selected report body on the right", async () => {
    const user = userEvent.setup();
    render(
      <ReportHistoryDialog
        open
        onClose={vi.fn()}
        loadHistory={vi.fn().mockResolvedValue({ reports: [summary] })}
        loadDetail={vi.fn().mockResolvedValue({
          ...summary,
          content_markdown: "# 7月13日日报\n\n正文内容",
        })}
      />,
    );

    await user.click(await screen.findByRole("button", { name: /2026年7月13日/ }));

    expect(await screen.findByRole("heading", { name: "7月13日日报" })).toBeInTheDocument();
    expect(screen.getByText("正文内容")).toBeInTheDocument();
    expect(screen.queryByText("研究方向")).not.toBeInTheDocument();
    expect(screen.queryByText("填写值")).not.toBeInTheDocument();
  });
});
