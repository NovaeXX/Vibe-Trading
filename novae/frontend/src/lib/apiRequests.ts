import { loadConnectionSettings } from "./connectionSettings";
import { readJson, writeJson, type ApiRequest } from "./apiClient";
import type {
  AnnouncementContent,
  AnnouncementListResponse,
  AuthStatus,
  ConnectRequest,
  DailyReportReadResponse,
  DecisionSnapshot,
  DecisionSnapshotBatch,
  GlobalObservationPayload,
  IndustryIndexDetail,
  InstrumentId,
  JobState,
  KlineInterval,
  KlineSeries,
  LiveQuoteBatch,
  MarketCode,
  MarketOverviewPayload,
  MarketOverviewRequest,
  PortfolioPosition,
  PortfolioPositionInput,
  PortfolioPositionsResponse,
  PortfolioPositionUpdate,
  PotentialReadResponse,
  RadarReadResponse,
  ReportHistoryResponse,
  ReportVersion,
  ServerWatchlist,
  ServerWatchlistItem,
  SparklineBatch,
  StockDiagnosis,
} from "./api";

export async function getMarketOverview(
  request: MarketOverviewRequest = {},
): Promise<MarketOverviewPayload> {
  const query = request.force ? "?refresh=true" : "";
  const response = await fetch(`/api/novae/v1/market/overview${query}`, {
    headers: { Accept: "application/json" },
    cache: "no-store",
    signal: request.signal,
  });
  if (!response.ok) {
    throw new Error(`市场数据请求失败（${response.status}）`);
  }
  return (await response.json()) as MarketOverviewPayload;
}

export async function getGlobalObservation(
  request: MarketOverviewRequest = {},
): Promise<GlobalObservationPayload> {
  const query = request.force ? "?refresh=true" : "";
  return readJson(
    `/api/novae/v1/global-observation${query}`,
    "全球市场数据请求失败",
    request,
  );
}

export async function getGlobalIndustry(
  industryId: string,
  category: string,
  request: MarketOverviewRequest = {},
): Promise<IndustryIndexDetail> {
  const params = new URLSearchParams({ category });
  if (request.force) params.set("refresh", "true");
  return readJson(
    `/api/novae/v1/global-observation/industries/${encodeURIComponent(industryId)}?${params.toString()}`,
    "产业成分数据请求失败",
    request,
  );
}

export function getRadarRanking(request: ApiRequest = {}): Promise<RadarReadResponse> {
  return readJson("/api/novae/v1/radar", "实时雷达请求失败", request);
}

export function getPotentialRanking(
  request: ApiRequest = {},
): Promise<PotentialReadResponse> {
  return readJson("/api/novae/v1/potential", "高倍潜力请求失败", request);
}

export function getLiveQuotes(
  symbols: string[],
  request: ApiRequest = {},
): Promise<LiveQuoteBatch> {
  const query = encodeURIComponent(symbols.join(","));
  return readJson(`/api/novae/v1/quotes?symbols=${query}`, "实时行情请求失败", request);
}

export function getSparklines(
  symbols: string[],
  request: ApiRequest = {},
): Promise<SparklineBatch> {
  const query = encodeURIComponent(symbols.join(","));
  return readJson(`/api/novae/v1/sparklines?symbols=${query}`, "分时走势请求失败", request);
}

export function getStockKline(
  code: string,
  request: ApiRequest & { interval?: KlineInterval; limit?: number } = {},
): Promise<KlineSeries> {
  const { interval = "1d", limit = 260, ...apiRequest } = request;
  return readJson(
    `/api/novae/v1/stocks/${encodeURIComponent(code)}/kline?interval=${encodeURIComponent(interval)}&limit=${limit}`,
    "K 线请求失败",
    apiRequest,
  );
}

export function getStockAnnouncements(
  code: string,
  limit = 20,
  request: ApiRequest = {},
): Promise<AnnouncementListResponse> {
  return readJson(
    `/api/novae/v1/stocks/${encodeURIComponent(code)}/announcements?limit=${limit}`,
    "公告列表请求失败",
    request,
  );
}

export function getAnnouncementContent(
  announcementId: string,
  request: ApiRequest = {},
): Promise<AnnouncementContent> {
  return readJson(
    `/api/novae/v1/announcements/${encodeURIComponent(announcementId)}`,
    "公告全文请求失败",
    request,
  );
}

export function getAuthStatus(request: ApiRequest = {}): Promise<AuthStatus> {
  return readJson("/api/novae/v1/auth/session", "授权状态请求失败", request);
}

export function createAuthSession(credential: string): Promise<AuthStatus> {
  return writeJson("/api/novae/v1/auth/session", "POST", "授权失败", { credential });
}

