
const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL ?? "http://127.0.0.1:8000";


export class ApiError extends Error {
  readonly status: number;
  readonly retryAfterSeconds: number | null;
  readonly responseBody: unknown;

  constructor(
    message: string,
    status: number,
    retryAfterSeconds: number | null = null,
    responseBody: unknown = null,
  ) {
    super(message);

    this.name = "ApiError";
    this.status = status;
    this.retryAfterSeconds = retryAfterSeconds;
    this.responseBody = responseBody;
  }

  get isRateLimited(): boolean {
    return this.status === 429;
  }

  get isRetryable(): boolean {
    return this.status === 429 || this.status >= 500;
  }
}


function extractErrorMessage(body: unknown): string | null {
  if (!body || typeof body !== "object") {
    return typeof body === "string" ? body : null;
  }

  const data = body as Record<string, unknown>;

  if (typeof data.detail === "string") {
    return data.detail;
  }

  if (typeof data.message === "string") {
    return data.message;
  }

  if (
    data.detail &&
    typeof data.detail === "object" &&
    "message" in data.detail &&
    typeof (data.detail as Record<string, unknown>).message === "string"
  ) {
    return (data.detail as Record<string, string>).message;
  }

  return null;
}

function parseRetryAfter(value: string | null): number | null {
  if (!value) return null;

  const seconds = Number(value);

  if (Number.isFinite(seconds) && seconds >= 0) {
    return seconds;
  }

  const retryDate = Date.parse(value);

  if (Number.isNaN(retryDate)) {
    return null;
  }

  return Math.max(0, Math.ceil((retryDate - Date.now()) / 1000));
}

async function request<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  let response: Response;

  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      ...options,
      headers: {
        "Content-Type": "application/json",
        ...options.headers,
      },
    });
  } catch {
    throw new ApiError(
      "Cannot connect to the PPA backend. Check that the API server is running.",
      0,
    );
  }

  if (!response.ok) {
    let body: unknown = null;

    try {
      body = await response.json();
    } catch {
      // The response may not contain JSON.
    }

    const message =
      extractErrorMessage(body) ??
      `Request failed (${response.status}).`;

    throw new ApiError(
      message,
      response.status,
      parseRetryAfter(response.headers.get("Retry-After")),
      body,
    );
  }

  if (response.status === 204) {
    return undefined as T;
  }

  return response.json() as Promise<T>;
}

export const apiClient = {
  get<T>(path: string): Promise<T> {
    return request<T>(path, { method: "GET" });
  },

  post<T>(path: string, body: unknown): Promise<T> {
    return request<T>(path, {
      method: "POST",
      body: JSON.stringify(body),
    });
  },

  patch<T>(path: string, body: unknown): Promise<T> {
    return request<T>(path, {
      method: "PATCH",
      body: JSON.stringify(body),
    });
  },

  delete<T>(path: string): Promise<T> {
    return request<T>(path, { method: "DELETE" });
  },
};
