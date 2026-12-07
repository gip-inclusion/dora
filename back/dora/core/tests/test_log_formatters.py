import json
import logging

import pytest
from django.test import RequestFactory

from dora.core.log_formatters import DataDogJSONFormatter


@pytest.mark.no_django_db
def test_log_client_ip_ignores_spoofed_forwarded_for(monkeypatch):
    request = RequestFactory().get(
        "/", HTTP_X_FORWARDED_FOR="198.51.100.1, 203.0.113.7"
    )
    monkeypatch.setattr("django_datadog_logger.wsgi.get_wsgi_request", lambda: request)
    record = logging.makeLogRecord({"msg": "message", "levelname": "INFO"})

    log_entry = json.loads(DataDogJSONFormatter().format(record))

    assert log_entry["network.client.ip"] == "203.0.113.7"


@pytest.mark.no_django_db
def test_log_without_request_has_no_client_ip(monkeypatch):
    monkeypatch.setattr("django_datadog_logger.wsgi.get_wsgi_request", lambda: None)
    record = logging.makeLogRecord({"msg": "message", "levelname": "INFO"})

    log_entry = json.loads(DataDogJSONFormatter().format(record))

    assert "network.client.ip" not in log_entry


ORIENTATION_PATH = "/orientations/11111111-2222-4333-8444-555555555555/"
FILTERED = DataDogJSONFormatter.FILTERED_VALUE


def format_request_log(monkeypatch, request):
    monkeypatch.setattr("django_datadog_logger.wsgi.get_wsgi_request", lambda: request)
    record = logging.makeLogRecord({"msg": "message", "levelname": "INFO"})
    return json.loads(DataDogJSONFormatter().format(record))


@pytest.mark.no_django_db
@pytest.mark.parametrize("param", ["h", "token"])
def test_log_masks_sensitive_query_params(monkeypatch, param):
    request = RequestFactory().get(
        ORIENTATION_PATH, {param: "CANARY", "other": "value"}
    )

    log_entry = format_request_log(monkeypatch, request)

    assert "CANARY" not in json.dumps(log_entry)
    assert log_entry["http.url"] == f"{ORIENTATION_PATH}?{param}={FILTERED}&other=value"
    assert log_entry["http.url_details.queryString"] == {
        param: FILTERED,
        "other": "value",
    }
    assert log_entry["http.url_details.path"] == ORIENTATION_PATH


@pytest.mark.no_django_db
@pytest.mark.parametrize(
    "query_string,expected_query_string",
    [
        pytest.param("%68=CANARY", f"h={FILTERED}", id="encoded_name"),
        pytest.param(
            "h=CANARY&h=CANARY2", f"h={FILTERED}&h={FILTERED}", id="repeated_param"
        ),
    ],
)
def test_log_masks_obfuscated_sensitive_query_params(
    monkeypatch, query_string, expected_query_string
):
    request = RequestFactory().get(f"{ORIENTATION_PATH}?{query_string}")

    log_entry = format_request_log(monkeypatch, request)

    assert "CANARY" not in json.dumps(log_entry)
    assert log_entry["http.url"] == f"{ORIENTATION_PATH}?{expected_query_string}"
    assert log_entry["http.url_details.queryString"] == {"h": FILTERED}


@pytest.mark.no_django_db
@pytest.mark.parametrize(
    "url",
    [
        pytest.param(ORIENTATION_PATH, id="no_query_string"),
        pytest.param("/services/?q=a/b,c&x=%ZZ", id="no_sensitive_param"),
    ],
)
def test_log_keeps_url_without_sensitive_param(monkeypatch, url):
    request = RequestFactory().get(url)

    log_entry = format_request_log(monkeypatch, request)

    assert log_entry["http.url"] == url
