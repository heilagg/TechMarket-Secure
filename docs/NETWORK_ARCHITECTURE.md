# TechMarket: Network Architecture

Owners: Student 3 (runtime, WAF) and Student 2 (pipeline, monitoring). Complements the logical
architecture in [THREAT_MODEL.md](THREAT_MODEL.md) with network zones, allowed flows and exposure.

Principle: **default deny**. A component can reach only what is listed in the flow matrix (section 4).
Isolation is enforced by Docker networks (local / course deployment) and by the host firewall (production).

## 1. Network diagram

```mermaid
flowchart LR
  subgraph Z0["Z0 Internet (untrusted)"]
    U["Customers / API clients"]
    X["Attacker"]
    TG["api.telegram.org"]
  end

  subgraph HOST["Docker host"]
    subgraph Z1["Z1 Edge - network: edge"]
      WAF["waf :8080<br/>Nginx + ModSecurity CRS<br/>published 8084 (prod: 443)"]
      BB["blackbox"]
    end
    subgraph Z2["Z2 Application - network: internal (no internet)"]
      WEB["web :8000<br/>Django + gunicorn<br/>non-root, read-only"]
      DB[("SQLite volume db_data")]
    end
    subgraph Z3["Z3 Monitoring - network: monitoring"]
      ALLOY["alloy"]
      LOKI["loki :3100"]
      PROM["prometheus :9090"]
      AM["alertmanager :9093"]
      GRAF["grafana :3000"]
    end
    subgraph Z4["Z4 Identity - network: backend (infra/)"]
      KC["keycloak :8080<br/>127.0.0.1 only"]
      PG[("postgres")]
    end
    SOCK[["/var/run/docker.sock"]]
    ADMIN["Admin on the host<br/>(localhost UIs, SSH)"]
  end

  subgraph Z5["Z5 CI/CD (ephemeral GitHub runners)"]
    GHA["GitHub Actions<br/>SAST, SCA, DAST, Trivy"]
  end

  U -- "HTTP(S)" --> WAF
  X -- "HTTP(S)" --> WAF
  WAF -- "HTTP 8000" --> WEB
  WEB --> DB
  BB -- "HTTP probe" --> WAF
  PROM -- "scrape 9115" --> BB
  ALLOY -. "read logs (ro)" .-> SOCK
  ALLOY -- "push 3100" --> LOKI
  LOKI -- "alerts 9093" --> AM
  PROM -- "alerts 9093" --> AM
  GRAF -- "query" --> LOKI
  GRAF -- "query" --> PROM
  AM -- "HTTPS 443" --> TG
  GHA -- "HTTPS 443" --> TG
  KC --> PG
  ADMIN -- "127.0.0.1:3000/9090/9093/8080" --> GRAF
```

## 2. Zones and trust levels

| Zone | Docker network | Members | Trust | Internet egress |
|---|---|---|---|---|
| Z0 Internet | - | customers, attackers, external APIs | untrusted | - |
| Z1 Edge (DMZ) | `edge` | `waf`, `blackbox` (and ZAP in `--profile dast`) | semi-trusted: receives all untrusted input | allowed (Docker default); not required |
| Z2 Application | `internal` (`internal: true`) | `web`, `waf` (second leg), `db_data` volume | trusted | **none** - no route to the internet |
| Z3 Monitoring | `monitoring` | `loki`, `alloy`, `prometheus`, `blackbox`, `alertmanager`, `grafana` | trusted, sensitive (sees all logs) | only Alertmanager needs it: `api.telegram.org:443` |
| Z4 Identity | `backend` (separate compose project in `infra/`) | `keycloak`, `postgres` | highly trusted | not required |
| Z5 CI/CD | GitHub-hosted runners | pipeline jobs, scanners, test containers | trusted for code, untrusted for fork PRs | registries, GitHub, Telegram |
| Management | host loopback | admin browser / SSH | trusted, MFA on GitHub | - |

Only two components sit in two zones on purpose: `waf` (edge + internal: the single entry to the app)
and `blackbox` (edge + monitoring: probes the shop exactly like a customer). Nothing from Z3 joins Z2.

## 3. Exposed ports

| Port on host | Service | Bound to | Who should reach it |
|---|---|---|---|
| 8084 (prod: 443, 80 → 301) | `waf` | all interfaces | everyone - the **only** public port |
| 3000 | `grafana` | 127.0.0.1 | admins via SSH tunnel |
| 9090 | `prometheus` | 127.0.0.1 | admins via SSH tunnel |
| 9093 | `alertmanager` | 127.0.0.1 | admins via SSH tunnel |
| 8080 | `keycloak` (infra) | 127.0.0.1 | admins; public login path must go through the WAF when OIDC is enabled |
| 8000 | `web` | not published (`expose` only) | only `waf` |
| 3100 / 12345 / 9115 | loki / alloy / blackbox | not published | only inside `monitoring` |

Remote admin access: `ssh -L 3000:127.0.0.1:3000 user@server` instead of opening the port.

## 4. Flow matrix (everything else is denied)

