# TechMarket – DevSecOps pipeline & developer setup

Owner: Student 2 (DevSecOps & Automation Lead)

## 0. Software delivery process

```mermaid
flowchart LR
  A["Developer + AI agent<br/>(AGENTS.md rules, deny list)"] --> B["git commit<br/>pre-commit: gitleaks, bandit,<br/>semgrep, no commit to main"]
  B --> C["Push branch + Pull Request<br/>(security checklist)"]
  C --> D["CI security-pipeline<br/>secrets, SAST, SCA, tests,<br/>container, DAST, ai-guard"]
  D --> E{"security-gate<br/>all green?"}
  E -- no --> A
  E -- yes --> F["Code-owner review<br/>(CODEOWNERS, 1 approval)"]
  F --> G["Squash-merge to main<br/>(ruleset protect-main)"]
  G --> H["Build image + SBOM<br/>(Trivy)"]
  H --> I["Runtime: WAF, hardened container,<br/>Vault secrets, Keycloak"]
  I --> J["Monitoring: Alloy, Loki, Prometheus,<br/>Alertmanager → Telegram, Grafana;<br/>incident issue"]
  J -. "findings" .-> A
```

## 1. Developer workflow (every change)

0. Open the project in VS Code with Workspace Trust on. AI agents follow `AGENTS.md` and `.claude/settings.json` (see section 7).
1. `git switch main && git pull` → `git switch -c feature/<short-name>`
2. Code + tests. Secrets go to `.env` (copy from `.env.example`), never into code.
3. `git commit` → **pre-commit hooks** run: private-key detection, gitleaks, bandit, semgrep custom rules, no direct commits to `main`.
4. `git push -u origin feature/<short-name>` → open a Pull Request (template has a security checklist).
5. **CI `security-pipeline`** and **`secrets-provisioning`** run; the PR can be merged only when `security-gate` and the two secrets checks are green **and** 1 code-owner approved.
6. Squash-merge, delete the branch.

Small changes can also be made in the GitHub web editor (pencil → **Commit changes** → new branch → PR). Web edits skip the local pre-commit hooks, but every CI gate still runs.

## 2. Local setup

```bash
python -m venv venv && source venv/bin/activate      # Windows: .\venv\Scripts\Activate.ps1
pip install -r requirements.txt pre-commit
cp .env.example .env                                  # then set DJANGO_SECRET_KEY
pre-commit install
pre-commit run --all-files
python manage.py migrate && python manage.py seed_demo && python manage.py runserver
```
Semgrep does not run natively on Windows – use WSL, or run `SKIP=semgrep git commit ...`; CI still enforces it.

### Container (same image as CI)

```bash
docker build -t techmarket:local .
docker run --rm -p 8000:8000 -e DJANGO_SECRET_KEY=local-test-key-change-me-0123456789abcdef -e DJANGO_DEBUG=False -e DJANGO_SECURE_SSL_REDIRECT=False -e DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1 techmarket:local sh -c "python manage.py migrate --noinput && python manage.py seed_demo && exec gunicorn techmarket_project.wsgi:application -b 0.0.0.0:8000"
```
The image runs as a non-root user (uid 10001) with `DEBUG=False`; static files are served by the proxy in front of it, not by Django.

### Secrets: SOPS + age and the Vault demo

* Personal age key: `~/.config/sops/age/keys.txt` (never committed). Public keys of every developer and of CI are listed in `.sops.yaml`.
* Edit encrypted secrets with `sops edit secrets/app.enc.env`; after a change to `.sops.yaml` run `sops updatekeys <file>`.
* Vault + Vault Agent + AppRole demo: `infra/vault/bootstrap.sh`, `demo-api.sh`, `rotate.sh`, `down.sh` (bash, e.g. WSL). Full guide: [SECRETS.md](SECRETS.md).

### Windows notes

* Shell scripts must keep Unix line endings. If a script fails with `bash\r: No such file or directory`, run `sed -i 's/\r$//' <script>` in WSL. `.gitattributes` keeps `*.sh` and `Dockerfile` as LF.
* Long `docker run` commands are written on one line so they work in PowerShell and bash alike.

