# https://github.com/betagouv/itou/blob/master/config/settings/_sentry.py

import logging
import os
import re
from urllib.parse import parse_qsl, urlencode

import sentry_sdk
from sentry_sdk.integrations.django import DjangoIntegration
from sentry_sdk.integrations.logging import (
    LoggingIntegration,
    ignore_logger_for_events,
)
from sentry_sdk.integrations.stdlib import StdlibIntegration

# Depuis sentry-sdk 3, `send_default_pii` est remplacé par `data_collection`,
# qui collecte tout par défaut (utilisateur et IP, cookies, corps de requêtes,
# paramètres SQL, variables locales…). Aucune donnée personnelle ne doit partir
# vers Sentry, pas même l’identifiant de l’utilisateur ; seuls quelques
# identifiants opaques passés aux logs restent (`sub` ProConnect…).
# cf. https://docs.sentry.io/platforms/python/migration/2.x-to-3.x/
PII_HEADER_DENYLIST = ["forwarded", "-ip", "remote-", "via", "-user"]

SENTRY_DATA_COLLECTION = {
    "user_info": False,
    "cookies": {"mode": "off"},
    # `Referer` porte l’URL du front, avec ses paramètres secrets : le SDK ne
    # filtre les en-têtes que par leur nom.
    "http_headers": {
        "request": {"mode": "denylist", "terms": [*PII_HEADER_DENYLIST, "referer"]}
    },
    "http_bodies": [],
    # Seule la liste du SDK (`token`, `auth`, `key`…) : il compare par
    # sous-chaîne, nos paramètres sont filtrés à part (`SENSITIVE_QUERY_PARAMS`).
    "url_query_params": {"mode": "denylist"},
    "database_query_data": False,
    # Valeurs des variables locales (e-mails, bénéficiaires, objets `User`…) ;
    # le code source autour de chaque ligne reste envoyé.
    "stack_frame_variables": False,
}

# Paramètres d’URL porteurs d’un accès, d’une adresse e-mail ou postale :
# empreinte `h` des orientations, `login_hint` et `code` de la connexion
# ProConnect, `next`, URL du front qui peut les contenir, `q`, recherche de
# l’admin (e-mails, noms), et `l`, `lat`, `lon`, adresse de la recherche de
# services (parfois celle d’un bénéficiaire). Comparés au nom exact, alors que
# l’option `url_query_params` du SDK masquerait `search` pour `h`.
SENSITIVE_QUERY_PARAMS = {"h", "login_hint", "code", "next", "q", "l", "lat", "lon"}


def filter_query_string(query_string):
    params = parse_qsl(query_string, keep_blank_values=True)
    return urlencode(
        [
            (key, "[Filtered]" if key in SENSITIVE_QUERY_PARAMS else value)
            for key, value in params
        ]
    )


def filter_url(url):
    base, _, query_string = url.partition("?")
    return f"{base}?{filter_query_string(query_string)}" if query_string else url


# Ce qu’aucune option du SDK ne filtre, dans les URL, les messages, les noms et
# attributs des spans… : le sésame des liens de connexion, dans le chemin de
# l’URL, et les adresses e-mail, en clair ou encodées dans une URL.
SESAME_PATTERN = re.compile(r"(/auth/authenticate-with-link/)[^/?#\s]+")
# Longueurs bornées (64 et 255, maxima d’une adresse) : sans borne, une longue
# chaîne sans espace prend un temps quadratique à parcourir.
EMAIL_PATTERN = re.compile(
    r"[^\s@\"<>()\[\],;:/=]{1,64}(?:@|%40)[^\s@'\"<>()\[\],;:/?#&]{1,255}"
)


def scrub_sensitive_strings(value):
    if isinstance(value, str):
        value = SESAME_PATTERN.sub(r"\1[Filtered]", value)
        return EMAIL_PATTERN.sub("[Filtered]", value)
    if isinstance(value, dict):
        return {key: scrub_sensitive_strings(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [scrub_sensitive_strings(item) for item in value]
    return value


def before_send(event, hint):
    request = event.get("request") or {}
    if "query_string" in request:
        request["query_string"] = filter_query_string(request["query_string"])
    # Les loggers `django.security.*` (CSRF, `SuspiciousOperation`) joignent la
    # requête, que le SDK convertit en texte avec sa chaîne de requête, non
    # filtrée.
    (event.get("extra") or {}).pop("request", None)
    # Les paramètres d’un log figurent déjà dans son message ; ceux que le
    # message n’utilise pas (chemins de pièces jointes…) ne partent pas.
    (event.get("logentry") or {}).pop("params", None)
    return scrub_sensitive_strings(event)


# Même chose pour les logs enregistrés en breadcrumbs.
def before_breadcrumb(crumb, hint):
    (crumb.get("data") or {}).pop("request", None)
    return crumb


# Les spans ne passent pas par `before_send`. Si cette fonction lève une
# exception, le SDK envoie le span d’origine.
def before_send_span(span, hint):
    attributes = span.get("attributes") or {}
    if "http.query" in attributes:
        attributes["http.query"] = filter_query_string(attributes["http.query"])
    if "url.full" in attributes:
        attributes["url.full"] = filter_url(attributes["url.full"])
    return scrub_sensitive_strings(span)


sentry_logging = LoggingIntegration(
    breadcrumb_level=logging.INFO,  # Capture info and above as breadcrumbs.
    event_level=logging.WARNING,  # Send warnings as events.
    level=None,  # Pas de Sentry Logs : les logs partent déjà vers Datadog.
)


def sentry_init():
    try:
        traces_sample_rate = float(os.getenv("SENTRY_TRACES_SAMPLE_RATE", ""))
    except ValueError:
        traces_sample_rate = 0

    sentry_sdk.init(
        dsn=os.getenv("SENTRY_DSN"),
        environment=os.getenv("ENVIRONMENT"),
        integrations=[
            sentry_logging,
            DjangoIntegration(
                middleware_spans=True,
                signals_spans=True,
                cache_spans=False,
                db_transaction_spans=True,
            ),
        ],
        # Ni le cache, ni Redis, ni S3, ni les appels HTTP sortants ne sont
        # suivis (intégrations activées automatiquement, et stdlib) : le SDK
        # envoie les clés de cache (e-mails, IP, codes de connexion), les clés
        # S3 et le chemin des URL (noms des pièces jointes des orientations)
        # sans pouvoir les masquer.
        auto_enabling_integrations=False,
        disabled_integrations=[StdlibIntegration],
        # Set traces_sample_rate to 1.0 to capture 100%
        # of transactions for performance monitoring.
        # We recommend adjusting this value in production.
        traces_sample_rate=traces_sample_rate,
        data_collection=SENTRY_DATA_COLLECTION,
        before_send=before_send,
        before_breadcrumb=before_breadcrumb,
        before_send_span=before_send_span,
    )
    ignore_logger_for_events("django.security.DisallowedHost")
    ignore_logger_for_events("django_datadog_logger.middleware.request_log")
    # Ses logs d’appels HTTP portent l’URL complète, paramètres compris.
    ignore_logger_for_events("httpx*")
