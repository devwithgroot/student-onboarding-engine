/** Thin typed fetch wrapper. All business rules live on the server; this only moves JSON. */

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public details: Record<string, unknown> = {},
  ) {
    super(message);
  }
}

const TOKEN_KEY = "alcovia.token";

export const tokenStore = {
  get: () => localStorage.getItem(TOKEN_KEY),
  set: (t: string) => localStorage.setItem(TOKEN_KEY, t),
  clear: () => localStorage.removeItem(TOKEN_KEY),
};

type Options = { method?: string; body?: unknown; token?: string | null; headers?: Record<string, string> };

export async function request<T>(path: string, opts: Options = {}): Promise<T> {
  const token = opts.token === undefined ? tokenStore.get() : opts.token;
  const res = await fetch(path, {
    method: opts.method ?? "GET",
    headers: {
      ...(opts.body !== undefined ? { "Content-Type": "application/json" } : {}),
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...opts.headers,
    },
    body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
  });
  const text = await res.text();
  const data = text ? JSON.parse(text) : null;
  if (!res.ok) {
    if (res.status === 401 && token && token === tokenStore.get()) {
      tokenStore.clear();
      window.dispatchEvent(new Event("alcovia:logout"));
    }
    throw toApiError(res.status, data);
  }
  return data as T;
}

function toApiError(status: number, data: unknown): ApiError {
  const body = data as { error?: { code: string; message: string; details?: Record<string, unknown> }; detail?: unknown };
  if (body?.error) return new ApiError(status, body.error.code, body.error.message, body.error.details);
  if (Array.isArray(body?.detail)) {
    // FastAPI/Pydantic validation errors -> readable, field-prefixed messages.
    const msgs = (body.detail as { loc: (string | number)[]; msg: string }[]).map(
      (d) => `${d.loc.filter((l) => l !== "body").join(".")}: ${d.msg.replace(/^Value error, /, "")}`,
    );
    return new ApiError(status, "validation_failed", msgs.join("; "), { fields: body.detail });
  }
  return new ApiError(status, "http_error", `Request failed (${status})`);
}

export const api = {
  get: <T>(path: string) => request<T>(path),
  post: <T>(path: string, body?: unknown, headers?: Record<string, string>) =>
    request<T>(path, { method: "POST", body: body ?? {}, headers }),
  put: <T>(path: string, body: unknown) => request<T>(path, { method: "PUT", body }),
  patch: <T>(path: string, body: unknown) => request<T>(path, { method: "PATCH", body }),
};

export function qs(params: Record<string, string | number | undefined | null>): string {
  const p = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== "") p.set(k, String(v));
  });
  const s = p.toString();
  return s ? `?${s}` : "";
}

export function newIdempotencyKey(): string {
  return crypto.randomUUID();
}
