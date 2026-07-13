import { CheckCircle2, LoaderCircle, TriangleAlert } from "lucide-react";

import type { JobState } from "../../lib/api";


interface ReportStatusProps {
  job: JobState | null;
  hasReport: boolean;
}


export function ReportStatus({ job, hasReport }: ReportStatusProps) {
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
      {hasReport ? "事实版已完成" : "等待生成"}
    </span>
  );
}
