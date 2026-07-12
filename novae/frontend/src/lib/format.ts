export function formatNumber(
  value: number | null | undefined,
  digits = 2,
): string {
  if (value === null || value === undefined) return "--";
  return new Intl.NumberFormat("zh-CN", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(value);
}

export function formatPct(value: number | null | undefined): string {
  if (value === null || value === undefined) return "--";
  const prefix = value > 0 ? "+" : "";
  return `${prefix}${value.toFixed(2)}%`;
}

export function movementClass(value: number | null | undefined): string {
  if (value === null || value === undefined || value === 0) return "market-flat";
  return value > 0 ? "market-up" : "market-down";
}

export function formatMarketCap(value: number | null | undefined): string {
  if (value === null || value === undefined) return "--";
  const yi = value / 100_000_000;
  if (yi >= 10_000) return `${(yi / 10_000).toFixed(2)} 万亿`;
  return `${yi.toFixed(1)} 亿`;
}

export function formatBeijingTime(value: string | undefined): string {
  if (!value) return "--";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return "--";
  return new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Shanghai",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  }).format(parsed);
}
