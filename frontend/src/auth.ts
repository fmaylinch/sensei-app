import { createAuthClient } from "@neon/auth";
import { BetterAuthReactAdapter } from "@neon/auth/react/adapters";

const authUrl = (import.meta.env.VITE_NEON_AUTH_URL || "").trim();

export const authEnabled = Boolean(authUrl);

export const authClient = authEnabled
  ? createAuthClient(authUrl, {
      adapter: BetterAuthReactAdapter({
        fetchOptions: { credentials: "include" },
      }),
    })
  : null;

type TokenClient = {
  token?: () => Promise<{ data?: { token?: string } | null; error?: unknown }>;
  getSession: () => Promise<{
    data?: { session?: { token?: string } | null; user?: { email?: string; name?: string } } | null;
  }>;
};

let cachedToken: { value: string; exp: number } | null = null;

function decodeExp(token: string): number {
  try {
    const payload = token.split(".")[1];
    if (!payload) return 0;
    const normalized = payload.replace(/-/g, "+").replace(/_/g, "/");
    const json = JSON.parse(atob(normalized)) as { exp?: number };
    return typeof json.exp === "number" ? json.exp : 0;
  } catch {
    return 0;
  }
}

export function clearCachedToken() {
  cachedToken = null;
}

export async function getAccessToken(forceRefresh = false): Promise<string | null> {
  if (!authClient) return null;
  const now = Math.floor(Date.now() / 1000);
  if (!forceRefresh && cachedToken && cachedToken.exp - 30 > now) {
    return cachedToken.value;
  }

  const client = authClient as unknown as TokenClient;
  let token: string | undefined;
  if (typeof client.token === "function") {
    const result = await client.token();
    token = result.data?.token;
  }
  if (!token) {
    const session = await client.getSession();
    token = session.data?.session?.token;
  }
  if (!token) {
    cachedToken = null;
    return null;
  }
  cachedToken = { value: token, exp: decodeExp(token) || now + 60 };
  return token;
}
