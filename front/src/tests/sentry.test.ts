/* eslint-disable camelcase -- champ défini par le SDK Sentry */
import type { ErrorEvent } from "@sentry/sveltekit";
import { describe, expect, test } from "vitest";

import {
  scrubSensitiveEventData,
  scrubSensitiveUrlParams,
} from "#lib/sentry.ts";

describe("scrubSensitiveUrlParams", () => {
  test.each([
    [
      "/orientations?token=abc&h=secret",
      "/orientations?token=[Filtered]&h=[Filtered]",
    ],
    [
      "https://api.dora.fr/orientations/abc/?h=secret",
      "https://api.dora.fr/orientations/abc/?h=[Filtered]",
    ],
    [
      "/services/x?auto_login=jwt&next=/a",
      "/services/x?auto_login=[Filtered]&next=/a",
    ],
    [
      "/structures/x?login_hint=a%40b.fr#contacts",
      "/structures/x?login_hint=[Filtered]#contacts",
    ],
    [
      "/auth/callback?code=abc&state=s",
      "/auth/callback?code=[Filtered]&state=s",
    ],
    [
      "/cgu/validation?next=%2Forientations%3Ftoken%3Dt%26h%3Dsecret%26x%3D1",
      "/cgu/validation?next=%2Forientations%3Ftoken%3D[Filtered]%26h%3D[Filtered]%26x%3D1",
    ],
    [
      "/auth/connexion?next=%2Forientations%2Ftelechargement%3Fstructure%3Ds%26token%3Dabc%3Adef",
      "/auth/connexion?next=%2Forientations%2Ftelechargement%3Fstructure%3Ds%26token%3D[Filtered]",
    ],
    [
      "/cgu/validation?next=%2Fx%3Flogin_hint%3Da%2540b.fr&y=1",
      "/cgu/validation?next=%2Fx%3Flogin_hint%3D[Filtered]&y=1",
    ],
  ])("masque les paramètres sensibles : %s", (url, expected) => {
    expect(scrubSensitiveUrlParams(url)).toBe(expected);
  });

  test("laisse intacts les autres paramètres, même contenant un h", () => {
    const url = "/recherche?what=x&where=y&search=z&code_insee=1#h=1";
    expect(scrubSensitiveUrlParams(url)).toBe(url);
  });
});

describe("scrubSensitiveEventData", () => {
  test("masque l’URL, la requête, le Referer et les breadcrumbs", () => {
    const event = {
      type: undefined,
      request: {
        url: "https://dora.fr/orientations?token=t&h=secret",
        query_string: "token=t&h=secret",
        headers: { Referer: "https://dora.fr/x?login_hint=a%40b.fr" },
      },
      breadcrumbs: [
        { category: "fetch", data: { url: "/api/o/?h=secret" } },
        {
          category: "http",
          data: { url: "https://api/o/", "url.query": "h=secret&x=1" },
        },
        {
          category: "navigation",
          data: { from: "/a?auto_login=jwt", to: "/b" },
        },
        { category: "console", message: "?h=garde" },
      ],
    } as ErrorEvent;

    expect(scrubSensitiveEventData(event)).toEqual({
      type: undefined,
      request: {
        url: "https://dora.fr/orientations?token=[Filtered]&h=[Filtered]",
        query_string: "token=[Filtered]&h=[Filtered]",
        headers: { Referer: "https://dora.fr/x?login_hint=[Filtered]" },
      },
      breadcrumbs: [
        { category: "fetch", data: { url: "/api/o/?h=[Filtered]" } },
        {
          category: "http",
          data: { url: "https://api/o/", "url.query": "h=[Filtered]&x=1" },
        },
        {
          category: "navigation",
          data: { from: "/a?auto_login=[Filtered]", to: "/b" },
        },
        { category: "console", message: "?h=garde" },
      ],
    });
  });
});
