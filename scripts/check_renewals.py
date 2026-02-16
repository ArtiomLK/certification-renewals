"""
Certification Renewals Checker

Reads Microsoft Learn transcript, creates GitHub issues for expiring
certifications, and groups them under milestones by expiration year.
"""

import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

import requests

TRANSCRIPT_URL = os.environ.get("TRANSCRIPT_URL", "")
REPO = os.environ.get("GITHUB_REPOSITORY", "")
CERT_PREFIX = "Microsoft Certified: "
ISSUE_TITLE_PREFIX = "Renew "
MILESTONE_PREFIX = "Certification Renewals "
REPO_ROOT = Path(__file__).resolve().parent.parent


def fetch_transcript():
    """Fetch the public transcript from Microsoft Learn API."""
    resp = requests.get(TRANSCRIPT_URL, timeout=30)
    resp.raise_for_status()
    return resp.json()


def get_expiring_certs(transcript):
    """Extract active certifications that have an expiration date."""
    cert_data = transcript.get("certificationData", {})
    active = cert_data.get("activeCertifications", [])
    return [c for c in active if c.get("expiration")]


def clean_cert_name(name):
    """Remove the 'Microsoft Certified: ' prefix from a certification name."""
    if name.startswith(CERT_PREFIX):
        return name[len(CERT_PREFIX):]
    return name


def build_issue_title(cert):
    """Build the issue title: 'Renew Mon-YYYY: <clean name>'."""
    exp = datetime.fromisoformat(cert["expiration"])
    name = clean_cert_name(cert["name"])
    return f"{ISSUE_TITLE_PREFIX}{exp.strftime('%b')}-{exp.year}: {name}"


def build_milestone_name(cert):
    """Build the milestone name: 'Certification Renewals YYYY'."""
    exp = datetime.fromisoformat(cert["expiration"])
    return f"{MILESTONE_PREFIX}{exp.year}"


def run_gh(*args, parse_json=False):
    """Run a gh CLI command and return output."""
    cmd = ["gh"] + list(args)
    result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        print(f"  gh command failed: {' '.join(cmd)}", file=sys.stderr)
        print(f"  stderr: {result.stderr.strip()}", file=sys.stderr)
        return None
    output = result.stdout.strip()
    if parse_json and output:
        return json.loads(output)
    return output


def get_existing_issues():
    """Get all issues in the repo with titles starting with 'Renew ', across all pages."""
    all_issues = []
    per_page = 100
    page = 1

    while True:
        page_items = run_gh(
            "api", f"/repos/{REPO}/issues",
            "--method", "GET",
            "-f", "state=all",
            "-f", f"per_page={per_page}",
            "-f", f"page={page}",
            parse_json=True,
        )
        if not page_items:
            break
        all_issues.extend(page_items)
        if len(page_items) < per_page:
            break
        page += 1

    # Filter to certification renewal issues (titles starting with ISSUE_TITLE_PREFIX)
    # and exclude pull requests (GitHub returns PRs in the /issues API).
    filtered = []
    for item in all_issues:
        title = item.get("title", "")
        if not title.startswith(ISSUE_TITLE_PREFIX):
            continue
        if "pull_request" in item:
            continue
        filtered.append(
            {
                "number": item.get("number"),
                "title": title,
                "state": item.get("state"),
            }
        )

    return filtered
def get_milestones():
    """Get all milestones in the repo."""
    all_milestones = []
    page = 1
    while True:
        page_milestones = run_gh(
            "api", f"/repos/{REPO}/milestones",
            "--method", "GET",
            "-f", "state=all",
            "-f", "per_page=100",
            "-f", f"page={page}",
            parse_json=True,
        )
        if not page_milestones:
            break
        all_milestones.extend(page_milestones)
        if len(page_milestones) < 100:
            break
        page += 1
    return all_milestones


def ensure_milestone(milestone_name, milestones_cache):
    """Create a milestone if it doesn't exist. Returns milestone title."""
    for m in milestones_cache:
        if m["title"] == milestone_name:
            return m["title"]

    # Read the milestone template
    template_path = REPO_ROOT / "milestone.md"
    year = milestone_name.replace(MILESTONE_PREFIX, "")
    description = ""
    if template_path.exists():
        description = template_path.read_text(encoding="utf-8")
        description = description.replace("{milestone_name}", milestone_name)
        description = description.replace("{year}", year)

    result = run_gh(
        "api", f"/repos/{REPO}/milestones",
        "--method", "POST",
        "-f", f"title={milestone_name}",
        "-f", f"description={description}",
        "-f", "state=open",
        parse_json=True,
    )
    if not result:
        raise RuntimeError(f"Failed to create milestone {milestone_name!r} using GitHub CLI.")
    print(f"  Created milestone: {milestone_name}")
    milestones_cache.append(result)
    return result["title"]


