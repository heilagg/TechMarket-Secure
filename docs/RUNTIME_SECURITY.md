# Runtime Security, Validation and Monitoring

Owner: Student 3 (Offensive Validation & Runtime Security)

## 1. How the pieces fit

```mermaid
flowchart LR
  I["Internet"] --> W["WAF: Nginx + ModSecurity + OWASP CRS"]
  W --> A["Django + DRF, gunicorn (non-root, read-only)"]
  A --> D[("SQLite volume")]
  A -. "JSON audit logs" .-> L["docker logs"]
  W -. "audit log" .-> L
  L --> M["log_alerts.py"]
  Z["ZAP + security_tests.py"] -. "attacks" .-> W
```

Only the WAF is published. The app runs on a network without internet access.

## 2. Container and infrastructure security

| Control | Where | Why |
|---|---|---|
| Non-root user (UID 10001, no shell) | `Dockerfile` | A compromised process has no admin rights |
| Multi-stage build, slim base image | `Dockerfile` | Fewer packages, no build tools |
| Read-only filesystem, `/tmp` tmpfs, one data volume | `docker-compose.yml` | Attacker cannot modify code or drop tools |
| `cap_drop: ALL`, `no-new-privileges` | `docker-compose.yml` | No Linux capabilities to abuse |
| CPU, memory and process limits | `docker-compose.yml` | One container cannot exhaust the host |
| `internal` network for the app | `docker-compose.yml` | App cannot call out to the internet or be reached directly |
| Healthcheck that proves authentication is enforced | `scripts/healthcheck.py` | A broken auth layer marks the container unhealthy |
| Log rotation (10 MB x 3) | `docker-compose.yml` | Logs cannot fill the disk |

## 3. Secrets management

Secrets are encrypted in the repository with SOPS + age and provisioned with Vault Agent as files (see `docs/SECRETS.md`). The text below describes the minimum fallback for local runs.

- No secret is stored in the image or in the repository. `DJANGO_SECRET_KEY` and other values come from environment variables loaded from `.env`, which is git-ignored (`.env.example` shows the names only).
- `settings_prod.py` refuses to start with a missing, short or `django-insecure` key, and without an explicit `ALLOWED_HOSTS`.
- The key that was committed earlier is compromised. Generate a new one: `python -c "import secrets; print(secrets.token_urlsafe(50))"`.
- Rotation: change the value in `.env` and restart. This signs everyone out, which is acceptable.
- Next step for real production: move the values into a secrets manager (for example Vault or Docker secrets). The code reads environment variables, so this needs no code change.

## 4. WAF

OWASP Core Rule Set at paranoia level 1 in front of the app (`waf` service).

Rollout:
1. `WAF_MODE=DetectionOnly`: requests are logged, nothing is blocked. (Only for tuning; the default is now `On`.)
2. Run normal use and the ZAP scan, read the audit log, note false positives.
3. Add exclusions only for proven false positives.
4. Set `WAF_MODE=On` to block. Re-run `security_tests.py` and ZAP.

Default mode is **`On`** (blocking). **Admin panel IP restriction (T10).** `waf/REQUEST-900-EXCLUSION-RULES-BEFORE-CRS.conf` blocks `/admin/` with HTTP 403 for every client whose address is not in `waf/admin-allowlist.txt` (rule id 1000100). The address is the TCP peer, `X-Forwarded-For` is not trusted, and the path is normalised so `//admin/`, `/ADMIN/` and `/%61dmin/` are blocked too. Default allow-list: `127.0.0.1` and `::1` (closed by default). In production put the office or VPN range there. On Docker Desktop your browser appears as the Docker gateway address; read it from `docker compose logs waf | grep /admin/`, add it to the file and run `docker compose restart waf`.

Check:

```bash
curl -s -o /dev/null -w "%{http_code}\n" http://localhost:8084/admin/login/   # 403 when your address is not allowed, 200 or 302 when it is
docker compose logs waf | grep 1000100                                       # the blocked attempts
```

Also recommended: a stricter rate limit on `/login/` and `/api/auth/login/` (the application already throttles them).
The image's variable names (`MODSEC_*`, `PARANOIA`, `BACKEND`) should be checked against the image documentation on first run.

## 5. Dynamic security analysis (DAST and fuzzing)

**Attack test suite**, `scripts/security_tests.py`: 12 checks that send real attacks (mass assignment, invalid and extreme quantities, malformed parameters as fuzz input, open redirect, brute force, CORS, debug pages, headers, token rotation). Standard library only.

```bash
python scripts/security_tests.py --base http://127.0.0.1:8000 \
  --user buyer_test --password '...' --phone-id 1 --report reports/security.json
```

Exit code 0 means no failures, 1 at least one FAIL, 2 the target was unreachable. Use a throw-away test account on a test instance.

