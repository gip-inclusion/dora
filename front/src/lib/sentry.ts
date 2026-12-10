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
const SENSITIVE_PARAM_NAMES = `(?:${SENSITIVE_URL_PARAMS.join("|")})`;
// La valeur s’arrête au guillemet, à l’antislash et aux espaces pour ne jamais
// déborder d’une chaîne JSON ni d’une URL citée dans un message
const VALUE_CHAR = String.raw`[^&#"\\\s]`;
// Séparateur encodé une ou plusieurs fois (`%3F`, `%253F`…) : URL passée en
// valeur de `next` (redirection vers la connexion ou la validation des CGU,
// qui peuvent s’enchaîner), où le SDK ne masque rien, pas même `token`.
// Le groupe `e` retient le niveau d’encodage du séparateur, pour n’arrêter la
// valeur qu’au `&` encodé autant de fois : un `&` propre à la valeur l’est
// une fois de plus.
const SENSITIVE_URL_PARAM_REGEX = new RegExp(
  [
    // Paramètre en clair ; le guillemet ouvrant couvre les chaînes de requête
    // sans `?` (`request.query_string`, `url.query` des breadcrumbs). Un `%26`
    // y fait partie de la valeur.
    `([?&"]${SENSITIVE_PARAM_NAMES}=)${VALUE_CHAR}*`,
    // Paramètre encodé
    String.raw`(%(?<e>(?:25)*)(?:3F|26)${SENSITIVE_PARAM_NAMES}%\k<e>3D)(?:(?!%\k<e>26)${VALUE_CHAR})*`,
  ].join("|"),
  "gi"
);

export function scrubSensitiveUrlParams(text: string): string {
  return text.replace(SENSITIVE_URL_PARAM_REGEX, "$1$2[Filtered]");
}

// `beforeSend` : l’événement y est complet et déjà normalisé par le SDK. On le
// nettoie en entier (URL, en-têtes, breadcrumbs, messages d’erreur, contextes…),
// les secrets pouvant figurer dans n’importe quel champ. Les métadonnées internes
// du SDK sont mises à part : elles peuvent contenir des objets non sérialisables
// et ne sont jamais envoyées.
export function scrubSensitiveEventData(event: ErrorEvent): ErrorEvent {
  const { sdkProcessingMetadata, ...data } = event;
  return {
    ...JSON.parse(scrubSensitiveUrlParams(JSON.stringify(data))),
    sdkProcessingMetadata,
  };
}
