import type { ReactNode } from "react";

interface StockIdentityProps {
  name: string;
  code: string;
  action?: ReactNode;
}

export function StockIdentity({ name, code, action }: StockIdentityProps) {
  return (
    <div className="stock-cell">
      <div className="stock-name-line has-inline-code">
        <span className="stock-identity-copy">
          <strong>{name}</strong>
          <span className="stock-code-inline">{code}</span>
        </span>
        {action}
      </div>
    </div>
  );
}
