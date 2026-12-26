import time

import pyotp
from SmartApi import SmartConnect

from ginger.config import secret

_session = {"api": None, "token": None, "expires": 0.0}
SESSION_SECONDS = 24 * 3600


def login() -> None:
    api = SmartConnect(api_key=secret("ANGEL_API_KEY"))
    totp = pyotp.TOTP(secret("ANGEL_TOTP_SECRET")).now()
    data = api.generateSession(secret("ANGEL_CLIENT_ID"), secret("ANGEL_PASSWORD"), totp)
    if not data or not data.get("status"):
        msg = data.get("message", "login failed") if data else "login failed"
        raise RuntimeError(f"Angel One: {msg}")
    _session.update(
        api=api,
        token=data["data"]["jwtToken"],
        expires=time.time() + SESSION_SECONDS,
    )


def is_logged_in() -> bool:
    return bool(_session["token"]) and time.time() < _session["expires"]


def api():
    return _session["api"]
