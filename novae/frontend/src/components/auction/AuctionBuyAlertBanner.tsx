import { BellRing, ChevronDown, ChevronUp, X } from "lucide-react";
import { useEffect, useState } from "react";

import { formatNumber } from "../../lib/format";
import type { AuctionBuyAlert } from "./auctionBuyAlerts";

export interface AuctionBuyAlertBannerProps {
  alerts: AuctionBuyAlert[];
  onDismiss: (key: string) => void;
  onOpen: (alert: AuctionBuyAlert) => void;
}

function formatAlertTime(value: string): string {
  const match = value.match(/T(\d{2}:\d{2})/);
  return match?.[1] ?? "--:--";
}

export function AuctionBuyAlertBanner({ alerts, onDismiss, onOpen }: AuctionBuyAlertBannerProps) {
  const [expanded, setExpanded] = useState(false);
  useEffect(() => {
    if (alerts.length <= 3) setExpanded(false);
  }, [alerts.length]);

  if (!alerts.length) return null;
  const visibleAlerts = expanded ? alerts : alerts.slice(0, 3);
  const hiddenCount = alerts.length - visibleAlerts.length;

  return (
    <section className="auction-buy-alerts" aria-label="打板买入提醒">
      <header>
        <span className="auction-buy-alerts-icon"><BellRing aria-hidden="true" size={18} /></span>
        <div><strong>打板买入提醒</strong><span>{alerts.length} 个信号</span></div>
      </header>
      <div className="auction-buy-alert-list">
        {visibleAlerts.map((alert) => (
          <article className="auction-buy-alert-item" key={alert.key}>
            <button
              type="button"
              className="auction-buy-alert-main"
              aria-label={`查看${alert.name}详情`}
              onClick={() => onOpen(alert)}
            >
              <span className="auction-buy-alert-stock"><small>买入标的</small><strong>{alert.name} · {alert.exchange} {alert.code}</strong></span>
              <span><small>触发方式</small><strong>{alert.triggerLabel}</strong></span>
              <span><small>{alert.priceLabel}</small><strong>{formatNumber(alert.price)}</strong></span>
              <span><small>触发时间</small><strong>{formatAlertTime(alert.triggeredAt)}</strong></span>
              <span className="auction-buy-alert-state"><small>当前状态</small><strong>模拟状态 · {alert.stateLabel}</strong></span>
            </button>
            <button
              type="button"
              className="auction-buy-alert-dismiss"
              aria-label={`关闭${alert.name}提醒`}
              title="关闭本次提醒"
              onClick={() => onDismiss(alert.key)}
            ><X aria-hidden="true" size={17} /></button>
          </article>
        ))}
      </div>
      {alerts.length > 3 ? (
        <button type="button" className="auction-buy-alert-expand" onClick={() => setExpanded((value) => !value)}>
          {expanded ? <><ChevronUp aria-hidden="true" size={15} />收起提醒</> : <><ChevronDown aria-hidden="true" size={15} />展开其余 {hiddenCount} 条</>}
        </button>
      ) : null}
    </section>
  );
}
