import { beforeEach, describe, expect, test, vi } from "vitest";

vi.mock("#lib/env.ts", () => ({
  API_URL: "http://backend",
}));

vi.mock("#lib/utils/auth.ts", () => ({
  TOKEN_KEY: "token",
  AUTH_STATE_KEY: "auth_state",
}));

vi.mock("#lib/utils/logger.ts", () => ({
  log: vi.fn(),
  logException: vi.fn(),
}));

const { logException } = await import("#lib/utils/logger.ts");
const { POST } = await import("../../routes/auth/logout/+server");

function makeEvent(token: string | null) {
  return {
    cookies: {
      get: (key: string) =>
        key === "token" ? (token ?? undefined) : undefined,
      delete: vi.fn(),
    },
  };
}

describe("logout", () => {
  beforeEach(() => {
    vi.mocked(logException).mockClear();
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(new Response(null, { status: 204 }))
    );
  });

  test("révoque le jeton auprès de l'API puis efface les cookies", async () => {
    const event = makeEvent("abc123");
    const response = await POST(event as any);

    const [url, init] = vi.mocked(fetch).mock.calls[0];
    expect(url).toBe("http://backend/auth/logout/");
    expect(init?.method).toBe("POST");
    expect(new Headers(init?.headers as HeadersInit).get("Authorization")).toBe(
      "Token abc123"
    );
    expect(init?.signal).toBeInstanceOf(AbortSignal);
    expect(event.cookies.delete).toHaveBeenCalledWith("token", { path: "/" });
    expect(event.cookies.delete).toHaveBeenCalledWith("auth_state", {
      path: "/",
    });
    expect(response.status).toBe(204);
  });

  test("n'appelle pas l'API sans jeton", async () => {
    const event = makeEvent(null);
    await POST(event as any);

    expect(fetch).not.toHaveBeenCalled();
    expect(event.cookies.delete).toHaveBeenCalledWith("token", { path: "/" });
  });

  test("efface les cookies même si l'API est injoignable", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new Error("réseau")));
    const event = makeEvent("abc123");
    const response = await POST(event as any);

    expect(logException).toHaveBeenCalled();
    expect(event.cookies.delete).toHaveBeenCalledWith("token", { path: "/" });
    expect(event.cookies.delete).toHaveBeenCalledWith("auth_state", {
      path: "/",
    });
    expect(response.status).toBe(204);
  });
});
