import { CheckCircle2, LoaderCircle, TriangleAlert } from "lucide-react";

import type { AnalysisStatus, JobState } from "../../lib/api";


interface ReportStatusProps {
  job: JobState | null;
  hasReport: boolean;
  analysisStatus: AnalysisStatus | null;
}


export function ReportStatus({ job, hasReport, analysisStatus }: ReportStatusProps) {
  if (job?.status === "queued" || job?.status === "running") {
    return (
      <span className="report-status" data-state="running" role="status">
        <LoaderCircle aria-hidden="true" size={14} />
        正在生成
      </span>
    );
  }
  if (job?.status === "failed") {
    return (
      <span className="report-status" data-state="failed">
        <TriangleAlert aria-hidden="true" size={14} />
        生成失败
      </span>
    );
  }
  return (
    <span className="report-status" data-state={hasReport ? "ready" : "empty"}>
      <CheckCircle2 aria-hidden="true" size={14} />
      {hasReport
        ? analysisStatus === "completed" ? "AI 分析完成" : "事实版已完成"
        : "等待生成"}
    </span>
  );
}