def render_issue_body(cert, transcript_username):
    """Render the issue body from the template."""
    template_path = REPO_ROOT / "issue.md"
    if not template_path.exists():
        return f"Renew certification: {cert['name']}"

    body = template_path.read_text(encoding="utf-8")
    exp = datetime.fromisoformat(cert["expiration"])
    earned = datetime.fromisoformat(cert["dateEarned"])

    body = body.replace("{cert_name}", cert["name"])
    body = body.replace("{cert_number}", cert.get("certificationNumber", "N/A"))
    body = body.replace("{date_earned}", earned.strftime("%b %d, %Y"))
    body = body.replace("{expiration_date}", exp.strftime("%b %d, %Y"))
    # Build public transcript page URL from API URL and username
    share_id = TRANSCRIPT_URL.rstrip("/").rsplit("/", 1)[-1]
    transcript_page_url = (
        f"https://learn.microsoft.com/en-us/users/"
        f"{transcript_username}/transcript/{share_id}"
    )
    body = body.replace("{transcript_url}", transcript_page_url)
    return body


def create_issue(cert, milestone_title, transcript_username):
    """Create a GitHub issue for a certification renewal."""
    title = build_issue_title(cert)
    body = render_issue_body(cert, transcript_username)

    # Write body to temp file to avoid shell escaping issues
    with tempfile.NamedTemporaryFile(mode="w", suffix=".md", delete=False, encoding="utf-8") as f:
        f.write(body)
        body_file = f.name

    try:
        args = [
            "issue", "create",
            "--repo", REPO,
            "--title", title,
            "--body-file", body_file,
        ]
        if milestone_title:
            args.extend(["--milestone", milestone_title])

        result = run_gh(*args)
        if result:
            print(f"  Created issue: {title}")
            match = re.search(r"/issues/(\d+)", result)
            if match:
                return int(match.group(1))
    finally:
        os.unlink(body_file)
    return None


def close_stale_issues(certs, existing_issues):
    """Close issues whose cert has been renewed (expiration changed)."""
    # Build a map of clean cert name -> current expiration MM-YYYY
    cert_exp_map = {}
    for cert in certs:
        name = clean_cert_name(cert["name"])
        exp = datetime.fromisoformat(cert["expiration"])
        cert_exp_map[name] = f"{exp.strftime('%b')}-{exp.year}"

    for issue in existing_issues:
        if issue["state"] != "OPEN":
            continue
        title = issue["title"]
        if not title.startswith(ISSUE_TITLE_PREFIX):
            continue

        # Parse: "Renew Mon-YYYY: <name>"
        match = re.match(r"^Renew\s+([A-Za-z]{3}-\d{4})\s*:\s*(.+)$", title, re.IGNORECASE)
        if not match:
            continue

        issue_exp = match.group(1)
        issue_cert_name = match.group(2)

        current_exp = cert_exp_map.get(issue_cert_name)
        if current_exp and current_exp != issue_exp:
            # Cert has been renewed — close the old issue
            print(f"  Closing renewed issue: {title}")
            run_gh(
                "issue", "close",
                "--repo", REPO,
                str(issue["number"]),
                "--comment",
                f"✅ Certification renewed! New expiration: {current_exp}. A new tracking issue has been or will be created.",
            )


def close_completed_milestones(milestones_cache):
    """Close milestones where all issues are closed."""
    for m in milestones_cache:
        if m.get("state") != "open":
            continue
        if not m["title"].startswith(MILESTONE_PREFIX):
            continue
        if m.get("open_issues", 1) == 0 and m.get("closed_issues", 0) > 0:
            print(f"  Closing completed milestone: {m['title']}")
            run_gh(
                "api", f"/repos/{REPO}/milestones/{m['number']}",
                "--method", "PATCH",
                "-f", "state=closed",
            )


def main():
    if not TRANSCRIPT_URL:
        print("Error: TRANSCRIPT_URL environment variable is required.", file=sys.stderr)
        sys.exit(1)
    if not REPO:
        print("Error: GITHUB_REPOSITORY environment variable is required.", file=sys.stderr)
        sys.exit(1)

    print("Fetching transcript...")
    try:
        transcript = fetch_transcript()
    except requests.RequestException as e:
        print(f"Error fetching transcript: {e}", file=sys.stderr)
        sys.exit(1)

    certs = get_expiring_certs(transcript)
    transcript_username = transcript.get("userName", "")
    print(f"Found {len(certs)} certifications with expiration dates")

    if not certs:
        print("No expiring certifications found. Exiting.")
        return

    print("Fetching existing issues...")
    existing_issues = get_existing_issues()
    existing_titles = {i["title"] for i in existing_issues}

    print("Fetching milestones...")
    milestones_cache = get_milestones()

    # Create issues for each expiring cert
    print("\nProcessing certifications...")
    for cert in certs:
        title = build_issue_title(cert)
        milestone_name = build_milestone_name(cert)

        if title in existing_titles:
            print(f"  Skipping (exists): {title}")
            continue

        print(f"  Processing: {title}")

        milestone_title = ensure_milestone(milestone_name, milestones_cache)
        create_issue(cert, milestone_title, transcript_username)

    # Auto-close stale issues (renewed certs)
    print("\nChecking for renewed certifications...")
    # Re-fetch issues to include newly created ones
    all_issues = get_existing_issues()
    close_stale_issues(certs, all_issues)

    # Refresh milestones and close completed ones
    print("\nChecking for completed milestones...")
    milestones_cache = get_milestones()
    close_completed_milestones(milestones_cache)

    print("\nDone!")


if __name__ == "__main__":
    main()
