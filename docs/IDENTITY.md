# Identity and access management (Keycloak, OpenID Connect)

Keycloak (realm `techmarket`) is the identity provider. The API accepts two kinds of bearer tokens: tokens from the local login (`/api/auth/login/`, SimpleJWT, 15 minutes) and Keycloak access tokens. Keycloak is switched off until `KEYCLOAK_ISSUER` is set.

## What the application checks (`shop/keycloak_auth.py`)

| Check | Why |
|---|---|
| RS256 signature against the realm public keys (JWKS, cached 1 hour) | Only Keycloak can issue tokens; `alg=none` and HS256 tokens are rejected |
| `iss` equals `KEYCLOAK_ISSUER`, `exp`, `iat`, `sub` present | Wrong realm, expired or incomplete tokens are rejected |
| `azp` equals `KEYCLOAK_CLIENT_ID` | A token for another application is not accepted |
| Username is `kc_<sub>` | A Keycloak user called `admin` cannot take over a local `admin` account |
| Role `shop-admin` gives `is_staff`, never `is_superuser` | Least privilege; roles are re-read on every request |
| Failed tokens are logged as `keycloak_auth_rejected` | Visible on the Grafana dashboard |

Tokens that do not come from Keycloak are passed to the next authenticator, so the local login keeps working. 11 tests in `shop/tests.py` (`KeycloakAuthTests`) cover these cases.

## Run it

```bash
cd infra && cp .env.example .env            # set KC_DB_PASSWORD, KC_ADMIN_PASSWORD, TECHMARKET_CLIENT_SECRET
docker compose up -d                        # Keycloak on http://localhost:8080 (localhost only)
```

In `.env` of the app:

```
KEYCLOAK_ISSUER=http://localhost:8080/realms/techmarket
KEYCLOAK_CLIENT_ID=techmarket-web
```

Create a test user in the admin console (Realm techmarket, Users, Add user, set a password, Role mapping: `customer` or `shop-admin`). To get a token for the demo, the client needs the direct grant switched on. **Do this only on a local demo, never in production**, and switch it off after:

```bash
docker compose exec keycloak /opt/keycloak/bin/kcadm.sh config credentials --server http://localhost:8080 --realm master --user admin
docker compose exec keycloak /opt/keycloak/bin/kcadm.sh update clients/$(docker compose exec -T keycloak /opt/keycloak/bin/kcadm.sh get clients -r techmarket -q clientId=techmarket-web --fields id --format csv --noquotes | tr -d '\r') -r techmarket -s directAccessGrantsEnabled=true
curl -s -d grant_type=password -d client_id=techmarket-web -d client_secret=$TECHMARKET_CLIENT_SECRET \
  -d username=<user> -d password=<password> http://localhost:8080/realms/techmarket/protocol/openid-connect/token
curl -H "Authorization: Bearer <access_token>" http://localhost:8000/api/orders/
```

## Production notes

- The production container runs in a network without internet access. Attach the app to the network of Keycloak so that it can read the JWKS, and put Keycloak behind HTTPS (`start` instead of `start-dev`).
- Keycloak admin and database passwords come from the secrets store (`docs/SECRETS.md`), not from the repository.
- MFA and brute-force detection can be switched on per realm in Keycloak.
