function storedApiToken(): string {
  try {
    return localStorage.getItem("sensei_api_token") ?? "";
  } catch {
    return "";
  }
}

export function saveApiToken(token: string) {
  try {
    if (token.trim()) localStorage.setItem("sensei_api_token", token.trim());
    else localStorage.removeItem("sensei_api_token");
  } catch {
    /* ignore storage failures */
  }
}

function errorMessage(detail: unknown, status: number): string {
  if (typeof detail === "string" && detail) return detail;
  if (detail && typeof detail === "object" && "message" in detail) {
    const message = (detail as { message?: unknown }).message;
    if (typeof message === "string" && message) return message;
  }
  return `Request failed (${status})`;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const token = storedApiToken();
  const response = await fetch(path, {
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(init?.headers ?? {}),
    },
    ...init,
  });
  if (!response.ok) {
    let detail: unknown = `Request failed (${response.status})`;
    try {
      const body = (await response.json()) as { detail?: unknown };
      if (body.detail) detail = body.detail;
    } catch {
      /* ignore non-JSON errors */
    }
    throw new Error(errorMessage(detail, response.status));
  }
  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

export const api = {
  get: <T>(path: string) => request<T>(path),
  post: <T>(path: string, body?: unknown) =>
    request<T>(path, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) }),
  put: <T>(path: string, body: unknown) =>
    request<T>(path, { method: "PUT", body: JSON.stringify(body) }),
  patch: <T>(path: string, body: unknown) =>
    request<T>(path, { method: "PATCH", body: JSON.stringify(body) }),
  delete: <T>(path: string) => request<T>(path, { method: "DELETE" }),
};
