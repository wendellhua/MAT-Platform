export interface ApiErrorBody {
  code: string;
  message: string;
  detail?: Record<string, any>;
}

export class ApiError extends Error {
  code: string;
  status: number;
  detail: Record<string, any>;

  constructor(status: number, body: ApiErrorBody) {
    super(body.message || `HTTP ${status}`);
    this.status = status;
    this.code = body.code || "HTTP_ERROR";
    this.detail = body.detail || {};
  }
}

export function getStoredToken(): string {
  return localStorage.getItem("mat_access_token") || "";
}

export function setStoredToken(token: string): void {
  if (token) localStorage.setItem("mat_access_token", token);
  else localStorage.removeItem("mat_access_token");
}

export async function apiRequest<T = any>(
  path: string,
  opts: { method?: string; body?: any; query?: Record<string, any> } = {},
): Promise<T> {
  let url = path;
  if (opts.query) {
    const qs = new URLSearchParams();
    Object.entries(opts.query).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== "") qs.set(k, String(v));
    });
    const s = qs.toString();
    if (s) url += (url.includes("?") ? "&" : "?") + s;
  }

  const headers: Record<string, string> = {};
  const token = getStoredToken();
  if (token) headers.Authorization = `Bearer ${token}`;

  let bodyPayload: BodyInit | undefined;
  if (opts.body !== undefined) {
    if (opts.body instanceof FormData) {
      bodyPayload = opts.body;
    } else {
      headers["Content-Type"] = "application/json";
      bodyPayload = JSON.stringify(opts.body);
    }
  }

  const res = await fetch(url, {
    method: opts.method || "GET",
    headers,
    body: bodyPayload,
  });

  if (res.status === 204) return undefined as T;

  const text = await res.text();
  const data = text ? JSON.parse(text) : {};
  if (!res.ok) {
    if (res.status === 401 && !path.includes("/auth/login")) {
      setStoredToken("");
      if (window.location.hash !== "#/login") {
        window.location.hash = "#/login";
      }
    }
    throw new ApiError(res.status, data);
  }
  return data as T;
}
