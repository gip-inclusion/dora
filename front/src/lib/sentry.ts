import type { Breadcrumb, ErrorEvent } from "@sentry/sveltekit";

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

// Le fragment de `/auth/lien` porte le sésame du lien de connexion envoyé par
// e-mail : il ne doit pas partir dans les événements Sentry (URL de la page,
// fil d’Ariane des navigations).
const LOGIN_LINK_FRAGMENT = /(\/auth\/lien\/?)#\S*/g;

function scrubLoginLink<T>(value: T): T {
  return typeof value === "string"
    ? (value.replace(LOGIN_LINK_FRAGMENT, "$1#[Filtered]") as T)
    : value;
}

export function scrubLoginLinkFromEvent<T extends ErrorEvent>(event: T): T {
  if (event.request?.url) {
    event.request.url = scrubLoginLink(event.request.url);
  }
  return event;
}

export function scrubLoginLinkFromBreadcrumb(breadcrumb: Breadcrumb) {
  if (breadcrumb.data) {
    for (const key of ["from", "to", "url"]) {
      if (key in breadcrumb.data) {
        breadcrumb.data[key] = scrubLoginLink(breadcrumb.data[key]);
      }
    }
  }
  return breadcrumb;
}
