"""Recheck the already signature-verified license dates during a GUI session."""
from datetime import date


def require_current_license(payload, today=None):
    current = today or date.today()
    if current < date.fromisoformat(payload["starts"]):
        raise ValueError("授权尚未生效 / License not active")
    if current > date.fromisoformat(payload["expires"]):
        raise ValueError("授权已到期 / License expired")
    return True
