# Certification Renewals

Automated tracking of Microsoft certification renewals using GitHub Issues, Milestones, and Projects.

## How It Works

A GitHub Actions workflow runs daily (midnight UTC) to:

1. **Fetch** the public Microsoft Learn transcript via API (configured via `TRANSCRIPT_URL` variable)
2. **Create issues** for each active certification with an expiration date
   - Title format: `Renew Mon-YYYY: <Certification Name>`
3. **Group issues** under milestones by expiration year (e.g., `Certification Renewals 2026`)
4. **Auto-close issues** when a certification is renewed (expiration date changes)
5. **Auto-close milestones** when all issues within them are resolved

## Edge Cases Handled

- **Re-certification**: When a cert is renewed, the old issue is closed with a comment and a new issue is created for the new expiration
- **Fundamentals certs**: Skipped (no expiration date)
- **Duplicate prevention**: Issues are matched by exact title to avoid duplicates
- **API failures**: Script exits gracefully without closing existing issues

## Setup

### Prerequisites

- Python 3.12+
- GitHub CLI (`gh`) authenticated

### Repository Variables

| Variable         | Description                        | Required             |
| ---------------- | ---------------------------------- | -------------------- |
| `TRANSCRIPT_URL` | Microsoft Learn transcript API URL | **Yes**              |
| `PYTHON_VERSION` | Python version for the workflow    | No (default: `3.12`) |

### Local Development

```bash
pip install -r scripts/requirements.txt
python scripts/check_renewals.py

# To clean up all issues (use with caution):
gh issue list --repo ArtiomLK/certification-renewals --state all --limit 10 --json number -q ".[].number" | xargs -I {} gh issue delete {} --repo ArtiomLK/certification-renewals --yes

# To clean up all milestones (use with caution):
gh api /repos/ArtiomLK/certification-renewals/milestones --jq ".[].number" | xargs -I {} gh api /repos/ArtiomLK/certification-renewals/milestones/{} --method DELETE
```

## Templates

- [`issue.md`](issue.md) — Issue body template for certification renewals
- [`milestone.md`](milestone.md) — Milestone description template
