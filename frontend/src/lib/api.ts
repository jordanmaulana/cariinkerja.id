export class ApiError extends Error {
  status: number;
  data: unknown;
  constructor(status: number, message: string, data: unknown) {
    super(message);
    this.status = status;
    this.data = data;
  }
}

export type ApiInit = RequestInit & { skipAuth?: boolean };

export const API_BASE = `${import.meta.env.VITE_API_URL ?? ""}/api/v1`;

const TOKEN_KEY = "token";

export function getToken(): string | null {
  return typeof window === "undefined" ? null : localStorage.getItem(TOKEN_KEY);
}

export function setToken(token: string) {
  localStorage.setItem(TOKEN_KEY, token);
}

export function clearToken() {
  localStorage.removeItem(TOKEN_KEY);
}

export async function api<T>(path: string, init?: ApiInit): Promise<T> {
  const { skipAuth, ...rest } = init ?? {};
  const token = skipAuth ? null : getToken();
  const headers: Record<string, string> = {
    // FormData: the browser sets multipart Content-Type with its boundary.
    ...(rest.body instanceof FormData
      ? {}
      : { "Content-Type": "application/json" }),
    ...((rest.headers as Record<string, string>) ?? {}),
  };
  if (token) headers["Authorization"] = `Token ${token}`;

  const res = await fetch(`${API_BASE}${path}`, { ...rest, headers });
  if (res.status === 204) return undefined as T;

  const text = await res.text();
  const data = text ? JSON.parse(text) : null;
  if (!res.ok) {
    // DRF field errors look like {"title": ["msg"]}; show the first message.
    const fieldMsg =
      data && typeof data === "object"
        ? Object.values(data)
            .flat()
            .find((v) => typeof v === "string")
        : undefined;
    const message =
      (data && (data.detail || fieldMsg || JSON.stringify(data))) ||
      `${res.status} ${res.statusText}`;
    throw new ApiError(res.status, message, data);
  }
  return data as T;
}
