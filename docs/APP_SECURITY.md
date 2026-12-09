# Application & Authentication Security

Owner: Student 1 (Application & Authentication Security).
Scope: defensive coding, business logic security, identity & access management
(IAM), data masking, security logging and the application side of monitoring /
incident management.

This document reviews the controls that are implemented in the TechMarket-Secure
application code and describes the conventions the team follows.

## 1. Identity & Access Management (IAM)

### Authentication
- Web (storefront): Django session authentication. Views that need a logged-in
  user are protected with `@login_required` (cart, checkout, profile, orders).
- API: token authentication. `POST /api/auth/login/` validates the credentials
  with `authenticate()` and returns a token; `POST /api/auth/logout/` deletes the
  active token. JWT (`rest_framework_simplejwt`) and session auth are also
  configured as the default DRF authentication classes.
- Passwords are hashed with Argon2 (`Argon2PasswordHasher` first in
  `PASSWORD_HASHERS`) and checked against Django's password validators
  (minimum length, common-password, numeric, user-attribute similarity).
- Access tokens are short-lived: JWT access token 15 minutes, refresh 1 day.

### Authorization (permissions per endpoint)

| Endpoint | Permission | Notes |
|---|---|---|
| `POST /api/auth/login/` | AllowAny | Public, issues a token |
| `POST /api/auth/logout/` | IsAuthenticated | Deletes the caller's token |
| `GET/POST /api/orders/` | IsAuthenticated | Returns and creates only the caller's orders |
| `GET/PUT /api/orders/<id>/` | IsAuthenticated | Object is scoped to the caller (see IDOR) |
| `GET /api/admin/orders/` | IsAdminUser | Admin-only, all orders |

## 2. Business logic security & defensive coding

### IDOR protection (object-level access control)
Orders are always looked up together with the current user, so one user can
never read or change another user's order:
- list: `Order.objects.filter(user=request.user)`
- create: `serializer.save(user=request.user)`
- detail/update: `get_object_or_404(Order, pk=pk, user=user)`

### Anti-tampering
- `Order.status` is in the serializer's `read_only_fields`, so a customer cannot
  change the status of their order; status is set by staff / the system.
- The product of an existing order cannot be changed, and only `pending` orders
  can be modified.
- `quantity` is validated (1..10) and checked against available stock.

### Input validation
- Registration uses `RegisterForm` (email required) on top of Django's
  `UserCreationForm`, so password rules apply at sign-up.
- API input is validated by DRF serializers before anything is saved.

### Other defensive coding rules we follow
- No secrets in code: configuration and secrets come from the environment / a
  secret store, never hardcoded.
- Coupon codes are generated with the `secrets` module, not the predictable
  `random` module.
- User-controlled values are escaped in templates (Django auto-escaping) and are
  never used to build raw SQL.

## 3. Security logging (observability, application side)

The application emits structured security events so the monitoring stack can
collect them. See `shop/security_logging.py` and the `LOGGING` config in
`settings.py`.

- Events: `auth.login`, `auth.logout`, `auth.login_failed`, `auth.register`,
  `order.placed`, `profile.updated`.
- Format: one JSON line per event in `logs/security.log` (rotating file) and on
  the console. Each line has: time, event, user (or `anonymous`), client IP,
  outcome, HTTP method and path.
- Login / logout / failed login are captured centrally through Django auth
  signals, so every entry point is covered.
- Secrets are never logged. The failed-login event records only the attempted
  username (never the password).

Example line:

    {"time": "...", "event": "auth.login_failed", "user": "anonymous",
     "ip": "127.0.0.1", "outcome": "failure", "detail": {"attempted_username": "alice"}}

## 4. Data masking

Personal data is masked before it appears in logs or the admin UI. See
`shop/masking.py`.
- `redact_mapping` drops secret keys (password, token, secret, ...) and masks
  personal-data keys (email, phone, card, coupon). It runs on every logged
  `detail` payload.
- The Django admin shows the customer email and coupon code masked in the
  `Order` and `CustomerProfile` list views (e.g. `a***@g***.com`,
  `WE*******26`), so personal data is not exposed to staff in plain text.

## 5. Incident management (application input)

Incident detection is built on the security events above. These are the
application-level signals and the rules the monitoring side can alert on:

| Signal (from the logs) | Possible incident | Suggested rule |
|---|---|---|
| Many `auth.login_failed` from one IP in a short window | Password brute-force / credential stuffing | >= 5 failures from one IP in 5 min -> alert |
| `auth.login_failed` for one username across many IPs | Targeted account attack | >= 10 failures for one user in 15 min -> alert |
| 403 / permission-denied spikes on admin endpoints | Privilege-escalation attempt | any non-admin hitting `/api/admin/...` -> review |
| Unusual burst of `order.placed` by one user | Abuse / automated ordering | rate above normal baseline -> review |

When an alert fires, the responder uses the JSON logs (user, IP, time, path) to
scope the incident, then blocks the IP / disables the account as needed.

## 6. How to verify

1. Run the app, then register, log in and out, try a wrong password, place an
   order.
2. Open `logs/security.log` and confirm the JSON events appear and that no
   password is present.
3. Open the Django admin (`/admin`) and confirm the email and coupon are shown
   masked in the Customer profiles and Orders lists.
