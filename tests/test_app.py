import json
import urllib.error

import pytest

import app as app_module
import tv
from tv import TvClient, TvPairingError


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(app_module, "TV_IP", "192.0.2.10")
    app_module.messages.clear()
    return app_module.app.test_client()


def test_notify_requires_message(client):
    response = client.post("/notify", json={"title": "Laundry"})
    assert response.status_code == 400
    assert response.get_json()["error"] == "message is required"


def test_notify_rejects_bad_timeout(client):
    response = client.post("/notify", json={"message": "hi", "timeout": 1})
    assert response.status_code == 400


def test_notify_rejects_bad_method(client):
    response = client.post("/notify", json={"message": "hi", "method": "toast"})
    assert response.status_code == 400


def test_notify_banner_method(client, monkeypatch):
    calls = {}
    monkeypatch.setattr(
        app_module, "send_banner",
        lambda host, title, message, timeout: calls.update(
            host=host, title=title, message=message, timeout=timeout
        ),
    )
    response = client.post(
        "/notify",
        json={"title": "Laundry", "message": "The washer is done.", "timeout": 15, "method": "banner"},
    )
    assert response.status_code == 200
    assert response.get_json() == {"ok": True, "method": "banner", "timeout": 15}
    assert calls == {"host": "192.0.2.10", "title": "Laundry", "message": "The washer is done.", "timeout": 15}


def test_notify_auto_falls_back_to_overlay(client, monkeypatch):
    monkeypatch.setattr(app_module, "banner_health", lambda host: False)

    opened = {}
    class FakeClient:
        def __init__(self, host, name=None, token_file=None):
            opened["host"] = host
        def __enter__(self):
            return self
        def __exit__(self, *exc_info):
            return False
        def open_browser(self, url):
            opened["url"] = url
    monkeypatch.setattr(app_module, "TvClient", FakeClient)
    monkeypatch.setattr(app_module, "schedule_exit_key", lambda *args: None)
    monkeypatch.setattr(app_module, "local_ip_for", lambda host: "192.0.2.5")

    response = client.post("/notify", json={"title": "Hi", "message": "Hello TV"})
    assert response.status_code == 200
    body = response.get_json()
    assert body["method"] == "overlay"
    assert opened["url"].startswith("http://192.0.2.5:5000/overlay/")


def test_overlay_page_renders_once(client):
    message_id = app_module.store_message("Laundry", "The washer is done.", 10)
    response = client.get(f"/overlay/{message_id}")
    assert response.status_code == 200
    assert b"The washer is done." in response.data
    assert client.get(f"/overlay/{message_id}").status_code == 302


def test_health_reports_banner_and_pairing(client, monkeypatch):
    monkeypatch.setattr(app_module, "banner_health", lambda host: True)

    class Paired:
        def __init__(self, *args, **kwargs):
            self.port = 8002
        def __enter__(self):
            return self
        def __exit__(self, *exc_info):
            return False

    class Unpaired:
        def __init__(self, *args, **kwargs):
            raise TvPairingError("not paired")
        def __enter__(self):
            return self
        def __exit__(self, *exc_info):
            return False

    monkeypatch.setattr(app_module, "TvClient", Paired)
    assert client.get("/health").get_json() == {"ok": True, "websocket": "ok", "banner_app": True}

    monkeypatch.setattr(app_module, "TvClient", Unpaired)
    body = client.get("/health").get_json()
    assert body["websocket"] == "needs_pairing"


def test_tv_client_tries_tls_port_first(monkeypatch):
    attempts = []

    class FakeTvWS:
        def __init__(self, host, port=8001, **kwargs):
            attempts.append(port)
            if port == 8002:
                raise tv.ConnectionFailure({"event": "error"})
        def open(self):
            return object()
        def close(self):
            pass
        def send_key(self, key):
            pass

    monkeypatch.setattr(tv, "SamsungTVWS", FakeTvWS)
    with TvClient("192.0.2.10") as client:
        client.send_key("KEY_POWER")
        assert client.port == 8001
    assert attempts == [8002, 8001]


def test_tv_client_pairing_error(monkeypatch):
    class FakeTvWS:
        def __init__(self, host, port=8001, **kwargs):
            pass
        def open(self):
            raise tv.UnauthorizedError({"event": "ms.channel.unauthorized"})
        def close(self):
            pass

    monkeypatch.setattr(tv, "SamsungTVWS", FakeTvWS)
    with pytest.raises(TvPairingError):
        TvClient("192.0.2.10").send_key("KEY_POWER")


def test_send_banner_posts_json(monkeypatch):
    captured = {}

    class FakeResponse:
        status = 200
        def __enter__(self):
            return self
        def __exit__(self, *exc_info):
            return False

    def fake_urlopen(request, timeout):
        captured["url"] = request.full_url
        captured["data"] = json.loads(request.data)
        return FakeResponse()

    monkeypatch.setattr(tv.urllib.request, "urlopen", fake_urlopen)
    tv.send_banner("192.0.2.10", "Laundry", "Done", 10)
    assert captured["url"] == "http://192.0.2.10:8099/notify"
    assert captured["data"] == {"title": "Laundry", "message": "Done", "timeout": 10}


def test_send_banner_unreachable(monkeypatch):
    def fake_urlopen(request, timeout):
        raise urllib.error.URLError("refused")

    monkeypatch.setattr(tv.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(tv.TvError):
        tv.send_banner("192.0.2.10", "Laundry", "Done", 10)
