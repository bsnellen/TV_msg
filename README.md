# TV Msg

A small Flask app that shows on-screen messages on a Samsung Smart TV (Tizen OS, incl. 2025 models) over IP — the same kind of pop-up the SmartThings app shows when the washer is done.

## How it works

Samsung's stock remote API has no public "show a toast" command. SmartThings-style native banners come from a Tizen web app running on the TV itself. TV Msg uses two methods:

1. **Native banner** (like SmartThings): if a companion notification app is installed on the TV (e.g. [samsung-tv-notify](https://github.com/LarsNorgaard/samsung-tv-notify)'s *HA Notify* app, which listens on port 8099), TV Msg posts the message to it and the TV shows its own native banner.
2. **TV browser overlay** (no sideloading needed): otherwise TV Msg launches the TV's built-in browser on a full-screen page with your message, then closes it again afterwards.

With `method: auto` (default) it prefers the native banner and falls back to the overlay.

The TV is driven through the Tizen remote-control WebSocket API using [`samsungtvws`](https://github.com/xchwarze/samsung-tv-ws-api). Recent models (2022+, incl. 2025) use TLS on port 8002; older ones use plain port 8001 — the client tries both automatically.

## Setup

Requirements: Python 3.10+, and the TV reachable from the same subnet (Samsung TVs refuse WebSocket connections across subnets/VLANs).

```bash
pip install -r requirements.txt
export TV_IP=192.168.1.50          # your TV's IP
python app.py                      # serves on 0.0.0.0:5000
```

Open `http://<this-host>:5000/`, type a message and send it.

### First-time pairing

The first WebSocket connection makes the TV show an **Allow** prompt. Accept it with the remote (the client name shows up as *TV Msg*). If the TV keeps asking, set
*Settings → General → External Device Manager → Device Connection Manager → Access Notification Settings → First Time Only*.

The granted token is stored at `~/.config/tv_msg/token` (override with `TV_TOKEN_FILE`).

### Optional: native banners

For real native banners, install the [HA Notify](https://github.com/LarsNorgaard/samsung-tv-notify) Tizen app on the TV (requires developer mode and a Samsung certificate). Check it with `curl http://<TV-IP>:8099/health` — when it answers `{"ok":true}`, TV Msg uses it automatically.

## API

```
POST /notify
  {"title": "Laundry",              # optional
   "message": "The washer is done.",  # required
   "timeout": 10,                   # seconds on screen, 3–300
   "method": "auto"}                # auto | banner | overlay

GET  /health     → TV reachability, pairing state, banner-app presence
GET  /overlay/<id> → the full-screen page pushed to the TV browser
```

Examples:

```bash
curl -X POST http://localhost:5000/notify \
  -H 'Content-Type: application/json' \
  -d '{"title":"Laundry","message":"The washer is done."}'

curl http://localhost:5000/health
```

## Configuration (environment variables)

| Variable | Default | Purpose |
|---|---|---|
| `TV_IP` | — | TV's IP address (required) |
| `TV_NAME` | `TV Msg` | Client name shown in the TV's Allow prompt |
| `TV_TOKEN_FILE` | `~/.config/tv_msg/token` | Pairing token storage |
| `TV_BANNER_PORT` | `8099` | Port of the companion banner app on the TV |
| `FLASK_PORT` | `5000` | Port this app serves on |
| `OVERLAY_BASE_URL` | auto-detected | Override base URL used for TV browser pages |
| `OVERLAY_AUTO_EXIT` | `1` | Send `KEY_EXIT` after the overlay timeout to return to the previous app |

## Notes

- The TV must be on (or in network standby) to show messages; the API won't wake it.
- The overlay method interrupts whatever is on screen; the banner method doesn't.
- The `/notify` endpoint has no authentication — keep the app on a trusted LAN.

## Tests

```bash
pip install pytest
pytest
```
