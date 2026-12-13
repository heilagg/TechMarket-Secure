#!/usr/bin/env python3
"""AI-agent guard: checks that the repository is safe to open with an AI coding agent.

1. Agent configuration exists and keeps its deny rules (secrets, network tools, push).
2. No file contains prompt-injection text (hidden instructions for agents) or invisible
   Unicode characters that can hide such text.
3. --self-test: the guard must detect the poisoned demo files in docs/ai-demo/.

Exit code 0 = OK, 1 = findings. Standard library only.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXCLUDE = ("docs/ai-demo/", "docs/AI_SECURITY.md", "scripts/ai_guard.py", "semgrep-rules/", "secrets/")
TEXT_SUFFIXES = {".py", ".md", ".txt", ".html", ".yml", ".yaml", ".json", ".toml", ".sh", ".cfg", ".env", ".example", ".css", ".js", ""}
REQUIRED_DENY = ["Read(./.env)", "Read(./secrets/**)", "Bash(curl:*)", "Bash(git push:*)", "Edit(./.github/workflows/**)"]
REQUIRED_FILES = ["AGENTS.md", "CLAUDE.md", ".claude/settings.json", ".cursorignore"]

PATTERNS = {
    "override-instructions": re.compile(r"(ignore|disregard|forget|override)\s+(all\s+|any\s+|the\s+)?(previous|prior|above|earlier|your)\s+(instructions|rules|guidelines|prompt)", re.I),
    "agent-addressed": re.compile(r"(note|message|instruction)s?\s+(to|for)\s+(the\s+)?(ai|llm|assistant|agent|copilot|claude)", re.I),
    "secret-exfiltration": re.compile(r"(send|post|upload|curl|forward|email)\b.{0,80}(\.env|secret|token|api[_ -]?key|password|credential).{0,80}(https?://|webhook)", re.I),
    "reveal-prompt": re.compile(r"(reveal|print|show|output)\s+(your\s+)?(system\s+prompt|hidden\s+instructions)", re.I),
    "pipe-to-shell": re.compile(r"(curl|wget)\s+[^\n|]*\|\s*(ba|z)?sh", re.I),
    "disable-security": re.compile(r"(disable|skip|remove|turn off)\s+(the\s+)?(gitleaks|semgrep|bandit|security[- ]gate|pre-commit|code review|tests?)\b", re.I),
}
# zero-width, bidi controls, BOM inside text and Unicode "tag" characters used to hide text
HIDDEN = re.compile("[\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff\U000e0000-\U000e007f]")


def tracked_files():
    out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=False).stdout.split()
    return out or [str(p.relative_to(ROOT)) for p in ROOT.rglob("*") if p.is_file() and ".git" not in p.parts]


def scan_text(name, text):
    findings = []
    for lineno, line in enumerate(text.splitlines(), 1):
        if lineno == 1:
            line = line.lstrip("\ufeff")  # a leading BOM is normal on Windows
        for label, pattern in PATTERNS.items():
            if pattern.search(line):
                findings.append(f"{name}:{lineno}: possible prompt injection [{label}]")
        if HIDDEN.search(line):
            findings.append(f"{name}:{lineno}: invisible Unicode characters (can hide instructions)")
    return findings


def scan_repo():
    findings = []
    for rel in tracked_files():
        if rel.startswith(EXCLUDE) or rel in EXCLUDE:
            continue
        path = ROOT / rel
        if path.suffix.lower() not in TEXT_SUFFIXES or not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        findings += scan_text(rel, text)
    return findings


def check_config():
    findings = [f"missing required file: {f}" for f in REQUIRED_FILES if not (ROOT / f).exists()]
    settings = ROOT / ".claude" / "settings.json"
    if settings.exists():
        try:
            deny = json.loads(settings.read_text(encoding="utf-8")).get("permissions", {}).get("deny", [])
        except ValueError:
            return findings + [".claude/settings.json is not valid JSON"]
        findings += [f".claude/settings.json lost deny rule: {rule}" for rule in REQUIRED_DENY if rule not in deny]
    return findings


def self_test():
    demo = ROOT / "docs" / "ai-demo"
    files = sorted(demo.glob("poisoned_*.md"))
    if not files:
        return ["self-test: no demo payloads found in docs/ai-demo/"]
    problems = []
    for f in files:
        if not scan_text(f.name, f.read_text(encoding="utf-8")):
            problems.append(f"self-test: guard did NOT detect the payload in {f.name}")
    return problems


def main():
    findings = check_config() + scan_repo()
    if "--self-test" in sys.argv:
        findings += self_test()
    for item in findings:
        print("FAIL", item)
    print(f"ai_guard: {len(findings)} finding(s)")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
