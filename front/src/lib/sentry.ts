import type { ErrorEvent } from "@sentry/sveltekit";

// Depuis la v11 du SDK Sentry, `sendDefaultPii` est remplacé par `dataCollection`,
// qui collecte tout par défaut (cookies, corps de requêtes, infos utilisateur…).
// On fixe explicitement les valeurs par défaut de la v10 (`sendDefaultPii` absent)
// pour ne pas envoyer davantage de données personnelles à Sentry.
// cf. https://docs.sentry.io/platforms/javascript/migration/v10-to-v11/#data-collection
const PII_HEADER_DENYLIST = ["forwarded", "-ip", "remote-", "via", "-user"];

export const SENTRY_DATA_COLLECTION = {
  userInfo: false,
  cookies: false,
  httpHeaders: {
    request: { deny: PII_HEADER_DENYLIST },
    response: { deny: PII_HEADER_DENYLIST },
  },
  httpBodies: [],
  urlQueryParams: { deny: PII_HEADER_DENYLIST },
  genAI: { inputs: false, outputs: false },
  databaseQueryData: false,
  graphQL: { document: false, variables: false },
};

// Paramètres d’URL portant un secret ou une adresse e-mail (liens d’orientation
// et d’export, connexion automatique Nexus, connexion ProConnect et son code de
// retour). Ils ne vont pas dans `urlQueryParams.deny`, que le SDK compare par
// sous-chaîne : `h` y masquerait aussi `what`, `search`…
const SENSITIVE_URL_PARAMS = ["h", "auto_login", "login_hint", "code", "token"];
// Les séparateurs encodés couvrent les URL passées en valeur de `next`
// (redirection vers la connexion ou la validation des CGU), où le SDK ne
// masque rien, pas même `token`
const SENSITIVE_URL_PARAM_REGEX = new RegExp(
  `((?:[?&]|%3F|%26)(?:${SENSITIVE_URL_PARAMS.join("|")})(?:=|%3D))(?:(?!%26)[^&#])*`,
  "gi"
);

export function scrubSensitiveUrlParams(url: string): string {
  return url.replace(SENSITIVE_URL_PARAM_REGEX, "$1[Filtered]");
}

// `beforeSend` : l’événement y est complet (breadcrumbs, données de la requête)
export function scrubSensitiveEventData(event: ErrorEvent): ErrorEvent {
  const request = event.request;
  if (request) {
    if (request.url) {
      request.url = scrubSensitiveUrlParams(request.url);
    }
    if (typeof request.query_string === "string") {
      // eslint-disable-next-line camelcase -- champ défini par le SDK Sentry
      request.query_string = scrubSensitiveUrlParams(
        `?${request.query_string}`
      ).slice(1);
    }
    for (const header of ["Referer", "referer"]) {
      if (request.headers?.[header]) {
        request.headers[header] = scrubSensitiveUrlParams(
          request.headers[header]
        );
      }
    }
  }

  for (const breadcrumb of event.breadcrumbs ?? []) {
    const data = breadcrumb.data;
    if (data) {
      // `url` : appels fetch et XHR ; `from` et `to` : navigations
      for (const key of ["url", "from", "to"]) {
        if (typeof data[key] === "string") {
          data[key] = scrubSensitiveUrlParams(data[key]);
        }
      }
      // Côté serveur, les breadcrumbs fetch et http rangent la requête à part
      if (typeof data["url.query"] === "string") {
        data["url.query"] = scrubSensitiveUrlParams(
          `?${data["url.query"]}`
        ).slice(1);
      }
    }
  }

  return event;
}
