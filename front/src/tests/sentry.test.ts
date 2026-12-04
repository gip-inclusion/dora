import { describe, expect, test } from "vitest";
import type { Breadcrumb, ErrorEvent } from "@sentry/sveltekit";

import {
  scrubLoginLinkFromBreadcrumb,
  scrubLoginLinkFromEvent,
} from "#lib/sentry.ts";

describe("filtrage du sésame de connexion dans Sentry", () => {
  test("masque le fragment de /auth/lien dans l’URL de l’événement", () => {
    const event = {
      request: { url: "https://dora.example/auth/lien#un-sesame" },
    } as ErrorEvent;

    expect(scrubLoginLinkFromEvent(event).request?.url).toBe(
      "https://dora.example/auth/lien#[Filtered]"
    );
  });

  test("laisse les autres URL intactes", () => {
    const event = {
      request: { url: "https://dora.example/services#contact" },
    } as ErrorEvent;

    expect(scrubLoginLinkFromEvent(event).request?.url).toBe(
      "https://dora.example/services#contact"
    );
  });

  test("masque le fragment dans le fil d’Ariane des navigations", () => {
    const breadcrumb: Breadcrumb = {
      category: "navigation",
      data: { from: "/auth/lien#un-sesame", to: "/auth/lien" },
    };

    expect(scrubLoginLinkFromBreadcrumb(breadcrumb).data).toEqual({
      from: "/auth/lien#[Filtered]",
      to: "/auth/lien",
    });
  });
});