**ZAP baseline scan**, passive scan and spider:

```bash
docker compose --profile dast run --rm zap        # through the WAF
./scripts/zap_baseline.sh http://host.docker.internal:8000   # directly at the app
```

Reports go to `reports/` (HTML and JSON).

**Pipeline use (for the CI owner):** start the app with test data, run `security_tests.py`, fail the job on exit code 1, upload `reports/` as an artifact. Example job (the ZAP baseline is already a CI job; this one adds the attack suite):

```yaml
dast:
  runs-on: ubuntu-latest
  env:
    CI_TEST_PASSWORD: ${{ secrets.CI_TEST_PASSWORD }}
  steps:
    - uses: actions/checkout@v4
    - uses: actions/setup-python@v5
      with: {python-version: "3.12"}
    - run: pip install -r requirements.txt
    - run: python manage.py migrate
    - run: python manage.py shell -c 'import os; from django.contrib.auth.models import User; User.objects.create_user("ci_user", password=os.environ["CI_TEST_PASSWORD"])'
    - run: nohup python manage.py runserver 127.0.0.1:8000 &
    - run: sleep 5 && python scripts/security_tests.py --user ci_user --password "$CI_TEST_PASSWORD" --report reports/security.json
    - uses: actions/upload-artifact@v4
      with: {name: security-report, path: reports/}
```

The test phone must exist in the CI database; adapt the setup step to the project's fixtures.

## 6. Monitoring and observability

**Audit log.** `AuditMiddleware` writes one JSON line per request to stdout, plus authentication events.

| Event | Fields |
|---|---|
| `http_request` | time, request_id, ip, method, path, status, user, ms |
| `login_ok`, `login_failed`, `logout` | time, user, ip |

Never logged: passwords, tokens, request bodies, query strings. Every response carries an `X-Request-ID` to follow a request through the WAF and the app.

**Alerts.** `scripts/log_alerts.py` reads the logs and raises alerts:

| Alert | Rule (defaults, per 60 s) | Severity |
|---|---|---|
| `brute_force` | 5 failed logins from one IP | HIGH |
| `rate_limited` | 5 throttled (429) requests from one IP | MEDIUM |
| `admin_probe` | 3 unauthenticated `/admin` requests from one IP | MEDIUM |
| `waf_blocks` | 3 WAF blocks (403) from one IP | HIGH |
| `error_burst` | 10 server errors (5xx) | MEDIUM |

```bash
docker compose logs --no-color web waf | python scripts/log_alerts.py
```

Exit code 1 when an alert fires, so it can run from cron or a scheduled workflow and open an incident issue.

### Dashboard (Grafana + Loki)

`monitoring/` runs Promtail (collects the `web` and `waf` container logs), Loki (stores 7 days) and Grafana with the provisioned dashboard **TechMarket Security**:

```bash
cp .env.example .env                      # set GRAFANA_ADMIN_PASSWORD, DJANGO_SECRET_KEY
docker compose up -d                      # app + WAF
cd monitoring && docker compose --env-file ../.env up -d
# http://localhost:3000  (admin / GRAFANA_ADMIN_PASSWORD)
```

Panels: requests, successful and failed logins, denied requests (401/403/429), 5xx errors, WAF blocks, requests per minute by status, security events per minute, top source IPs of failed logins, and the live audit log. Grafana listens on localhost only, anonymous access and sign-up are off, Loki is not published.

Accepted risk: Promtail mounts the Docker socket read-only to discover containers. Anyone who controls the Promtail container can read all container logs. It runs with `no-new-privileges`, has no published port and is on its own network. For a real production system, replace it with the Docker logging driver for Loki or a log agent on the host.

`scripts/log_alerts.py` stays as a scheduled check that exits with code 1 when an alert fires.

## 7. Incident management

See `docs/INCIDENT_RESPONSE.md` and the GitHub issue form `.github/ISSUE_TEMPLATE/incident.yml`.

## 8. First run checklist

1. `cp .env.example .env` and set a new `DJANGO_SECRET_KEY`.
2. `docker compose build && docker compose run --rm web python manage.py migrate`
3. `docker compose up -d`, then `docker compose ps` (both services healthy).
4. Create a test user and phone, run `security_tests.py` against `http://localhost:8080`.
5. `docker compose --profile dast run --rm zap`, read `reports/zap-report.html`.
6. Switch `WAF_MODE=On` after tuning, run steps 4 and 5 again.

## 9. Identity (Keycloak)

API requests can carry a Keycloak access token. See `docs/IDENTITY.md`. The application verifies signature, issuer, expiry and client, and writes `keycloak_login` and `keycloak_auth_rejected` events to the audit log, which appear on the dashboard.