| # | Source | Destination | Port / proto | Purpose | Auth / protection |
|---|---|---|---|---|---|
| F1 | Internet | waf | 8084 → 8080 HTTP (prod 443 HTTPS) | shop and API | WAF CRS PL1, rate limits, TLS in prod |
| F2 | waf | web | 8000 HTTP | proxied requests | only path to the app; `X-Forwarded-For` trusted only from here |
| F3 | web | SQLite volume | file | data | volume mounted only into `web` |
| F4 | blackbox | waf | 8080 HTTP | synthetic availability + auth checks | read-only GETs |
| F5 | prometheus | blackbox, loki, alertmanager, alloy | 9115, 3100, 9093, 12345 HTTP | metrics scraping | monitoring network only |
| F6 | alloy | Docker socket | unix socket (read-only mount) | read container logs | accepted risk, see MONITORING.md section 6 |
| F7 | alloy | loki | 3100 HTTP | log push | monitoring network only |
| F8 | loki, prometheus | alertmanager | 9093 HTTP | alerts | monitoring network only |
| F9 | alertmanager | api.telegram.org | 443 HTTPS | notifications | bot token from Docker secret |
| F10 | grafana | loki, prometheus, alertmanager | 3100, 9090, 9093 HTTP | dashboards | Grafana login, no anonymous access |
| F11 | admin | grafana, prometheus, alertmanager, keycloak | loopback | operations | SSH tunnel + app login |
| F12 | keycloak | postgres | 5432 | identity storage | `backend` network, password from SOPS |
| F13 | GitHub runner | GitHub, registries, Telegram | 443 HTTPS | build, scan, notify | pinned actions by SHA, `permissions: contents: read`, secrets masked |
| F14 | GitHub runner (DAST) | app in the same runner | localhost:8000 / :8084 | ZAP + attack tests | ephemeral app with random keys, never production |

Denied on purpose (examples): `web` → Internet (SSRF / data exfiltration has no route), Internet → `web:8000`
(WAF bypass), Internet → monitoring UIs, `monitoring` → `internal`, CI → production (no deploy keys).

## 5. Host firewall (production server)

Docker writes its own iptables rules for published ports and **bypasses ufw**. Therefore: publish only the
WAF port, bind everything else to `127.0.0.1` (done in compose), and add extra filtering in the `DOCKER-USER` chain if needed.

```bash
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw allow from <admin-ip>/32 to any port 22 proto tcp   # SSH: keys only, PasswordAuthentication no
sudo ufw allow 443/tcp
sudo ufw allow 80/tcp                                       # only to redirect to 443
sudo ufw enable
sudo ss -tlnp      # verify: only 22, 80, 443 on 0.0.0.0; 3000/9090/9093/8080 on 127.0.0.1
```

## 6. Encryption in transit

| Link | Now (course / local) | Production |
|---|---|---|
| Client → WAF | HTTP on 8084 | HTTPS 443 at the WAF (Let's Encrypt), HSTS, `DJANGO_HTTPS=true` |
| WAF → web, monitoring links | HTTP on isolated Docker bridge networks | same; acceptable because the networks are host-local and isolated (optional mTLS) |
| Alertmanager / CI → Telegram | HTTPS | HTTPS |
| Keycloak | `start-dev`, HTTP on localhost | `start` with TLS, behind the WAF / reverse proxy |

## 7. How the network controls map to threats

| Threat (THREAT_MODEL.md) | Network control |
|---|---|
| TB1: Internet → server, all input untrusted | single entry point through the WAF (F1), app not published |
| TB2: app → database | volume only in `web`, no DB port at all |
| T10: `/admin/` publicly reachable | `AdminPanelProbe` alert; planned WAF rule: allow `/admin/` only from the admin IP / VPN |
| SSRF / exfiltration from a compromised app | `internal: true` network: `web` has no internet route |
| Brute force / flooding | rate limits in app + WAF, alerts `BruteForceLogin`, `RateLimitTriggered` |
| Compromised monitoring | no published ports, read-only containers, no access to `internal`; accepted risk: Docker socket |
| Secret leakage through CI | fork PRs get no secrets, notifications pass values through env only |

## 8. Open items

1. **Keycloak integration:** when the app starts using OIDC, `web` must reach Keycloak's token endpoint. Add a dedicated
   internal network `identity` shared only by `web` and `keycloak`; the browser-facing login URL goes through the WAF.
2. TLS on the WAF for the production profile; switch `DJANGO_HTTPS=true`.
3. Restrict `/admin/` by source IP at the WAF (T10).
4. Egress filtering for Alertmanager (allow only `api.telegram.org`) via an egress proxy or `DOCKER-USER` rules.
5. Replace the Docker socket mount for Alloy with a read-only socket proxy.
6. `.env.example` uses origin `http://localhost:8081`, but the WAF is published on `8084`: align them.

## 9. Evidence (local run, 2026-12-13)

| Check | Command | Result |
|---|---|---|
| Three isolated networks | `docker network ls` | `techmarket-secure_edge`, `_internal`, `_monitoring` |
| App has no internet egress | `docker compose exec web python -c "...urlopen('https://example.com')"` | `URLError: [Errno -3] Temporary failure in name resolution` |
| Only the WAF is public | `docker compose ps` | `waf 0.0.0.0:8084`; grafana, prometheus, alertmanager on `127.0.0.1`; web, loki, blackbox, alloy not published |