export function connect(request: ConnectRequest): Promise<AuthStatus> {
  return writeJson("/api/novae/v1/auth/connect", "POST", "连接失败", request);
}

export function deleteAuthSession(): Promise<void> {
  return writeJson("/api/novae/v1/auth/session", "DELETE", "退出授权失败");
}

export function getServerWatchlist(request: ApiRequest = {}): Promise<ServerWatchlist> {
  return readJson("/api/novae/v1/watchlists", "服务器自选读取失败", request);
}

export function addServerWatchlistItem(
  item: InstrumentId & { name: string },
): Promise<ServerWatchlistItem> {
  return writeJson("/api/novae/v1/watchlists/items", "POST", "自选股同步失败", item);
}

export function removeServerWatchlistItem({ market, symbol }: InstrumentId): Promise<void> {
  return writeJson(
    `/api/novae/v1/watchlists/items/${encodeURIComponent(market)}/${encodeURIComponent(symbol)}`,
    "DELETE",
    "取消自选同步失败",
  );
}

export function getLatestDailyReport(request: ApiRequest = {}): Promise<DailyReportReadResponse> {
  return readJson("/api/novae/v1/reports/daily/latest", "每日日报读取失败", request);
}

export function getPortfolioPositions(
  request: ApiRequest = {},
): Promise<PortfolioPositionsResponse> {
  return readJson("/api/novae/v1/portfolios/positions", "持仓读取失败", request);
}

export function createPortfolioPosition(
  position: PortfolioPositionInput,
): Promise<PortfolioPosition> {
  return writeJson("/api/novae/v1/portfolios/positions", "POST", "持仓添加失败", position);
}

export function updatePortfolioPosition(
  market: MarketCode,
  symbol: string,
  update: PortfolioPositionUpdate,
): Promise<PortfolioPosition> {
  return writeJson(
    `/api/novae/v1/portfolios/positions/${encodeURIComponent(market)}/${encodeURIComponent(symbol)}`,
    "PATCH",
    "持仓更新失败",
    update,
  );
}

export function deletePortfolioPosition(market: MarketCode, symbol: string): Promise<void> {
  return writeJson(
    `/api/novae/v1/portfolios/positions/${encodeURIComponent(market)}/${encodeURIComponent(symbol)}`,
    "DELETE",
    "持仓删除失败",
  );
}

export function getStockDecision(code: string): Promise<DecisionSnapshot> {
  return readJson(
    `/api/novae/v1/stocks/${encodeURIComponent(code)}/decision`,
    "股票决策快照读取失败",
  );
}

export function getStockDecisions(codes: string[]): Promise<DecisionSnapshotBatch> {
  return writeJson(
    "/api/novae/v1/stocks/decisions",
    "POST",
    "自选股决策快照读取失败",
    { codes },
  );
}

export function diagnoseStock(
  code: string,
  options: { forceRefresh?: boolean } = {},
): Promise<StockDiagnosis> {
  const query = options.forceRefresh ? "?force_refresh=true" : "";
  return writeJson(
    `/api/novae/v1/stocks/${encodeURIComponent(code)}/diagnosis${query}`,
    "POST",
    "诊股失败",
  );
}

function dailyReportRequestBody() {
  const settings = loadConnectionSettings();
  if (!settings) return undefined;
  return {
    analysis: {
      kind: "personal_api" as const,
      provider: settings.provider,
      model: settings.model,
      base_url: settings.baseUrl,
      api_key: settings.apiKey,
    },
  };
}

export function generateDailyReport(): Promise<JobState> {
  return writeJson(
    "/api/novae/v1/reports/daily/generate",
    "POST",
    "每日日报生成失败",
    dailyReportRequestBody(),
  );
}

export function ensureDailyReport(): Promise<DailyReportReadResponse> {
  return writeJson(
    "/api/novae/v1/reports/daily/ensure",
    "POST",
    "每日日报读取失败",
    dailyReportRequestBody(),
  );
}

export function getDailyReportStatus(request: ApiRequest = {}): Promise<JobState> {
  return readJson("/api/novae/v1/reports/daily/status", "日报状态读取失败", request);
}

export function getDailyReportHistory(query?: string): Promise<ReportHistoryResponse> {
  const params = new URLSearchParams({ limit: "100" });
  if (query?.trim()) params.set("query", query.trim());
  return readJson(`/api/novae/v1/reports/daily/history?${params.toString()}`, "报告历史读取失败");
}

export function getReportDetail(reportId: string): Promise<ReportVersion> {
  return readJson(`/api/novae/v1/reports/${encodeURIComponent(reportId)}`, "报告正文读取失败");
}
