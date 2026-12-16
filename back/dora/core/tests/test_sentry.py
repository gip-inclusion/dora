import pytest
import sentry_sdk

from config.settings.sentry import (
    SENTRY_DATA_COLLECTION,
    before_send,
    before_send_span,
    filter_query_string,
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
    assert options["before_send_span"] is before_send_span
    assert client.integrations["django"].cache_spans is False
    assert client.integrations.keys().isdisjoint(
        {"redis", "boto3", "httpx", "httpx2", "stdlib"}
    )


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
