"""Authenticate API requests with access tokens issued by Keycloak (OpenID Connect).

Flow: the client gets an access token from Keycloak (realm "techmarket") and sends
`Authorization: Bearer <token>`. This class verifies the RS256 signature with the realm's
public keys (JWKS), the issuer, the expiry and the authorised party (`azp`), then maps the
token to a local Django user. Realm role `shop-admin` gives staff rights (never superuser).

Tokens that were not issued by our Keycloak realm are ignored here, so the local SimpleJWT
login keeps working. Nothing is trusted before the signature is verified.
"""
import base64
import json
import logging

import jwt
from django.conf import settings
from django.contrib.auth import get_user_model
from jwt import PyJWKClient
from rest_framework import authentication, exceptions

audit = logging.getLogger("audit")
ADMIN_ROLE = "shop-admin"
_jwks_client = None


def _client():
    global _jwks_client
    if _jwks_client is None:
        _jwks_client = PyJWKClient(settings.KEYCLOAK_JWKS_URL, cache_keys=True, lifespan=3600)
    return _jwks_client


def _issuer_hint(token):
    """Read the (still untrusted) `iss` claim only to decide whether this token is ours."""
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        return json.loads(base64.urlsafe_b64decode(payload)).get("iss")
    except (IndexError, ValueError, TypeError):
        return None


class KeycloakJWTAuthentication(authentication.BaseAuthentication):
    def authenticate_header(self, request):
        return 'Bearer realm="techmarket"'

    def authenticate(self, request):
        if not settings.KEYCLOAK_ISSUER:
            return None  # identity provider not configured: feature is off
        parts = authentication.get_authorization_header(request).split()
        if not parts or parts[0].lower() != b"bearer":
            return None
        if len(parts) != 2:
            raise exceptions.AuthenticationFailed("Invalid Authorization header.")
        token = parts[1].decode("ascii", errors="ignore")
        if _issuer_hint(token) != settings.KEYCLOAK_ISSUER:
            return None  # not a Keycloak token: let the next authenticator decide
        try:
            key = _client().get_signing_key_from_jwt(token).key
            claims = jwt.decode(
                token, key, algorithms=["RS256"], issuer=settings.KEYCLOAK_ISSUER,
                options={"require": ["exp", "iat", "iss", "sub"], "verify_aud": False},
                leeway=10,
            )
        except (jwt.PyJWTError, OSError) as exc:
            audit.warning("keycloak_auth_rejected", extra={"event": "keycloak_auth_rejected",
                                                            "reason": type(exc).__name__})
            raise exceptions.AuthenticationFailed("Invalid or expired token.") from exc
        if claims.get("azp") != settings.KEYCLOAK_CLIENT_ID:
            audit.warning("keycloak_auth_rejected", extra={"event": "keycloak_auth_rejected",
                                                            "reason": "wrong_azp"})
            raise exceptions.AuthenticationFailed("Token was issued for another client.")
        return self._user(claims), claims

    @staticmethod
    def _user(claims):
        roles = set(claims.get("roles") or []) | set((claims.get("realm_access") or {}).get("roles") or [])
        # The username comes from the immutable Keycloak subject, never from a name the user
        # chooses, so a Keycloak account cannot take over a local account with the same name.
        username = f"kc_{claims['sub']}"
        User = get_user_model()
        user, created = User.objects.get_or_create(username=username, defaults={"email": claims.get("email", "")})
        if created:
            user.set_unusable_password()
        user.is_staff = ADMIN_ROLE in roles
        user.is_superuser = False
        user.save()
        audit.info("keycloak_login", extra={"event": "keycloak_login", "user": username, "staff": user.is_staff})
        return user
