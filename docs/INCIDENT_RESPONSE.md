# Incident Response Plan

Owner: Student 3. Applies to the TechMarket service and its repository.

## 1. What counts as an incident

A security event that harms, or may harm, confidentiality, integrity or availability: a confirmed attack, leaked secret, unauthorised access to data or admin, tampered orders, or a long outage.
An alert from `scripts/log_alerts.py` is a signal to investigate. It becomes an incident when the investigation confirms real impact or a real attempt.

## 2. Severity

| Level | Meaning | Examples | Respond within |
|---|---|---|---|
| SEV1 | Data or money lost, or active attacker | secret key leaked, admin account taken over, order data tampered | immediately |
| SEV2 | Attack in progress, contained by controls | brute force reached the limiter, WAF blocking a scan | 4 hours |
| SEV3 | Suspicious but no impact | one-off probe, single 5xx | next working day |

## 3. Roles

| Role | Who | Responsibility |
|---|---|---|
| Incident lead | Bolegenova Ayaulym (@ayekaa06), Student 3 | triage, decisions, communication |
| Application owner | Amirzhan Malika (@heilagg), Student 1 | code fixes, accounts and tokens |
| Pipeline owner | Karatayeva Ayazhan (@sunriseparalellum), Student 2 | rebuild and redeploy, scanning results |

**Alerts:** monitoring alerts and failed pipeline runs arrive automatically in the Telegram group *TechMarket Alerts* (see `docs/MONITORING.md`); an alert there is the usual start of step 1 below.

**Contact channel:** open a GitHub issue with the form *Security incident* (label `incident`) and mention all three people with `@`. GitHub notifies them by e-mail and in the app. SEV1: the lead also calls the other two directly. **Escalation:** if the lead does not answer within 30 minutes, the application owner becomes lead; after another 30 minutes, the pipeline owner.

## 4. Process

1. **Detect.** An alert, a scan result or a report from a team member.
2. **Record.** Open a GitHub issue with the form *Security incident* (label `incident`). The issue is the log of the incident: times, evidence, decisions.
3. **Triage.** Set the severity, assign the lead, note affected assets (see threat model).
4. **Contain.** Stop the damage first: block the source IP at the WAF, disable the account, turn the WAF to blocking mode, take the service offline if needed.
5. **Eradicate.** Remove the cause: fix the code through a pull request, rotate leaked secrets, patch the dependency.
6. **Recover.** Redeploy, run `scripts/security_tests.py`, watch the logs for repeat activity.
7. **Review.** Within a week: write what happened, why controls did not stop it, and which control or test is added. Close the issue with a link to the fix.

## 5. Playbooks

**Brute force (`brute_force`, `rate_limited`)**
1. Find the source: `docker compose logs --no-color web | grep login_failed`.
2. Block the IP at the WAF. Check whether any attempt succeeded (`login_ok` from the same IP).
3. If an account was reached: reset its password, revoke its tokens, review its orders.

**Leaked secret (key, token, password)**
1. Treat it as compromised immediately (SEV1).
2. Generate a new value, update `.env`, restart the app. All sessions are invalidated.
3. Remove it from the repository history if possible, and check the logs for use of the old value.

**Tampered orders or unauthorised data access**
1. Preserve the logs first (`docker compose logs > incident-<date>.log`).
2. Identify affected orders and users with the audit log (`request_id`, `user`, `path`).
3. Fix the vulnerability through a pull request, repair the data, notify the owner.

**WAF mass blocking or scan (`waf_blocks`)**
1. Check whether it is your own ZAP scan (compare the time and source IP).
2. If external: keep blocking, review which rules fired, check nothing passed through.

## 6. Evidence to keep

Relevant log lines, the alert output, the `request_id` values, screenshots, the issue number, and the pull request that fixed the cause.