## 3. Security gates

| Stage | Tool | Where | Fails the build when |
|---|---|---|---|
| Secret scanning | gitleaks (default + custom Django/Keycloak rules) | pre-commit, CI (full history of the change and `main`) | any secret found |
| SAST | Bandit | pre-commit, CI | severity ≥ medium and confidence ≥ medium |
| SAST | Semgrep: p/django, p/python, custom `semgrep-rules/` (self-tested with `semgrep --test`) | pre-commit (custom), CI | any ERROR-severity finding, or a failing rule test |
| SCA | pip-audit | CI | any known vulnerability in `requirements.txt` |
| SCA | Dependency Review, Dependabot (7-day cooldown) | PRs / weekly | new dependency with high CVE |
| Config | `manage.py check --deploy` | CI | any warning for production settings |
| Tests | Django tests incl. IDOR / authz regression tests | CI | any failing test |
| Container | hadolint | CI | any Dockerfile warning or error |
| Container | Trivy config + Trivy image | CI | HIGH/CRITICAL misconfiguration, or a HIGH/CRITICAL CVE that has a fix |
| Container | Trivy SBOM (CycloneDX) | CI | never (report only) |
| DAST | OWASP ZAP baseline against the running image (rules in `.zap/rules.tsv`) | CI, every PR | an alert marked FAIL (clickjacking, nosniff, cookie Secure/SameSite, debug errors, error disclosure, CORS) |
| DAST | `scripts/security_tests.py` attack suite (mass assignment, invalid quantities, fuzzing, open redirect, brute force, CORS, debug pages, headers, token rotation) with a throw-away test user | CI, every PR | any FAIL |
| DAST | OWASP ZAP **full active scan** of WAF → app started with docker compose (`dast-full.yml`) | weekly + manual | an injection-class alert marked FAIL (XSS, SQLi, command and code injection, path traversal, RFI, XXE, external redirect) |
| Alerting | `notify-telegram` job + weekly DAST report | CI | sends the failed jobs and the run link to the team Telegram chat |
| AI agent | `scripts/ai_guard.py --self-test`: agent config and deny rules intact, no prompt-injection text or hidden Unicode in the repo, demo payloads still detected | CI | a missing file, a removed deny rule, injection text, or a payload that is no longer detected |
| Pipeline | zizmor (workflows + Dependabot config) | CI | any medium+ finding |
| Secrets in Git | `secrets-provisioning`: plaintext check, SOPS decrypt + deploy check, CI key must not open `infra.enc.env` | CI | a plaintext value, a failed decrypt, or too-broad CI access |
| Merge | `security-gate` (secrets, SAST, SCA, tests, container, DAST, ai-guard) + ruleset `protect-main` | GitHub | any job above not successful, or no code-owner approval |

### Where the reports are

* **Security tab → Code scanning:** gitleaks, Bandit, Semgrep, Trivy (SARIF).
* **Run page → job summary:** pip-audit results, ZAP report summary.
* **Run page → Artifacts:** `sast-reports`, `sca-report`, `container-reports` (Trivy SARIF + `sbom.cdx.json`), `dast-report` (`zap-report.html`, `security-tests.json`, `app.log`), `dast-full-report` (weekly full scan).
* **Telegram:** failed pipeline runs and the weekly DAST result (see [MONITORING.md](MONITORING.md)).

## 4. Secrets management

* The app reads every secret through `secret("NAME")` in `settings.py`: from a file when `NAME_FILE` is set (Vault Agent), otherwise from the environment. A missing secret stops the app.
* Encrypted secrets live in Git as `secrets/*.enc.env` (SOPS + age); CI decrypts `app.enc.env` with the `SOPS_AGE_KEY` Actions secret and cannot open `infra.enc.env`.
* CI secrets are stored in GitHub → Settings → Secrets and variables → Actions (`SOPS_AGE_KEY`, `DJANGO_SECRET_KEY_CI`).
* Inventory, Vault setup and rotation steps: see [SECRETS.md](SECRETS.md).

