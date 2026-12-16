import time

import pytest
import sentry_sdk

from config.settings.sentry import (
    SENTRY_DATA_COLLECTION,
    before_breadcrumb,
    before_send,
    before_send_span,
    filter_query_string,
    scrub_sensitive_strings,
    sentry_init,
)

pytestmark = pytest.mark.no_django_db


def test_sentry_init_options(monkeypatch):
    monkeypatch.delenv("SENTRY_DSN", raising=False)

    sentry_init()
    try:
        client = sentry_sdk.get_client()
    finally:
        sentry_sdk.get_global_scope().set_client(None)

    options = client.options
    assert SENTRY_DATA_COLLECTION.items() <= options["data_collection"].items()
    assert options["before_send"] is before_send
    assert options["before_breadcrumb"] is before_breadcrumb
    assert options["before_send_span"] is before_send_span
    assert client.integrations["django"].cache_spans is False
    assert client.integrations.keys().isdisjoint(
        {"redis", "boto3", "httpx", "httpx2", "stdlib"}
    )


@pytest.mark.parametrize(
    "text,expected",
    [
        (
            "https://api.dora.fr/auth/authenticate-with-link/abc.def:ghi/",
            "https://api.dora.fr/auth/authenticate-with-link/[Filtered]/",
        ),
        (
            "/auth/authenticate-with-link/abc?next=/x",
            "/auth/authenticate-with-link/[Filtered]?next=/x",
        ),
        (
            "GET /auth/authenticate-with-link/abc/ 500",
            "GET /auth/authenticate-with-link/[Filtered]/ 500",
        ),
        ("/auth/send-link/", "/auth/send-link/"),
        (
            "o'brien+test@x.fr a déjà été invité·e",
            "[Filtered] a déjà été invité·e",
        ),
        (
            "Key (email)=(jean.dupont@x.fr) already exists.",
            "Key (email)=([Filtered]) already exists.",
        ),
        (
            "GET https://api.brevo.com/v3/contacts/jean.dupont%40x.fr?a=1",
            "GET https://api.brevo.com/v3/contacts/[Filtered]?a=1",
        ),
        ("    @property", "    @property"),
    ],
)
def test_scrub_sensitive_strings(text, expected):
    assert scrub_sensitive_strings(text) == expected


@pytest.mark.parametrize(
    "query_string,expected",
    [
        (
            "h=abc&search=x&published=1&what=y",
            "h=%5BFiltered%5D&search=x&published=1&what=y",
        ),
        (
            "l=12+rue+X&cl=Paris&lat=48.8&lon=2.3&cats=a&cats=b",
            "l=%5BFiltered%5D&cl=Paris&lat=%5BFiltered%5D&lon=%5BFiltered%5D"
            "&cats=a&cats=b",
        ),
        (
            "login_hint=a%40b.fr&code=c&next=%2Fo%3Fh%3Dx&q=jean",
            "login_hint=%5BFiltered%5D&code=%5BFiltered%5D&next=%5BFiltered%5D"
            "&q=%5BFiltered%5D",
        ),
        ("structure=s&empty=", "structure=s&empty="),
    ],
)
def test_filter_query_string(query_string, expected):
    assert filter_query_string(query_string) == expected


def test_before_send_filters_query_string():
    event = {
        "request": {
            "url": "https://api.dora.fr/search/",
            "query_string": "l=x&cl=Paris",
        }
    }

    assert before_send(event, {}) == {
        "request": {
            "url": "https://api.dora.fr/search/",
            "query_string": "l=%5BFiltered%5D&cl=Paris",
        }
    }


def test_before_send_span_filters_query_string():
    span = {
        "name": "/search/",
        "attributes": {
            "http.query": "l=x&cl=Paris",
            "url.full": "https://api.dora.fr/search/?l=x&cl=Paris",
        },
    }

    assert before_send_span(span, {}) == {
        "name": "/search/",
        "attributes": {
            "http.query": "l=%5BFiltered%5D&cl=Paris",
            "url.full": "https://api.dora.fr/search/?l=%5BFiltered%5D&cl=Paris",
        },
    }


def test_before_send_scrubs_sesame_in_whole_event():
    event = {
        "level": "error",
        "request": {"url": "https://api.dora.fr/auth/authenticate-with-link/abc/"},
        "breadcrumbs": {
            "values": [{"data": {"to": "/auth/authenticate-with-link/abc/"}}]
        },
        "timestamp": 1.5,
    }

    assert before_send(event, {}) == {
        "level": "error",
        "request": {
            "url": "https://api.dora.fr/auth/authenticate-with-link/[Filtered]/"
        },
        "breadcrumbs": {
            "values": [{"data": {"to": "/auth/authenticate-with-link/[Filtered]/"}}]
        },
        "timestamp": 1.5,
    }


def test_before_send_span_scrubs_sesame_in_name_and_attributes():
    span = {
        "name": "/auth/authenticate-with-link/abc/",
        "attributes": {
            "url.path": "/auth/authenticate-with-link/abc/",
            "url.full": "https://api.dora.fr/auth/authenticate-with-link/abc/",
            "http.request.header.host": ["api.dora.fr"],
            "server.port": 443,
        },
    }

    assert before_send_span(span, {}) == {
        "name": "/auth/authenticate-with-link/[Filtered]/",
        "attributes": {
            "url.path": "/auth/authenticate-with-link/[Filtered]/",
            "url.full": "https://api.dora.fr/auth/authenticate-with-link/[Filtered]/",
            "http.request.header.host": ["api.dora.fr"],
            "server.port": 443,
        },
    }


def test_before_send_drops_request_from_extra():
    event = {
        "logger": "django.security.csrf",
        "extra": {
            "request": "<WSGIRequest: POST '/oidc/login/?login_hint=a%40b.fr'>",
            "status_code": 403,
        },
    }

    assert before_send(event, {}) == {
        "logger": "django.security.csrf",
        "extra": {"status_code": 403},
    }


def test_before_send_masks_emails_in_log_message_and_drops_params():
    event = {
        "logger": "dora.logs.core",
        "logentry": {
            "message": "Lien envoyé à %s",
            "formatted": "Lien envoyé à a@b.fr",
            "params": ["a@b.fr"],
        },
    }

    assert before_send(event, {}) == {
        "logger": "dora.logs.core",
        "logentry": {
            "message": "Lien envoyé à %s",
            "formatted": "Lien envoyé à [Filtered]",
        },
    }


@pytest.mark.parametrize("char", ["a", "%"])
def test_scrub_sensitive_strings_long_string_without_spaces_is_fast(char):
    start = time.perf_counter()
    scrub_sensitive_strings(char * 100_000)
    assert time.perf_counter() - start < 5


def test_before_breadcrumb_drops_request_from_data():
    crumb = {
        "type": "log",
        "message": "Forbidden (CSRF cookie not set.)",
        "data": {
            "request": "<WSGIRequest: POST '/oidc/login/?code=secret'>",
            "status_code": 403,
        },
    }

    assert before_breadcrumb(crumb, {}) == {
        "type": "log",
        "message": "Forbidden (CSRF cookie not set.)",
        "data": {"status_code": 403},
    }
