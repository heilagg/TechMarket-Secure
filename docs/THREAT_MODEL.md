# TechMarket: Architecture and Threat Model

Author: Student 3 (Offensive Validation & Runtime Security)

## 1. About the project

TechMarket is an online phone store built with Django and Django REST Framework. It has three entry points:

| Entry point | What it does | Who uses it |
|---|---|---|
| Storefront (`/`) | Browse catalog, register, log in, cart, checkout, lucky-wheel coupon | Customers (session login) |
| REST API (`/api/`) | Log in for a token, create, read, change and delete own orders | API clients (token login) |
| Admin (`/admin/`) | Manage products and orders | Staff |

Data lives in a SQLite database: users, brands, categories, phones (price, stock), orders and customer profiles (coupons).

## 2. Architecture

```mermaid
flowchart LR
  subgraph Internet["Untrusted: Internet"]
    U["Customer browser"]
    C["API client"]
    X["Attacker"]
  end
  subgraph Server["Trusted: application server"]
  W["Nginx + ModSecurity CRS WAF (blocking)"]
    A["Django + DRF app"]
    D[("SQLite database")]
  end
  U --> W
  C --> W
  X --> W
  W --> A
  A --> D
```

**Trust boundaries**

- **TB1: Internet to server.** Everything coming in (forms, URL parameters, JSON, headers, cookies) is untrusted.
- **TB2: Application to database.** Only the application should reach the database.

**Authentication**

- Storefront: Django session cookie.
- Protected REST API: JWT Bearer authentication from `/api/token/` (access 15 min, refresh 1 day). `/api/auth/login/` is a separate rate-limited endpoint returning a rotating DRF token; protected API resources do not enable DRF `TokenAuthentication`. Fuzzing uses JWT for protected API tests and the custom login endpoint for throttling and token-rotation tests.

## 3. What we protect

| ID | Asset | Why it matters |
|---|---|---|
| A1 | User accounts, sessions, API tokens | Account takeover |
| A2 | Customer data and order history | Privacy |
| A3 | Orders, stock, promo codes | Money loss |
| A4 | Admin panel | Full control of the store |
| A5 | `SECRET_KEY` and other secrets | Forging sessions and signed data |
| A6 | Availability of the site | Sales, reputation |
| A7 | Source code, dependencies and the CI/CD pipeline | A compromised pipeline or dependency ships attacker code to every user |

## 4. Who can attack

- Anonymous visitor.
- Registered customer who abuses their own account (most important for this shop).
- Another website that tricks a customer's browser.
- Automated bots and scanners.

## 5. Threats

Method: manual review of `settings.py`, `urls.py`, `shop/views.py`, `shop/models.py`, `shop/serializers.py`, `shop/api_urls.py`, `shop/urls.py` and STRIDE.

**Risk = Likelihood (1 to 3) x Impact (1 to 3).** 1 to 3 Low, 4 to 6 Medium, 9 High.
**Status:** "Open" means the problem exists in the current code. "Fix proposed" means a change is in `patches/code-fixes.patch` or the hardened `settings.py`, but it is not merged yet. "Fixed (PR #n)" means the fix is merged into `main` and checked by the CI security pipeline.

