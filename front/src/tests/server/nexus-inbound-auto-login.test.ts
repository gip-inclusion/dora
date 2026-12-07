import { afterEach, describe, expect, test, vi } from "vitest";
import { isRedirect } from "@sveltejs/kit";
import { handleInboundNexusAutoLogin } from "#lib/server/nexus.ts";

async function capture(path: string) {
  try {
    await handleInboundNexusAutoLogin(
      new URL(`https://dora.fr${path}`),
      "203.0.113.9"
    );
  } catch (err) {
    if (isRedirect(err)) {
      return err.location;
    }
    throw err;
  }
  return null;
}

function stubFetch(response: object) {
  const fetchMock = vi.fn().mockResolvedValue(response);
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("inbound Nexus auto-login", () => {
  test("does nothing without auto_login parameter", async () => {
    const fetchMock = stubFetch({ ok: true, status: 204 });

    expect(await capture("/services/un-service?searchId=1")).toBeNull();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  test("redirects to the URL without the token when already logged in", async () => {
    stubFetch({ ok: true, status: 204 });

    expect(await capture("/services/un-service?auto_login=jwt&a=1")).toBe(
      "/services/un-service?a=1"
    );
  });

  test("redirects to the URL without the token when the API rejects it", async () => {
    stubFetch({ ok: false, status: 400 });

    expect(await capture("/?auto_login=jwt")).toBe("/");
  });

  test("does not redirect to another host when the path starts with //", async () => {
    stubFetch({ ok: false, status: 400 });

    expect(await capture("//evil.example/?auto_login=jwt")).toBe(
      "/evil.example/"
    );
  });

  test("redirects to the URL without the token when the API returns no redirect URL", async () => {
    stubFetch({ ok: true, status: 200, json: () => Promise.resolve({}) });

    expect(await capture("/?auto_login=jwt")).toBe("/");
  });

  test("redirects to the URL returned by the API", async () => {
    stubFetch({
      ok: true,
      status: 200,
      json: () =>
        Promise.resolve({ redirectUrl: "https://api.dora.fr/oidc/login/" }),
    });

    expect(await capture("/?auto_login=jwt")).toBe(
      "https://api.dora.fr/oidc/login/"
    );
  });
});
