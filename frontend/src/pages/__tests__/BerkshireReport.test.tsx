import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { BerkshireReport } from "../BerkshireReport";

const apiMock = vi.hoisted(() => ({
  getSwarmRun: vi.fn(),
}));

vi.mock("@/lib/api", () => ({
  api: apiMock,
}));

describe("BerkshireReport page", () => {
  beforeEach(() => {
    apiMock.getSwarmRun.mockReset();
  });

  it("renders a standalone Berkshire report with markdown tables", async () => {
    apiMock.getSwarmRun.mockResolvedValue({
      id: "berkshire-industry",
      preset_name: "berkshire_industry_research",
      status: "completed",
      created_at: "2026-07-08T00:00:00Z",
      completed_at: "2026-07-08T00:03:00Z",
      final_report: [
        "# 行业研究报告",
        "",
        "| 指标 | 结论 |",
        "| --- | --- |",
        "| 景气度 | 改善 |",
      ].join("\n"),
      tasks: [
        { id: "task-1", status: "completed" },
        { id: "task-2", status: "completed" },
      ],
      agents: [],
    });

    render(
      <MemoryRouter initialEntries={["/berkshire/reports/berkshire-industry"]}>
        <Routes>
          <Route path="/berkshire/reports/:runId" element={<BerkshireReport />} />
        </Routes>
      </MemoryRouter>,
    );

    expect(await screen.findByRole("heading", { name: "行业研究报告" })).toBeInTheDocument();
    expect(screen.getByRole("table")).toBeInTheDocument();
    expect(screen.getByText("景气度")).toBeInTheDocument();
    expect(screen.getByText("改善")).toBeInTheDocument();
    expect(screen.queryByText("第 1 步：选择你要完成的任务")).not.toBeInTheDocument();
  });
});
