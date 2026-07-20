"""Tests for graceful handling of Groww Feed live-index payloads."""

from __future__ import annotations

from data_platform.groww_client import GrowwClient


class FakeFeed:
    def __init__(self, payload):
        self.payload = payload
        self.unsubscribed = False

    def subscribe_index_value(self, instruments):
        pass

    def get_index_value(self):
        return self.payload

    def unsubscribe_index_value(self, instruments):
        self.unsubscribed = True


def _client_with_feed(monkeypatch, payload):
    client = GrowwClient()
    client.mock_mode = False
    feed = FakeFeed(payload)
    monkeypatch.setattr(client, "_ensure_feed", lambda: feed)
    monkeypatch.setattr("data_platform.groww_client.time.sleep", lambda _seconds: None)
    return client, feed


def test_live_index_value_returns_none_for_empty_feed_payload(monkeypatch):
    client, feed = _client_with_feed(monkeypatch, None)

    assert client.get_live_index_value("NSE", "CASH", "NIFTY") is None
    assert feed.unsubscribed


def test_live_index_value_returns_none_for_empty_nested_payload(monkeypatch):
    client, feed = _client_with_feed(monkeypatch, {"NSE": {"CASH": None}})

    assert client.get_live_index_value("NSE", "CASH", "NIFTY") is None
    assert feed.unsubscribed


def test_live_index_value_reads_nested_feed_value(monkeypatch):
    payload = {"NSE": {"CASH": {"NIFTY": {"value": 25123.45}}}}
    client, feed = _client_with_feed(monkeypatch, payload)

    assert client.get_live_index_value("NSE", "CASH", "NIFTY") == 25123.45
    assert feed.unsubscribed