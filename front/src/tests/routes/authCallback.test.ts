import { beforeEach, describe, expect, test, vi } from "vitest";

vi.mock("#lib/env.ts", () => ({
  API_URL: "http://backend",
  CANONICAL_URL: "http://localhost",
}));

vi.mock("$app/env/private", () => ({ FRONT_PROXY_SECRET: "s3cret" }));

vi.mock("#lib/utils/logger.ts", () => ({
  log: vi.fn(),
  logException: vi.fn(),
}));

// Import after mocks are set up
const { GET } = await import("../../routes/auth/callback/+server");
const { LOGIN_STATE_KEY } = await import("#lib/server/login-state.ts");

function makeEvent() {
  return {
    url: new URL("http://localhost/auth/callback?code=abc"),
    cookies: {
      get: (name: string) =>
        name === LOGIN_STATE_KEY ? "un-state" : undefined,
      set: vi.fn(),
      delete: vi.fn(),
    },
    getClientAddress: () => "203.0.113.9",
  };
}

describe("callback de connexion", () => {
  beforeEach(() => {
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValue(
          Response.json({ token: "tok", expiresIn: 60 }, { status: 200 })
        )
    );
  });

  test("transmet l'IP du visiteur à l'échange de code", async () => {
    await GET(makeEvent() as any).catch(() => undefined);

    const [url, init] = vi.mocked(fetch).mock.calls[0];
    expect(url).toBe("http://backend/auth/token-exchange/");
    const headers = new Headers(init?.headers as HeadersInit);
    expect(headers.get("X-Dora-Client-Ip")).toBe("203.0.113.9");
    expect(headers.get("X-Dora-Proxy-Secret")).toBe("s3cret");
    expect(headers.get("X-Forwarded-For")).toBe("203.0.113.9");
  });

  test("renvoie 502 si le back limite l'échange de code", async () => {
    vi.mocked(fetch).mockResolvedValue(new Response("", { status: 429 }));

    const response = await GET(makeEvent() as any);

    expect(response.status).toBe(502);
  });
});
