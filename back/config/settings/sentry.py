# https://github.com/betagouv/itou/blob/master/config/settings/_sentry.py

import logging
import os

import sentry_sdk
from sentry_sdk.integrations.django import DjangoIntegration
from sentry_sdk.integrations.logging import (
    LoggingIntegration,
    ignore_logger_for_events,
)
from sentry_sdk.integrations.redis import RedisIntegration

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
    "http_headers": {"request": {"mode": "denylist", "terms": PII_HEADER_DENYLIST}},
    "http_bodies": [],
    "database_query_data": False,
    # Valeurs des variables locales (e-mails, bénéficiaires, objets `User`…) ;
    # le code source autour de chaque ligne reste envoyé.
    "stack_frame_variables": False,
}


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
                cache_spans=True,
                db_transaction_spans=True,
            ),
            # Hardcoded CACHES.*.KEY_PREFIX to not depend on Django being setup
            RedisIntegration(cache_prefixes=["django:"]),
        ],
        # Set traces_sample_rate to 1.0 to capture 100%
        # of transactions for performance monitoring.
        # We recommend adjusting this value in production.
        traces_sample_rate=traces_sample_rate,
        data_collection=SENTRY_DATA_COLLECTION,
    )
    ignore_logger_for_events("django.security.DisallowedHost")
    ignore_logger_for_events("django_datadog_logger.middleware.request_log")
