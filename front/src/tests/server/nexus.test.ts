import { beforeEach, describe, expect, test, vi } from "vitest";

vi.mock("#lib/env.ts", async (importOriginal) => ({
  ...(await importOriginal<typeof import("#lib/env.ts")>()),
  API_URL: "http://backend",
}));

vi.mock("$app/env/private", () => ({ FRONT_PROXY_SECRET: "s3cret" }));

// Import after mocks are set up
const { handleInboundNexusAutoLogin } = await import("#lib/server/nexus.ts");

describe("handleInboundNexusAutoLogin", () => {
  beforeEach(() => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(new Response(null, { status: 204 }))
    );
  });

  test("transmet l'IP du visiteur à l'auto-connexion", async () => {
    // Après l'appel, le jeton est retiré de l'URL par une redirection
    await expect(
      handleInboundNexusAutoLogin(
        new URL("http://localhost/?auto_login=jwt"),
        "203.0.113.9",
        "tok"
      )
    ).rejects.toMatchObject({ status: 302, location: "/" });

    const [url, init] = vi.mocked(fetch).mock.calls[0];
    expect(url).toBe("http://backend/nexus/auto-login-in/");
    const headers = new Headers(init?.headers as HeadersInit);
    expect(headers.get("X-Dora-Client-Ip")).toBe("203.0.113.9");
    expect(headers.get("X-Dora-Proxy-Secret")).toBe("s3cret");
    expect(headers.get("X-Forwarded-For")).toBe("203.0.113.9");
    expect(headers.get("Authorization")).toBe("Token tok");
  });

  test("n'appelle pas le back sans paramètre auto_login", async () => {
    await handleInboundNexusAutoLogin(
      new URL("http://localhost/"),
      "203.0.113.9"
    );

    expect(fetch).not.toHaveBeenCalled();
  });
});
