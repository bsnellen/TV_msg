"""Samsung TV client: native banners via a companion Tizen app, browser overlay via the remote WebSocket API."""

import json
import os
import socket
import threading
import time
import urllib.error
import urllib.request

from samsungtvws import SamsungTVWS
from samsungtvws.exceptions import ConnectionFailure, ResponseError, UnauthorizedError

BANNER_PORT = int(os.getenv("TV_BANNER_PORT", "8099"))
WS_PORT_ORDER = [(8002, "wss"), (8001, "ws")]

BANNER_TIMEOUT = 2.0
WS_TIMEOUT = 6.0

KEY_EXIT = "KEY_EXIT"


class TvError(Exception):
    """The TV could not be reached or refused the command."""


class TvPairingError(TvError):
    """The TV is reachable but has not granted access to this client yet."""


class TvClient:
    """Remote-control WebSocket client that auto-detects TLS (8002) vs plain (8001)."""

    def __init__(self, host, name="TV Msg", token_file=None, port_order=WS_PORT_ORDER):
        self.host = host
        self.name = name
        self.token_file = token_file
        self.port_order = port_order
        self._tv = None
        self._port = None

    def _connect(self):
        if self._tv is not None:
            return self._tv
        ports = self.port_order
        if self._port is not None:
            ports = [(p, s) for p, s in ports if p == self._port] + [
                (p, s) for p, s in ports if p != self._port
            ]
        last_error = None
        for port, _scheme in ports:
            tv = None
            try:
                tv = SamsungTVWS(
                    host=self.host,
                    port=port,
                    timeout=WS_TIMEOUT,
                    name=self.name,
                    token_file=self.token_file,
                )
                tv.open()
            except UnauthorizedError as exc:
                if tv is not None:
                    tv.close()
                raise TvPairingError(
                    "TV is reachable but access was not granted yet. "
                    "Accept the 'Allow' prompt on the TV, then try again."
                ) from exc
            except (ConnectionFailure, ResponseError, OSError) as exc:
                if tv is not None:
                    tv.close()
                last_error = exc
                continue
            self._tv = tv
            self._port = port
            return tv
        raise TvError(f"Could not connect to TV at {self.host}: {last_error}")

    @property
    def port(self):
        return self._port

    def send_key(self, key):
        tv = self._connect()
        tv.send_key(key)

    def open_browser(self, url):
        tv = self._connect()
        tv.open_browser(url)

    def close(self):
        if self._tv is not None:
            try:
                self._tv.close()
            finally:
                self._tv = None

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        self.close()


def banner_health(host, port=BANNER_PORT, timeout=BANNER_TIMEOUT):
    """True when the companion notification app answers on its health endpoint."""
    url = f"http://{host}:{port}/health"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            return response.status == 200
    except (urllib.error.URLError, OSError):
        return False


def send_banner(host, title, message, timeout, port=BANNER_PORT):
    """Show a native banner through the companion app on the TV."""
    payload = json.dumps({"title": title, "message": message, "timeout": timeout}).encode()
    request = urllib.request.Request(
        f"http://{host}:{port}/notify",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=BANNER_TIMEOUT) as response:
            if response.status != 200:
                raise TvError(f"Banner app returned HTTP {response.status}")
    except (urllib.error.URLError, OSError) as exc:
        raise TvError(f"Banner app not reachable on {host}:{port}: {exc}") from exc


def local_ip_for(host):
    """Best-effort local IP that can reach the TV, for building overlay URLs."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.connect((host, 9))
        return probe.getsockname()[0]


def schedule_exit_key(host, name, token_file, delay):
    """Close the TV browser after the overlay is done, best effort."""

    def _run():
        time.sleep(delay)
        try:
            with TvClient(host, name=name, token_file=token_file) as client:
                client.send_key(KEY_EXIT)
        except (TvError, OSError):
            pass

    threading.Thread(target=_run, daemon=True).start()
