"""Flask app that shows on-screen messages on a Samsung TV (2025 Tizen) over IP."""

import os
import secrets
import time
import uuid

from flask import Flask, jsonify, redirect, render_template, request, url_for

from tv import (
    BANNER_PORT,
    KEY_EXIT,
    TvClient,
    TvPairingError,
    banner_health,
    local_ip_for,
    schedule_exit_key,
    send_banner,
)

TV_IP = os.getenv("TV_IP", "")
TV_NAME = os.getenv("TV_NAME", "TV Msg")
TOKEN_FILE = os.getenv("TV_TOKEN_FILE", os.path.expanduser("~/.config/tv_msg/token"))
FLASK_PORT = int(os.getenv("FLASK_PORT", "5000"))
OVERLAY_BASE_URL = os.getenv("OVERLAY_BASE_URL", "")
OVERLAY_AUTO_EXIT = os.getenv("OVERLAY_AUTO_EXIT", "1") == "1"

MAX_TITLE = 100
MAX_MESSAGE = 1000
MIN_TIMEOUT = 3
MAX_TIMEOUT = 300
MESSAGE_TTL = 600

app = Flask(__name__)
messages = {}


def store_message(title, message, timeout):
    message_id = uuid.uuid4().hex
    messages[message_id] = {
        "title": title,
        "message": message,
        "timeout": timeout,
        "created": time.time(),
    }
    for old_id, old in list(messages.items()):
        if time.time() - old["created"] > MESSAGE_TTL:
            messages.pop(old_id, None)
    return message_id


def overlay_url(message_id):
    if OVERLAY_BASE_URL:
        return f"{OVERLAY_BASE_URL.rstrip('/')}/overlay/{message_id}"
    return f"http://{local_ip_for(TV_IP)}:{FLASK_PORT}/overlay/{message_id}"


def parse_notify_request():
    data = request.get_json(silent=True) or request.form
    message = (data.get("message") or "").strip()
    title = (data.get("title") or "").strip()
    method = (data.get("method") or "auto").strip().lower()
    raw_timeout = data.get("timeout")
    try:
        timeout = int(raw_timeout) if raw_timeout not in (None, "") else 10
    except (TypeError, ValueError):
        return None, "timeout must be an integer number of seconds"
    if not message:
        return None, "message is required"
    if len(message) > MAX_MESSAGE:
        return None, f"message must be at most {MAX_MESSAGE} characters"
    if len(title) > MAX_TITLE:
        return None, f"title must be at most {MAX_TITLE} characters"
    if not MIN_TIMEOUT <= timeout <= MAX_TIMEOUT:
        return None, f"timeout must be between {MIN_TIMEOUT} and {MAX_TIMEOUT} seconds"
    if method not in ("auto", "banner", "overlay"):
        return None, "method must be auto, banner or overlay"
    return {
        "title": title,
        "message": message,
        "timeout": timeout,
        "method": method,
    }, None


def show_overlay(spec):
    message_id = store_message(spec["title"], spec["message"], spec["timeout"])
    url = overlay_url(message_id)
    with TvClient(TV_IP, name=TV_NAME, token_file=TOKEN_FILE) as client:
        client.open_browser(url)
    if OVERLAY_AUTO_EXIT:
        schedule_exit_key(TV_IP, TV_NAME, TOKEN_FILE, spec["timeout"] + 2)
    return "overlay"


def show_notification(spec):
    if spec["method"] == "banner":
        send_banner(TV_IP, spec["title"], spec["message"], spec["timeout"])
        return "banner"
    if spec["method"] == "overlay":
        return show_overlay(spec)
    if banner_health(TV_IP):
        send_banner(TV_IP, spec["title"], spec["message"], spec["timeout"])
        return "banner"
    return show_overlay(spec)


@app.route("/", methods=["GET"])
def index():
    return render_template(
        "index.html",
        tv_ip=TV_IP or "(not set)",
        banner_port=BANNER_PORT,
        app_port=FLASK_PORT,
        exit_key=KEY_EXIT,
    )


@app.route("/notify", methods=["POST"])
def notify():
    if not TV_IP:
        return jsonify(ok=False, error="TV_IP is not configured"), 500
    spec, error = parse_notify_request()
    if error:
        return jsonify(ok=False, error=error), 400
    try:
        used = show_notification(spec)
    except TvPairingError as exc:
        return jsonify(ok=False, error=str(exc), needs_pairing=True), 503
    except Exception as exc:
        return jsonify(ok=False, error=str(exc)), 502
    return jsonify(ok=True, method=used, timeout=spec["timeout"])


@app.route("/overlay/<message_id>", methods=["GET"])
def overlay(message_id):
    item = messages.get(message_id)
    if item is None:
        return redirect(url_for("index"))
    messages.pop(message_id, None)
    return render_template(
        "overlay.html",
        title=item["title"],
        message=item["message"],
        timeout=item["timeout"],
        nonce=secrets.token_hex(8),
    )


@app.route("/health", methods=["GET"])
def health():
    if not TV_IP:
        return jsonify(ok=False, error="TV_IP is not configured"), 500
    banner = banner_health(TV_IP)
    ws_status = "down"
    try:
        with TvClient(TV_IP, name=TV_NAME, token_file=TOKEN_FILE) as client:
            ws_status = "ok" if client.port else "down"
    except TvPairingError:
        ws_status = "needs_pairing"
    except Exception:
        ws_status = "down"
    return jsonify(ok=ws_status in ("ok", "needs_pairing"), websocket=ws_status, banner_app=banner)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=FLASK_PORT, threaded=True)
