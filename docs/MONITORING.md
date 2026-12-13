# Monitoring, Observability and Alerting (Telegram)

Owner: Student 2 (DevSecOps & Automation). Detection logic is shared with `scripts/log_alerts.py` (Student 3).

## 1. Architecture

```mermaid
flowchart LR
  subgraph app["TechMarket runtime (docker-compose.yml)"]
    W["waf<br/>ModSecurity + CRS"] --> A["web<br/>Django + gunicorn"]
  end
  subgraph mon["Monitoring (docker-compose.monitoring.yml, network: monitoring)"]
    AL["Alloy<br/>log collector"] --> LK["Loki<br/>logs + ruler"]
    BB["Blackbox exporter"] --> PR["Prometheus<br/>metrics + rules"]
    LK -- "log-based alerts" --> AM["Alertmanager"]
    PR -- "availability alerts" --> AM
    GR["Grafana<br/>dashboards"] --> LK
    GR --> PR
  end
  A -. "JSON audit log (stdout)" .-> AL
  W -. "ModSecurity JSON audit log" .-> AL
  BB -- "HTTP probe like a customer" --> W
  AM -- "HTTPS 443" --> TG["Telegram group<br/>TechMarket Alerts"]
  GH["GitHub Actions<br/>security pipeline"] -- "on failure" --> TG
```

Two alert sources, one channel:

| Source | What it watches | Engine |
|---|---|---|
| Runtime security | audit log of the app, WAF audit log | Loki ruler (LogQL) → Alertmanager → Telegram |
| Runtime availability | shop reachable via WAF, auth still enforced, latency, monitoring health | Prometheus + Blackbox → Alertmanager → Telegram |
| Delivery pipeline | failed security gate, weekly DAST result | GitHub Actions → Telegram Bot API |

## 2. Alert catalogue

| Alert | Rule | Severity | Threat / playbook |
|---|---|---|---|
| `BruteForceLogin` | ≥ 5 `login_failed` from one IP in 1 min | high | brute force → INCIDENT_RESPONSE "Brute force" |
| `RateLimitTriggered` | ≥ 5 HTTP 429 from one IP in 1 min | medium | flooding / brute force |
| `AdminPanelProbe` | ≥ 3 anonymous `/admin*` requests from one IP in 1 min | medium | T10 admin exposure |
| `WafBlockingAttacker` | ≥ 3 WAF 403/406 from one IP in 1 min | high | active attack blocked by WAF |
| `WafRuleMatches` | ≥ 20 WAF rule matches from one IP in 5 min (also in DetectionOnly) | medium | scanner / attack |
| `ServerErrorBurst` | ≥ 10 HTTP 5xx in 5 min | medium | DoS, bug, exploitation attempt |
| `TechMarketDown` | blackbox probe of `http://waf:8080/` fails for 1 min | critical | availability |
| `AuthenticationNotEnforced` | anonymous `GET /api/orders/` does not return 401/403 for 1 min | critical | broken auth after a deployment (SEV1) |
| `TechMarketSlow` | probe takes > 2 s for 5 min | medium | DoS / resource exhaustion |
| `MonitoringComponentDown` | Loki, Alertmanager, Alloy or Blackbox not scraped for 2 min | high | we are blind |
| Pipeline failure | any security job fails (`notify-telegram` job) | — | PIPELINE_INCIDENT_RESPONSE |
| Weekly DAST | result of `dast-full-scan` workflow | — | review the ZAP report |

Rules live in `monitoring/loki/rules/fake/techmarket-security.yml` and `monitoring/prometheus/rules/availability.yml`.
Routing (grouping, repeat interval, inhibition) is in `monitoring/alertmanager/alertmanager.yml`.

## 3. Secrets

| Secret | Where it is stored | How it reaches the component |
|---|---|---|
| Telegram bot token (runtime) | `secrets/monitoring.enc.env` (SOPS + age, developers only) | `scripts/monitoring/prepare-secrets.sh` → `monitoring/secrets/telegram_bot_token` (git-ignored) → Docker secret → `bot_token_file` |
| Grafana admin password | same file | Docker secret → `GF_SECURITY_ADMIN_PASSWORD__FILE` |
| Telegram token + chat id (CI) | GitHub → Settings → Secrets → Actions: `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | job env, masked; not available to fork PRs |

The chat id is not a secret (it is useless without the token) and is kept in `alertmanager.yml`.
Rotation: `/revoke` the token in @BotFather, `sops edit secrets/monitoring.enc.env`, run `prepare-secrets.sh`, `docker compose ... restart alertmanager`, update the GitHub secret.

## 4. Run it

```bash
scripts/monitoring/prepare-secrets.sh
docker compose -f docker-compose.yml -f docker-compose.monitoring.yml up -d
docker compose -f docker-compose.yml -f docker-compose.monitoring.yml ps     # all running / healthy
```

| UI | URL (localhost only) |
|---|---|
| Grafana: "TechMarket Security" (audit log, logins, Keycloak events) and "TechMarket - Alerts & Availability" | http://localhost:3000 |
| Prometheus (targets, alerts) | http://localhost:9090/targets, /alerts |
| Alertmanager | http://localhost:9093 |

## 5. Prove it works (for the defence)

1. **Channel test:** `docker compose -f docker-compose.yml -f docker-compose.monitoring.yml exec alertmanager amtool alert add DemoAlert severity=high category=demo --annotation=summary="Manual test alert" --alertmanager.url=http://localhost:9093` → message in Telegram within ~10 s.
2. **Attack test:** `scripts/monitoring/simulate_attack.sh` → within 1–2 min `BruteForceLogin`, `RateLimitTriggered`, `AdminPanelProbe`, `WafRuleMatches` (or `WafBlockingAttacker` with `WAF_MODE=On`).
3. **Outage test:** `docker compose stop web` → `TechMarketDown` after ~1 min; `docker compose start web` → RESOLVED message.
4. **Pipeline test:** open a PR that breaks a gate (e.g. remove `X_FRAME_OPTIONS`) → `notify-telegram` posts the failed jobs and the run link.

## 6. Security of the monitoring stack itself

* Nothing is published outside the host; UIs bind to `127.0.0.1`. Grafana has sign-up and anonymous access disabled.
* Every container: read-only root filesystem, `cap_drop: ALL`, `no-new-privileges`, memory limits, log rotation.
* Logs never contain passwords, tokens, bodies or query strings (see `techmarket_project/middleware.py`), so shipping them to Loki does not leak secrets.
* **Accepted risk:** Alloy mounts `/var/run/docker.sock` (read-only mount, but the Docker API is still root-equivalent). Mitigations: Alloy has no published ports, is only on the `monitoring` network, read-only filesystem, no capabilities. Production step: put a read-only Docker socket proxy (only `CONTAINERS=1`, `POST=0`) between Alloy and the socket, or use the Docker Loki logging driver.
* Log retention is 7 days (Loki, Prometheus) to limit stored personal data (client IPs).
