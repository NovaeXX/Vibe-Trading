import { BriefcaseBusiness, LoaderCircle, X } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";

import type { PortfolioPosition, PortfolioPositionInput } from "../../lib/api";
import { formatNumber } from "../../lib/format";

interface PortfolioDialogProps {
  open: boolean;
  position: PortfolioPosition | null;
  onClose: () => void;
  onSubmit: (value: PortfolioPositionInput) => Promise<void>;
}

export function PortfolioDialog({
  open,
  position,
  onClose,
  onSubmit,
}: PortfolioDialogProps) {
  const [symbol, setSymbol] = useState("");
  const [name, setName] = useState("");
  const [quantity, setQuantity] = useState("");
  const [averageCost, setAverageCost] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setSymbol(position?.symbol ?? "");
    setName(position?.name ?? "");
    setQuantity(position ? String(position.quantity) : "");
    setAverageCost(position ? String(position.average_cost) : "");
    setSaving(false);
    setError(null);
  }, [open, position]);

  useEffect(() => {
    if (!open) return;
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    document.addEventListener("keydown", closeOnEscape);
    return () => document.removeEventListener("keydown", closeOnEscape);
  }, [onClose, open]);

  if (!open) return null;

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const normalizedSymbol = symbol.trim();
    const parsedQuantity = Number(quantity);
    const parsedCost = Number(averageCost);
    if (!/^\d{6}$/.test(normalizedSymbol)) {
      setError("请输入 6 位 A 股代码");
      return;
    }
    if (!Number.isFinite(parsedQuantity) || parsedQuantity <= 0) {
      setError("持仓数量必须大于 0");
      return;
    }
    if (!Number.isFinite(parsedCost) || parsedCost <= 0) {
      setError("平均成本必须大于 0");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      await onSubmit({
        market: "A",
        symbol: normalizedSymbol,
        name: name.trim() || undefined,
        quantity: parsedQuantity,
        average_cost: parsedCost,
      });
      onClose();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "持仓保存失败");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="portfolio-dialog-layer" onMouseDown={(event) => event.target === event.currentTarget && onClose()}>
      <section className="portfolio-dialog" role="dialog" aria-modal="true" aria-labelledby="portfolio-dialog-title">
        <header>
          <div>
            <span><BriefcaseBusiness aria-hidden="true" size={16} />券商持仓</span>
            <h2 id="portfolio-dialog-title">{position ? "编辑持仓" : "手动添加持仓"}</h2>
          </div>
          <button className="icon-button" type="button" aria-label="关闭持仓编辑" title="关闭" onClick={onClose}>
            <X aria-hidden="true" size={18} />
          </button>
        </header>
        <form onSubmit={(event) => void submit(event)}>
          <div className="portfolio-form-grid">
            <label>
              <span>股票代码</span>
              <input aria-label="股票代码" inputMode="numeric" maxLength={6} value={symbol} disabled={Boolean(position)} onChange={(event) => setSymbol(event.target.value.replace(/\D/g, ""))} placeholder="例如 600001" autoFocus={!position} />
            </label>
            <label>
              <span>股票名称</span>
              <input aria-label="股票名称" value={name} disabled={Boolean(position)} onChange={(event) => setName(event.target.value)} placeholder="可留空自动识别" />
            </label>
            <label>
              <span>持仓数量</span>
              <input aria-label="持仓数量" type="number" min="0.01" step="0.01" value={quantity} onChange={(event) => setQuantity(event.target.value)} placeholder="股数" />
            </label>
            <label>
              <span>平均成本</span>
              <input aria-label="平均成本" type="number" min="0.001" step="0.001" value={averageCost} onChange={(event) => setAverageCost(event.target.value)} placeholder="元/股" />
            </label>
          </div>
          {position ? (
            <dl className="portfolio-live-summary">
              <div><dt>现价</dt><dd>{formatNumber(position.latest_price)}</dd></div>
              <div><dt>持有市值</dt><dd>{formatNumber(position.market_value)}</dd></div>
              <div><dt>浮动盈亏</dt><dd>{formatNumber(position.unrealized_pnl)}</dd></div>
            </dl>
          ) : null}
          {error ? <p className="portfolio-dialog-error" role="alert">{error}</p> : null}
          <footer>
            <button type="button" onClick={onClose}>取消</button>
            <button className="primary-action" type="submit" disabled={saving}>
              {saving ? <LoaderCircle aria-hidden="true" size={16} /> : null}
              {saving ? "正在保存" : position ? "保存持仓" : "添加持仓"}
            </button>
          </footer>
        </form>
      </section>
    </div>
  );
}
