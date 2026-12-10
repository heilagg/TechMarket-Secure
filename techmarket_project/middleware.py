"""Audit logging: one structured JSON event per request plus authentication events.

Logged: method, path (no query string, so tokens in URLs are never stored), status,
user, client IP, duration. Never logged: passwords, tokens, request bodies.
"""
import logging
import time
import uuid

from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed

audit = logging.getLogger('audit')
SKIP_PREFIXES = ('/static/',)


def client_ip(request):
    # The WAF/proxy puts the real client first in X-Forwarded-For. This is only
    # trustworthy because the app is reachable only through the proxy.
    forwarded = request.META.get('HTTP_X_FORWARDED_FOR', '')
    if forwarded:
        return forwarded.split(',')[0].strip()
    return request.META.get('REMOTE_ADDR', '')


class AuditMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path.startswith(SKIP_PREFIXES):
            return self.get_response(request)
        started = time.monotonic()
        request_id = request.META.get('HTTP_X_REQUEST_ID') or uuid.uuid4().hex
        response = self.get_response(request)
        user = getattr(request, 'user', None)
        status = response.status_code
        level = logging.ERROR if status >= 500 else logging.WARNING if status in (401, 403, 429) else logging.INFO
        audit.log(
            level, 'http_request',
            extra={
                'event': 'http_request',
                'request_id': request_id,
                'ip': client_ip(request),
                'method': request.method,
                'path': request.path,
                'status': status,
                'user': user.get_username() if user is not None and user.is_authenticated else None,
                'ms': int((time.monotonic() - started) * 1000),
            },
        )
        response['X-Request-ID'] = request_id
        return response


def _on_login(sender, request, user, **kwargs):
    audit.info('login_ok', extra={'event': 'login_ok', 'user': user.get_username(),
                                  'ip': client_ip(request) if request else None})


def _on_logout(sender, request, user, **kwargs):
    audit.info('logout', extra={'event': 'logout', 'user': user.get_username() if user else None,
                                'ip': client_ip(request) if request else None})


def _on_login_failed(sender, credentials, request=None, **kwargs):
    # Only the username is recorded, never the password.
    audit.warning('login_failed', extra={'event': 'login_failed', 'user': credentials.get('username'),
                                         'ip': client_ip(request) if request else None})


user_logged_in.connect(_on_login, dispatch_uid='audit_login')
user_logged_out.connect(_on_logout, dispatch_uid='audit_logout')
user_login_failed.connect(_on_login_failed, dispatch_uid='audit_login_failed')