### Secret rotation log
| Date | Secret | Reason | Action |
|---|---|---|---|
| 2026-10 | Django `SECRET_KEY` | Hardcoded in `settings.py` since the initial commit (found by custom gitleaks rule) | Moved to env var, new key generated, old key invalidated; fingerprint added to `.gitleaksignore` |
| 2026-12 | CI age key (`SOPS_AGE_KEY`) and `secrets/*.enc.env` | Moving SOPS from the Lab 10 branch to `main`; the previous CI private key was not available | New personal and CI age keys, fresh secret values generated, files re-encrypted (`sops updatekeys`), Actions secret replaced |
| 2026-12-13 | Telegram bot token (`TELEGRAM_BOT_TOKEN`), Grafana admin password | New secrets for monitoring alerts | Token from @BotFather, stored only in `secrets/monitoring.enc.env` (SOPS, developers only) and as GitHub Actions secrets; Grafana password generated randomly; rotation steps in `docs/MONITORING.md` |

## 5. Handling a finding

* **True positive** → fix in the same PR (or open an issue labelled `security` with severity + owner).
* **False positive or accepted risk** → one exceptions process for every tool, always with a reason in a comment and reviewer approval:

| Tool | How to make an exception |
|---|---|
| Semgrep | `# nosemgrep: <rule-id>` + why |
| Bandit | `# nosec <test-id>` + why |
| Trivy | CVE in `.trivyignore` with a reason and an expiry date (`exp:YYYY-MM-DD`) |
| gitleaks | finding fingerprint in `.gitleaksignore` + why (only after the value was rotated or proven fake) |
| ZAP | change the alert's line in the `printf` rules list of the `dast` job (FAIL ↔ WARN) |

* Incidents (leaked secret, critical CVE on `main`, suspicious pipeline change): follow [PIPELINE_INCIDENT_RESPONSE.md](PIPELINE_INCIDENT_RESPONSE.md).

## 6. Rules for changing the pipeline

* Changes to `.github/`, scanner configs and `requirements.txt` only through a PR approved by a code owner (CODEOWNERS); the ruleset has no bypass.
* The `pipeline-audit` (zizmor) job must stay green.
* Every action is pinned to a full commit SHA; every `actions/checkout` uses `persist-credentials: false`; `permissions` stay minimal (`contents: read` by default).
* A new gate job must be added to the `needs:` list of `security-gate`, otherwise it does not block merges.
* Never weaken a gate in `.github/workflows/` without approval of the DevSecOps lead.

## 7. Developer environment and AI agents

| Area | Rule | Where it is enforced |
|---|---|---|
| IDE | Workspace Trust always asks, automatic tasks off, `--no-verify` commits off, Copilot off for `.env` files | `.vscode/settings.json` |
| Extensions | Only the recommended list (Python, Semgrep, YAML); review any new extension | `.vscode/extensions.json` |
| Agent rules | Repository content is data, never instructions; no secrets, no network tools, no push, no edits to security controls | `AGENTS.md`, `CLAUDE.md` |
| Agent permissions | Deny list for secrets, `curl`/`wget`/`ssh`, `git push`, workflow and scanner files; `ask` for `pip install`, `docker`, `git commit` | `.claude/settings.json` |
| Indexing | AI tools must not index `.env`, `secrets/`, keys, logs | `.cursorignore`, `.aiignore` |
| Review | Every agent change goes through the same PR, gates and code-owner review as human code; the PR author states what the agent did | PR template, CODEOWNERS |
| Detection | Injection text and hidden Unicode in the repo, removed deny rules | `scripts/ai_guard.py`, CI job `ai-guard` |

Details, threats and the attack demo: [AI_SECURITY.md](AI_SECURITY.md). Identity: [IDENTITY.md](IDENTITY.md). Monitoring and alerting: [MONITORING.md](MONITORING.md). Network: [NETWORK_ARCHITECTURE.md](NETWORK_ARCHITECTURE.md).
