import json
import logging
from pathlib import Path

import httpx
import pytest
from django.core.cache import cache

from routing.clients import routing_client

GEOCODE = json.loads(
    (Path(__file__).parent / "fixtures" / "tomtom_geocode_chicago.json").read_text()
)
TEST_KEY = "not-a-real-key"


@pytest.fixture(autouse=True)
def _setup(monkeypatch):
    cache.clear()
    monkeypatch.setenv("ROUTING_API_KEY", TEST_KEY)


def geocode_with_mock_transport(query):
    client = httpx.Client(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, json=GEOCODE))
    )
    return routing_client.geocode(query, client=client)


def test_http_libraries_are_quiet_by_default():
    assert logging.getLogger("httpx").getEffectiveLevel() == logging.WARNING
    assert logging.getLogger("httpcore").getEffectiveLevel() == logging.WARNING


def test_no_log_record_contains_the_key_even_with_the_root_logger_at_info(caplog):
    with caplog.at_level(logging.INFO):
        places = geocode_with_mock_transport("chicago")
    assert places
    assert not [r for r in caplog.records if "key=" in r.getMessage()]
    assert TEST_KEY not in caplog.text


def test_the_check_would_notice_httpx_logging_the_url(caplog, monkeypatch):
    """Control: with the httpx logger opened up, the URL (and its key) does get logged."""
    monkeypatch.setattr(logging.getLogger("httpx"), "level", logging.INFO)
    with caplog.at_level(logging.INFO):
        geocode_with_mock_transport("chicago illinois")
    assert [r for r in caplog.records if "key=" in r.getMessage()]
