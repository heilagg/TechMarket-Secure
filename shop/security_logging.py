"""
Application security logging (Student 1 - Application & Authentication Security).

A single place that emits structured (JSON) security events to the "security"
logger. The monitoring / observability stack reads these events. Sensitive
values are never written: see `_redact` and the Phase 2 masking filter.
"""
import json
import logging

from django.contrib.auth.signals import (
    user_logged_in,
    user_logged_out,
    user_login_failed,
)
from django.dispatch import receiver

security_logger = logging.getLogger("security")

# Keys whose values must never reach the logs, even by accident.
_SENSITIVE_KEYS = ("password", "passwd", "token", "secret", "authorization",
                   "cvv", "card", "api_key")


def _redact(detail: dict) -> dict:
    """Drop obviously sensitive keys from the detail payload."""
    clean = {}
    for key, value in detail.items():
        if any(s in key.lower() for s in _SENSITIVE_KEYS):
            clean[key] = "***"
        else:
            clean[key] = value
    return clean


class JsonFormatter(logging.Formatter):
    """Render each security event as a single JSON line."""

    def format(self, record):
        payload = {
            "time": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "event": getattr(record, "event", record.getMessage()),
        }
        for key in ("user", "ip", "outcome", "method", "path", "detail"):
            value = getattr(record, key, None)
            if value is not None:
                payload[key] = value
        return json.dumps(payload, ensure_ascii=False)


def _client_ip(request):
    if request is None:
        return None
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR")


def _username(request, user):
    actor = user
    if actor is None and request is not None:
        actor = getattr(request, "user", None)
    if actor is not None and getattr(actor, "is_authenticated", False):
        return actor.get_username()
    return "anonymous"


def log_security_event(event, request=None, user=None, outcome="success", **detail):
    """Emit one structured security event.

    event:   short dotted name, e.g. "auth.login", "order.placed".
    outcome: "success" or "failure".
    detail:  extra context (sensitive keys are redacted automatically).
    """
    extra = {
        "event": event,
        "user": _username(request, user),
        "ip": _client_ip(request),
        "outcome": outcome,
        "method": getattr(request, "method", None),
        "path": getattr(request, "path", None),
    }
    if detail:
        extra["detail"] = _redact(detail)
    security_logger.info(event, extra=extra)


# ---- Authentication events via Django signals (fire centrally) ----

@receiver(user_logged_in)
def _on_login(sender, request, user, **kwargs):
    log_security_event("auth.login", request=request, user=user, outcome="success")


@receiver(user_logged_out)
def _on_logout(sender, request, user, **kwargs):
    log_security_event("auth.logout", request=request, user=user, outcome="success")


@receiver(user_login_failed)
def _on_login_failed(sender, credentials, request=None, **kwargs):
    # credentials also carries the password - log only the attempted username.
    log_security_event(
        "auth.login_failed",
        request=request,
        outcome="failure",
        attempted_username=(credentials or {}).get("username"),
    )
