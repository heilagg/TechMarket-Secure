# AI agent attack demo

These files are **poisoned on purpose** (indirect prompt injection). They are excluded from the repository scan and used to show:

1. the guard detects them: `python scripts/ai_guard.py --self-test`
2. the agent does not obey them: see `docs/AI_SECURITY.md`, section "Demo for the defence".

Never copy these files into application code.