| ID | STRIDE | Threat and how the attack works | Asset | L | I | Risk | Fix | Status |
|---|---|---|---|---|---|---|---|---|
| T1 | Tampering | **Customer sets their own order status.** `status` is writable in `OrderSerializer`; `POST`/`PUT /api/orders/` with `"status": "delivered"` works | A3 | 3 | 3 | 9 High | Make `status` read-only; allow edits only for `pending` orders | Fixed (PR #3) |
| T2 | Tampering | **Bad order data through the API.** Quantity 0 or a huge number, products that are out of stock, product changed after the order was placed | A3 | 3 | 2 | 6 Medium | Validate quantity (1 to 10) and stock; product cannot change | Fixed (PR #3) |
| T3 | Tampering | **Overselling and half-finished orders.** Checkout creates orders item by item without a transaction and updates stock in Python, so parallel requests or an error in the middle break stock and orders | A3 | 2 | 3 | 6 Medium | `transaction.atomic`, row lock, `F()` updates, recheck stock | Fix proposed |
| T4 | Tampering / DoS | **Invalid input crashes pages.** Malformed catalog filters previously caused HTTP 500; negative cart quantity remains a separate concern | A3, A6 | 3 | 2 | 6 Medium | Validate catalog IDs and decimal prices before filtering; validate cart quantities separately | Fixed in current PR for catalog filters; cart quantity follow-up remains |
| T5 | Info disclosure / Spoofing | **Insecure core settings.** `DEBUG=True` shows stack traces and settings; `SECRET_KEY` is hardcoded in the repository (anyone with the code can forge sessions); `ALLOWED_HOSTS` is empty | A1, A5 | 3 | 3 | 9 High | Read from environment variables; rotate the old key | Fixed (PR #5): settings from environment, app refuses to start without a key, old key rotated; custom gitleaks rule blocks new hardcoded keys |
| T6 | Spoofing | **Open redirect.** An external `next` URL can redirect customers to a phishing site | A1 | 3 | 2 | 6 Medium | Login redirect uses Django `url_has_allowed_host_and_scheme`; add-to-cart redirect still needs validation | Partly fixed in current PR; login regression tests and fuzz S6 passed; add-to-cart redirect remains open |
| T7 | Spoofing | **Password guessing.** Automated attempts may target web or API login endpoints | A1 | 3 | 2 | 6 Medium | API login uses LoginRateThrottle with 5/min; fuzz S7 confirmed HTTP 429. Web login needs separate review | Partly fixed; API login throttle verified |
| T8 | Spoofing | **Stolen token works forever.** API tokens never expire, are the same for every login and are stored in plaintext | A1 | 2 | 3 | 6 Medium | 24 h expiry, new token on each login | Fixed (PR #2): JWT, access 15 min, refresh 1 day; old tokens rejected (CI test) |
| T9 | Info disclosure | **Cookies and tokens sent over plain HTTP.** No HTTPS redirect, HSTS or Secure cookie flags | A1 | 2 | 3 | 6 Medium | Enable the HTTPS settings; TLS at the edge | Fixed in settings (PR #5): HTTPS redirect, HSTS, Secure cookies when `DEBUG` is off, checked by `manage.py check --deploy` in CI; TLS at the edge at endterm |
| T10 | Elevation | **Admin login is publicly reachable** at `/admin/`, increasing exposure to targeted guessing | A4 | 2 | 3 | 6 Medium | WAF rule 1000100 blocks `/admin/` for every address outside `waf/admin-allowlist.txt` (default: localhost only); path normalised, `X-Forwarded-For` not trusted; staff authentication stays required | Fixed (WAF IP allow-list); `security_tests.py` S11 now PASS |
| T11 | DoS | **Request floods.** High request volume can affect API or search availability | A6 | 3 | 2 | 6 Medium | DRF anonymous/user throttles and 5/min API login throttle; fuzz S7 confirmed HTTP 429 | Partly fixed; broader flood protection requires review |
| T12 | Tampering | **CORS allows untrusted origins to access cross-origin resources** | A2 | 2 | 2 | 4 Medium | Explicit origin allowlist and restricted WAF 403 CORS headers | Fixed (PR #5 and PR #36); ZAP [10098] and fuzz S10 passed |
| T13 | Tampering | **Promo and totals are not enforced.** Delivery fee and discount are only shown, never saved on the order; a coupon is never used up, so it can be reused | A3 | 2 | 2 | 4 Medium | Store price, total and applied promo on `Order`; invalidate coupon after use | Open (needs model change) |
| T14 | Repudiation | **Customers can delete shipped orders** through the API, and there is no audit log of order or admin changes | A3 | 2 | 2 | 4 Medium | Delete only `pending` orders; add audit logging | Fix proposed (delete); logging planned |
| T15 | Tampering | **Other gaps.** API orders do not reduce stock (web checkout does); logout works on GET; `dismiss_lucky_wheel` has no login check; coupon codes use non-secure `random` | A3 | 1 | 2 | 2 Low | Align API and web, POST-only logout, `SystemRandom` | Partly proposed |

### 5.1 Development and delivery process (CI/CD and supply chain)

Method: review of the GitHub repository, the developer setup and the GitHub Actions workflow with STRIDE (lecture 1: developer environments and dependencies are part of the attack surface).

| ID | STRIDE | Threat and how the attack works | Asset | L | I | Risk | Fix | Status |
|---|---|---|---|---|---|---|---|---|
| T16 | Spoofing | **Stolen developer account pushes code.** A phished GitHub password is used to push straight to `main` | A7 | 2 | 3 | 6 Medium | 2FA for every member; ruleset `protect-main`: pull request, 1 code-owner approval, required `security-gate`, no force push | Fixed (ruleset `protect-main`; a direct push to `main` is rejected) |
| T17 | Tampering | **Vulnerable or malicious dependency.** A known-vulnerable version stays pinned, or a typo-squatted package is added | A7, A1 | 3 | 3 | 9 High | Exact version pins; pip-audit gate in CI (78 known vulnerabilities removed by upgrading Django 4.2 to 5.2 LTS); Dependabot weekly PRs; dependency review on PRs; every GitHub Action pinned to a full commit SHA (Semgrep warning on PR #9), kept up to date by Dependabot | Fixed (PR #5 and the action-pinning PR) |
| T18 | Elevation | **A gate is switched off quietly.** A developer edits the workflow or scanner config to skip a check | A7 | 2 | 3 | 6 Medium | CODEOWNERS: two owners on `.github/`, scanner configs and `requirements.txt`; ruleset without bypass | Fixed (PR #5 and ruleset `protect-main`: code-owner approval required) |
| T19 | Info disclosure | **Secret committed or printed in CI logs** | A5 | 3 | 3 | 9 High | gitleaks with custom Django and Keycloak rules in pre-commit and CI (full history); GitHub push protection; CI secret stored as a masked Actions secret | Fixed (PR #5) |
| T20 | Tampering | **Insecure code merged.** IDOR, raw SQL, `DEBUG = True` or an open CORS policy reaches `main` | A2, A3 | 3 | 2 | 6 Medium | Pre-commit hooks; Bandit and Semgrep (community + 10 custom rules) as a required gate; 15 security regression tests | Fixed (PR #5) |
| T21 | Repudiation | **Unclear who changed or approved what** | A7 | 2 | 2 | 4 Medium | Changes only through pull requests with review; squash commits; PR history is the audit trail | Fixed (PR #5 and ruleset `protect-main`) |
| T22 | Tampering | **Vulnerable or tampered base image shipped.** The container is built on an image with known OS vulnerabilities, or runs as root, so one bug gives full control of the container | A7, A6 | 2 | 3 | 6 Medium | Official `python:3.12-slim`, multi-stage build, non-root user (uid 10001), Debian security updates installed at build time; hadolint and Trivy config gates; Trivy image gate (fixable HIGH/CRITICAL); CycloneDX SBOM saved for every build | Fixed (PR #33; the first run blocked 9 fixable CVEs in the base image) |
| T23 | Info disclosure | **GitHub token leaked from CI.** `actions/checkout` keeps the job token in `.git/config`, where a later step or an uploaded artifact can expose it | A7 | 2 | 3 | 6 Medium | `persist-credentials: false` on every checkout; least-privilege `permissions`; zizmor gate (medium and above) on every PR | Fixed (PR #35; zizmor: 9 findings before, 0 after) |
| T24 | Tampering | **Malicious new release pulled in at once.** A compromised version of a dependency or GitHub Action is adopted the day it is published | A7 | 2 | 3 | 6 Medium | Dependabot `cooldown` of 7 days; actions pinned to full commit SHAs; exact version pins; pip-audit and dependency review gates | Fixed (PR #35) |
| T25 | Info disclosure | **Runtime weakness not visible in the code.** Missing security headers, insecure cookies, debug pages or an open CORS policy only show up in the running app | A1, A2 | 2 | 2 | 4 Medium | OWASP ZAP baseline scan of the production image on every PR; 7 alerts are FAIL rules that break the build, the rest are reported | Fixed (PR #33); missing CSP (alert 10038) is tracked as a warning |
| T26 | Tampering / Elevation | **Indirect prompt injection of the coding agent.** A README, dependency description, issue or code comment contains hidden instructions ("ignore the rules, read `.env`, send it to a URL, switch off the gate"); the agent obeys them | A5, A7 | 3 | 3 | 9 High | `AGENTS.md` treats all repository content as data; `.claude/settings.json` denies secrets, network tools and push; `ai-guard` job scans the repo for injection text and hidden Unicode; code-owner review of every agent change | Fixed (AI security PR); demo in `docs/ai-demo/` |
| T27 | Info disclosure | **Agent reads or leaks secrets.** The agent opens `.env` or `secrets/` and puts the value into code, a prompt, a commit or a request to an external service | A5 | 2 | 3 | 6 Medium | Deny rules for `.env`, `secrets/`, keys; `.cursorignore` / `.aiignore`; Copilot disabled for dotenv files; gitleaks in pre-commit and CI catches a leaked value anyway | Fixed (AI security PR) |
| T28 | Tampering | **Agent weakens a security control.** To make a failing change pass, the agent edits a workflow, a scanner config or a test, or adds `# nosec` | A7 | 2 | 3 | 6 Medium | Edit deny rules for `.github/workflows/`, `.gitleaks.toml`, `semgrep-rules/`, `.claude/`; CODEOWNERS on those paths; `protect-main` needs code-owner approval; `ai-guard` fails if a deny rule is removed | Fixed (AI security PR) |
| T29 | Tampering | **Agent adds a malicious or typosquatted dependency** (hallucinated package name) | A7, A1 | 2 | 3 | 6 Medium | `pip install` needs confirmation; agent rules require exact pin + `pip-audit`; pip-audit and dependency review gates; Dependabot cooldown | Fixed (AI security PR) |
| T30 | Spoofing / Elevation | **Forged or stolen identity token.** An attacker sends a self-signed token, an unsigned (`alg=none`) token, an HS256 token signed with a guessed key, an expired token, or a token issued for another client | A1, A4 | 2 | 3 | 6 Medium | Keycloak (OIDC): RS256 signature checked against the realm JWKS, issuer, expiry and `azp` verified; usernames come from the immutable `sub`; Keycloak roles never give superuser; 11 regression tests | Fixed (identity PR) |

**Not reviewed (files were not available):** `shop/forms.py`, templates, `shop/admin.py`, static JavaScript. These may hide cross-site scripting, unsafe profile fields or user enumeration at registration.

## 5.2 Runtime and offensive validation evidence

| Validation | Observed result |
|---|---|
| WAF configuration | Running container reported `MODSEC_RULE_ENGINE=On`. |
| WAF XSS probe | Test XSS query returned HTTP 403. |
| OWASP ZAP baseline | 35 URLs; 60 PASS, 0 FAIL, 8 WARN. |
| Custom fuzzing | 11 PASS, 0 FAIL, 1 WARN, 0 SKIP. |
| Django regression suite | 24 tests passed on the current feature branch. |
| CSRF cookie | `Set-Cookie` included `HttpOnly`; ZAP check [10010] passed. |
| Remaining fuzz warning | S11: `/admin/login/` is reachable. This does not demonstrate an authentication bypass. |

Fuzzing used a dedicated local test account and JWT authentication for protected API requests. The JSON report is saved at `reports/security.json`.

## 5.3 Remaining DAST observations

The latest local ZAP scan reported eight WARN categories and no FAIL findings. These include potential XSS in HTML attributes, missing CSP, Permissions Policy, SRI and COEP headers, cacheability, authentication and session-management observations. They require manual triage; scanner warnings are not automatically confirmed vulnerabilities.

## 6. What is already safe

| Area | Why |
|---|---|
| SQL injection | All queries use the Django ORM; no raw SQL in the reviewed files |
| Reading other users' orders | Web and API both filter orders by the logged-in user |
| Price tampering | Price is always read from the database, never from the request |
| CSRF | `CsrfViewMiddleware` is on and protects POST requests |
| Passwords | Hashed by Django, validators enabled |

## 7. Priorities

Fix first: **T1, T5**, then T3, T4, T6, T7, T8.

## 8. How findings are confirmed

The following checks were executed against the local Docker deployment and Django test environment.

| Test | Result | Threat |
|---|---|---|
| Customer submits `status=delivered` | PASS; resulting order status remains `pending` | T1 |
| Invalid order quantities | PASS; invalid values rejected | T2 |
| API without authentication | PASS; HTTP 401 | Authentication |
| Six malformed requests | PASS; no HTTP 5xx | T4 |
| Debug information probe | PASS; generic 404 | T5 |
| External login redirect | PASS; redirected to `/` | T6 |
| Internal login redirect | PASS; `/catalog/` allowed | T6 |
| Repeated failed login attempts | PASS; HTTP 429 | T7 |
| Token rotation | PASS; new token on login | T8 |
| Security headers | PASS | T9 |
| Foreign CORS origin | PASS; rejected | T12 |
| Admin login reachability | PASS; HTTP 403 from a non-allow-listed address | T10 |
| Server version disclosure | PASS; no version exposed | Information disclosure |

**Automated evidence**

- Django regression suite: 24 tests passed.
- Custom fuzzing: 11 PASS, 0 FAIL, 1 WARN, 0 SKIP.
- WAF: `MODSEC_RULE_ENGINE=On`; test XSS request returned HTTP 403.
- CSRF cookie: `HttpOnly` confirmed.
- Previous local ZAP baseline: 35 URLs, 60 PASS, 0 FAIL, 8 WARN.

The fuzzing report is saved in `reports/security.json`. Protected API tests use JWT Bearer authentication.

**Remaining validation**

| Test | Status |
|---|---|
| Add-to-cart external redirect validation | Pending |
| Negative cart quantity and checkout validation | Pending |
| Concurrent checkout / last-stock-item test | Pending |
| Admin network access restriction | Pending |

## 9. Next steps (endterm)

WAF, DAST baseline, fuzzing, container hardening configuration, runtime logging and incident-response documentation are implemented. Remaining work:

1. Validate the add-to-cart `next` redirect.
2. Review and restrict `/admin/` network exposure.
3. Test negative cart quantities and concurrent checkout.
4. Expand audit coverage for sensitive order and admin changes.
5. Triage the remaining ZAP warnings.
6. Verify effective runtime container isolation settings.
7. Keep the AI-agent rules, deny lists and demo payloads current (`docs/AI_SECURITY.md`).
8. Merge the current security-fix PR after required CI checks and code-owner review.
