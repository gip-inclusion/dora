import * as Sentry from "@sentry/sveltekit";
import { ENVIRONMENT, SENTRY_DSN } from "#lib/env.ts";
import {
  SENTRY_DATA_COLLECTION,
  scrubSensitiveEventData,
} from "#lib/sentry.ts";
import type { HandleClientError } from "@sveltejs/kit/hooks";

import { setupFetchInterceptor } from "#lib/utils/fetch-interceptor.ts";
import {
  STALE_CHUNK_ERROR_MESSAGES,
  STALE_CHUNK_RELOAD_MESSAGE,
  UNEXPECTED_ERROR_MESSAGE,
} from "#lib/consts.ts";

setupFetchInterceptor();

// Le fragment de cette page porte le sésame du lien de connexion, que Sentry
// ne filtre pas (il ne masque que les segments `clé=valeur` du fragment).
// Si l’on quitte cette page par un lien interne, Sentry reste inactif jusqu’au
// prochain rechargement : c’est assumé, le parcours normal recharge la page.
if (ENVIRONMENT !== "local" && window.location.pathname !== "/auth/lien") {
  Sentry.init({
    dsn: SENTRY_DSN,
    environment: ENVIRONMENT,
    tracesSampleRate: 0,
    tracePropagationTargets: [],
    ignoreErrors: STALE_CHUNK_ERROR_MESSAGES,
    dataCollection: SENTRY_DATA_COLLECTION,
    beforeSend: scrubSensitiveEventData,
  });
}

export const handleError: HandleClientError = Sentry.handleErrorWithSentry(
  ({ kind, error }) => {
    // Quand un chunk JS ne peut plus être chargé (ex: après un déploiement qui
    // change les hash des fichiers), on force un rechargement complet de la page
    // pour que le navigateur récupère le nouvel HTML et les nouveaux chunks.
    if (
      error instanceof TypeError &&
      STALE_CHUNK_ERROR_MESSAGES.some((message) =>
        error.message.includes(message)
      )
    ) {
      window.location.reload();
      return { message: STALE_CHUNK_RELOAD_MESSAGE };
    }

    if (kind !== "unknown") {
      return undefined;
    }

    const message =
      ENVIRONMENT === "local" && error instanceof Error
        ? error.message
        : UNEXPECTED_ERROR_MESSAGE;

    return {
      message,
    };
  }
);
