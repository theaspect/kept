# Allowlist: moved to depbook

Every third-party tool, package, model and action this project uses is in **depbook** since 2026-12-26 (Q228): one
file per package in `.depbook/`, its public facts in `book/`, this project's decision (the approved versions, why, the
advisories accepted, the date and question of the user's yes) in `decisions/`.

```bash
python .claude/skills/depbook/depbook.py list            # every package and its status
python .claude/skills/depbook/depbook.py show npm:lit    # one package's decision and facts
python .claude/skills/depbook/depbook.py check pypi:ruff@0.17.6
```

The analyses as they stood here are in this file's history: `git log -p .claude/ALLOWLIST.md`.
