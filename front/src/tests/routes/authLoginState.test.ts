import { afterEach, describe, expect, test, vi } from "vitest";
import { isRedirect } from "@sveltejs/kit";

import { LOGIN_STATE_KEY } from "#lib/server/login-state.ts";

vi.mock("#lib/env.ts", () => ({
  API_URL: "http://backend",
  CANONICAL_URL: "http://localhost",
}));

vi.mock("#lib/utils/logger.ts", () => ({
  log: vi.fn(),
  logException: vi.fn(),
}));

// Import after mocks are set up
const { GET: callback } = await import("../../routes/auth/callback/+server");
const { GET: login } = await import("../../routes/auth/login/+server");
const { actions } = await import("../../routes/auth/lien/+page.server");

function makeCookies(values: Record<string, string> = {}) {
  return {
    get: vi.fn((name: string) => values[name]),
    set: vi.fn(),
    delete: vi.fn(),
  };
}

async function capture(handler: () => unknown) {
  try {
    return await handler();
  } catch (err) {
    if (isRedirect(err)) {
      return { location: err.location };
    }
    throw err;
  }
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("callback de connexion", () => {
  test("refuse un code sans cookie de state, sans appeler l’API", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    const cookies = makeCookies();

    const response = (await callback({
      url: new URL("http://localhost/auth/callback?code=abc"),
      cookies,
    } as never)) as Response;

    expect(response.status).toBe(400);
    expect(fetchMock).not.toHaveBeenCalled();
    expect(cookies.set).not.toHaveBeenCalled();
  });

  test("envoie le state à l’échange de code et supprime le cookie", async () => {
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValue(
          Response.json({ token: "tok", expiresIn: 60 }, { status: 200 })
        )
    );
    const cookies = makeCookies({ [LOGIN_STATE_KEY]: "un-state" });

    const result = await capture(() =>
      callback({
        url: new URL("http://localhost/auth/callback?code=abc&next=/a?b=c"),
        cookies,
        getClientAddress: () => "203.0.113.9",
      } as never)
    );

    const [url, init] = vi.mocked(fetch).mock.calls[0];
    expect(url).toBe("http://backend/auth/token-exchange/");
    expect(JSON.parse(init?.body as string)).toEqual({
      code: "abc",
      state: "un-state",
    });
    expect(cookies.delete).toHaveBeenCalledWith(
      LOGIN_STATE_KEY,
      expect.objectContaining({ path: "/auth" })
    );
    // Le code n’est pas recopié dans l’URL de destination
    expect(result).toEqual({ location: "http://localhost/a?b=c" });
  });
});

describe("confirmation de la connexion par lien", () => {
  test("pose le cookie de state et redirige vers l’API avec le sésame", async () => {
    const cookies = makeCookies();
    const body = new FormData();
    body.set("sesame", "un-sesame");

    const result = await capture(() =>
      actions.default({
        request: new Request("http://localhost/auth/lien", {
          method: "POST",
          body,
        }),
        cookies,
      } as never)
    );

    const [name, state] = cookies.set.mock.calls[0];
    expect(name).toBe(LOGIN_STATE_KEY);
    expect(result).toEqual({
      location: `http://backend/auth/authenticate-with-link/un-sesame/?state=${state}`,
    });
  });
});

describe("début de connexion ProConnect", () => {
  test("pose le cookie de state et redirige vers l’API avec ce state", async () => {
    const cookies = makeCookies();

    const result = await capture(() =>
      login({
        url: new URL(
          "http://localhost/auth/login?next=%2Fservices&login_hint=a%40b.fr"
        ),
        cookies,
      } as never)
    );

    expect(cookies.set).toHaveBeenCalledOnce();
    const [name, state, options] = cookies.set.mock.calls[0];
    expect(name).toBe(LOGIN_STATE_KEY);
    expect(state).toBeTruthy();
    expect(options).toMatchObject({
      path: "/auth",
      httpOnly: true,
      secure: true,
      sameSite: "lax",
      maxAge: 3600,
    });

    const location = new URL((result as { location: string }).location);
    expect(location.origin + location.pathname).toBe(
      "http://backend/oidc/login/"
    );
    expect([...location.searchParams]).toEqual([
      ["next", "/services"],
      ["login_hint", "a@b.fr"],
      ["state", state],
    ]);
  });
});
