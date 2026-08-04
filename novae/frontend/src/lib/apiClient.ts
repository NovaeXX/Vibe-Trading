export interface ApiRequest {
  signal?: AbortSignal;
}

export class ApiError extends Error {
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

export async function readJson<Response>(
  url: string,
  failureLabel: string,
  request: ApiRequest = {},
): Promise<Response> {
  const response = await fetch(url, {
    headers: { Accept: "application/json" },
    cache: "no-store",
    signal: request.signal,
    credentials: "same-origin",
  });
  if (!response.ok) {
    throw new ApiError(`${failureLabel}（${response.status}）`, response.status);
  }
  return (await response.json()) as Response;
}

export async function writeJson<Response>(
  url: string,
  method: "POST" | "PATCH" | "DELETE",
  failureLabel: string,
  body?: unknown,
): Promise<Response> {
  const response = await fetch(url, {
    method,
    headers: body === undefined
      ? { Accept: "application/json" }
      : { Accept: "application/json", "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
    credentials: "same-origin",
  });
  if (!response.ok) {
    throw new ApiError(`${failureLabel}（${response.status}）`, response.status);
  }
  return response.status === 204 ? (undefined as Response) : (await response.json()) as Response;
}
