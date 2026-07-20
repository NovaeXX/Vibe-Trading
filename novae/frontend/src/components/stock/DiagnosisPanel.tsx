import { LoaderCircle, RefreshCw, Stethoscope, TriangleAlert } from "lucide-react";
import { useEffect, useState } from "react";

import {
  diagnoseStock,
  type StockDiagnosis,
} from "../../lib/api";
import { entryDetailStateLabels } from "../../lib/ranking";
import { InfoPopover } from "../observation/InfoPopover";

interface DiagnosisPanelProps {
  code: string;
  diagnose?: typeof diagnoseStock;
}

export function DiagnosisPanel({ code, diagnose = diagnoseStock }: DiagnosisPanelProps) {
  const [result, setResult] = useState<StockDiagnosis | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setResult(null);
    setLoading(false);
    setError(null);
  }, [code]);

  const run = async (forceRefresh: boolean) => {
    setLoading(true);
    setError(null);
    try {
      setResult(await diagnose(code, { forceRefresh }));
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "诊股暂不可用");
    } finally {
      setLoading(false);
    }
  };

  if (!result) {
    return (
      <section className="diagnosis-empty" aria-label="五维诊股">
        <Stethoscope aria-hidden="true" size={24} />
        <div>
          <h3>五维诊股</h3>
          <p>按需整合技术面、消息面、资金面、财务和估值；不会在打开详情时自动运行。</p>
        </div>
        <button type="button" disabled={loading} onClick={() => void run(false)}>
          {loading ? <LoaderCircle aria-hidden="true" size={16} /> : null}
          {loading ? "正在诊断" : "开始五维诊股"}
        </button>
        {error ? <p className="diagnosis-error" role="alert"><TriangleAlert aria-hidden="true" size={15} />{error}</p> : null}
      </section>
    );
  }

  return (
    <section className="diagnosis-panel" aria-label="五维诊股结果">
      <header>
        <div>
          <span>综合诊断</span>
          <strong>{result.overall_score?.toFixed(1) ?? "--"}</strong>
        </div>
        <button type="button" aria-label="重新诊股" title="重新诊股" disabled={loading} onClick={() => void run(true)}>
          {loading ? <LoaderCircle aria-hidden="true" size={16} /> : <RefreshCw aria-hidden="true" size={16} />}
          重新诊股
        </button>
      </header>
      <div className="diagnosis-conclusion">
        <div>
          <span>当前判断</span>
          <strong data-entry={result.entry_plan.state}>{entryDetailStateLabels[result.entry_plan.state]}</strong>
        </div>
        <p>{result.conclusion}</p>
      </div>
      <div className="diagnosis-dimensions">
        {result.dimensions.map((dimension) => (
          <article key={dimension.code} data-available={dimension.score !== null}>
            <header>
              <h3>{dimension.name}</h3>
              <strong>{dimension.score?.toFixed(1) ?? "待补充"}</strong>
            </header>
            <p>{dimension.conclusion}</p>
            {dimension.evidence.length ? <ul>{dimension.evidence.map((item) => <li key={item}>{item}</li>)}</ul> : null}
            {dimension.unavailable_reason ? <small>{dimension.unavailable_reason}</small> : null}
          </article>
        ))}
      </div>
      <footer className="diagnosis-method">
        <span>数据时间 {new Date(result.data_as_of).toLocaleString("zh-CN", { hour12: false })}</span>
        <InfoPopover label="查看诊股方法与来源">
          <strong>计算方法与数据来源</strong>
          <span>技术面使用日 K 线的 MA、ATR(14)、RSI(14)；其余维度来自 NOVAE 新闻、资金流、财报、估值、龙虎榜、解禁与公告。缺失数据不会被虚构为中性分。</span>
        </InfoPopover>
      </footer>
    </section>
  );
}
