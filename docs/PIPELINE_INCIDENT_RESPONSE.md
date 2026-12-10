# TechMarket: incident response playbooks (pipeline and supply chain)

These playbooks cover incidents that come from the development and delivery
process: leaked secrets, vulnerable dependencies or images, and a compromised
pipeline. Application-level signals (brute force, privilege escalation, order
abuse) are covered in `docs/APP_SECURITY.md`.

Every playbook follows the NIST SP 800-61 phases:
**preparation, detection and analysis, containment, eradication and recovery,
post-incident activity.**

## 1. Severity levels

| Level | Meaning | Start working on it |
|---|---|---|
| **SEV-1 Critical** | A real secret or credential is exposed, or attacker code may already be in `main` or in a built image | Immediately |
| **SEV-2 High** | A known exploitable vulnerability is in `main` or in the image, or a gate was bypassed | Within 1 working day |
| **SEV-3 Medium** | A problem was caught by a gate before merge (nothing reached `main`) | Within the current sprint |

## 2. Who is contacted

Contacts follow `.github/CODEOWNERS`: the code owners of the affected path are
contacted, plus the author of the change.

| Affected area | Contact |
|---|---|
| Workflows, scanner configs, `requirements.txt` (`/.github/`, `.gitleaks.toml`, `semgrep-rules/`) | `@sunriseparalellum`, `@heilagg` |
| Secrets and Vault setup (`/infra/`) | `@sunriseparalellum`, `@ayekaa06` |
| Rulesets, Actions secrets, repository settings | repository owner `@heilagg` |
| Any other file | all code owners: `@heilagg`, `@sunriseparalellum`, `@ayekaa06` |
| The change that caused it | its author, to fix their branch |

Contact goes through the team chat first, then the GitHub issue that tracks
the incident (label `security-incident`). Secret values are **never** pasted
into the chat or the issue; refer to the file, line and commit instead.

## 3. Playbooks

### P1. Secret leaked (git history, CI log, screenshot)

- **Detected by:** gitleaks in pre-commit and in the `secrets-scan` CI job,
  GitHub push protection, the SOPS check *Encrypted secrets are really
  encrypted*, or a person who notices it.
- **Severity:** SEV-1 if the value is real (or might be). SEV-3 if it is a
  clearly fake test value that never worked anywhere.

| Phase | Actions |
|---|---|
| Detection and analysis | Find out which secret it is (`docs/SECRETS.md` inventory), where it appeared (file, commit, branch, log) and since when. Assume it is compromised as soon as it was pushed. |
| Containment | **Rotate first, clean up second.** Vault secret: `infra/vault/rotate.sh` (Vault Agent re-renders the file; restart Django). SOPS secret: `sops edit secrets/app.enc.env` with a new value, commit, merge. GitHub Actions secret: replace it in Settings, Secrets and variables, Actions. Revoke the old value (old Vault token or AppRole `secret_id`, old API key). |
| Eradication and recovery | Remove the value from the code (use `secret("NAME")` or a placeholder). If the commit is only on an unmerged branch, squash-merge the fixed branch and delete it. If it reached `main`, rewriting history is not enough because clones and forks keep it: the rotation is the real fix. Add the commit fingerprint to `.gitleaksignore` only with a comment and reviewer approval. |
| Post-incident | Add a line to the rotation log in `docs/SECRETS.md`. If the pattern was missed, add a custom gitleaks rule. |

### P2. Critical CVE in a dependency or base image already on `main`

- **Detected by:** pip-audit (`sca` job), Dependabot security alerts and PRs,
  Trivy image scan (`container` job), dependency review on PRs.
- **Severity:** SEV-2 for HIGH or CRITICAL with a fix available; SEV-3 when
  there is no fix yet or the vulnerable code path is not used.

| Phase | Actions |
|---|---|
| Detection and analysis | Read the advisory: affected versions, fixed version, whether TechMarket uses the vulnerable feature, and whether it is exploitable from outside. |
| Containment | Python package: bump the pin in `requirements.txt` (or merge the Dependabot PR). Base image: rebuild with `--pull`; the Dockerfile installs Debian security updates during the build. |
| Eradication and recovery | Merge through the normal PR, with all gates green, then redeploy the new image. If there is no fix yet: add the CVE to `.trivyignore` (or document it for pip-audit) with a reason and an expiry date (`exp:YYYY-MM-DD`), approved by a reviewer, and re-check it when it expires. |
| Post-incident | Note the CVE and the action taken in the PR description; the SBOM (`sbom.cdx.json`) of each build shows which image versions were affected. |

### P3. Suspicious pipeline change or compromised action

- **Detected by:** zizmor (`pipeline-audit` job), CODEOWNERS review on
  `.github/` and scanner configs, Dependabot cooldown (7 days) on new action
  releases, a gate that suddenly disappears or always passes.
- **Severity:** SEV-1 if a malicious change ran in CI with secrets
  available; SEV-2 if it was merged but did not run with secrets; SEV-3 if it
  was blocked in review.

| Phase | Actions |
|---|---|
| Detection and analysis | Compare the change with the last good version of `.github/workflows/`. Check which runs used it and whether they had access to secrets (`SOPS_AGE_KEY`, `DJANGO_SECRET_KEY_CI`). |
| Containment | Revert the PR (or pin the affected action back to the last known-good commit SHA). Disable the workflow temporarily if needed (Actions, the workflow, Disable workflow). |
| Eradication and recovery | Rotate **every** Actions secret that the affected runs could read, then follow P1 for each. Check recent runs and their artifacts for leaked values. Make sure the ruleset `protect-main` still requires `security-gate` and code-owner approval. |
| Post-incident | Add a zizmor or Semgrep rule if the pattern was not caught automatically. |

## 4. Closing an incident

An incident is closed when the cause is removed, every affected secret has
been rotated, all gates on `main` are green, and the tracking issue contains
a short summary: what happened, impact, actions taken, and what changes to
prevent it next time.
