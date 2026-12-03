"""Enforce PR file approvals against GitHub's checked-out merge commit."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path, PurePosixPath

MANIFEST = ".github/astra-tasks.json"
PROTECTED_FILES = {".htaccess", "robots.txt", "sitemap.xml", "AGENTS.md"}
PROTECTED_DIRECTORIES = {".github", "scripts"}
# User-authorized initial CI setup, tied to GitHub's PR identity and original base.
BOOTSTRAP = (1481504989, 1, 357599534, "5c481011b7479024a6b1708d85ca967dbd641089")
BOOTSTRAP_FILES = {
    ".github/CODEOWNERS", ".github/workflows/website-ci.yml", "README.md",
    "scripts/check_astra_scope.py", "scripts/check_website.py", "scripts/test_website_checks.py",
}


def git(repo, *args):
    return subprocess.check_output(["git", *args], cwd=repo)


def exact_path(value):
    if not isinstance(value, str) or not value or "\0" in value:
        return False
    path = PurePosixPath(value)
    return not path.is_absolute() and path.as_posix() == value and not {".", ".."}.intersection(value.split("/"))


def protected(path):
    return path in PROTECTED_FILES or path.split("/", 1)[0] in PROTECTED_DIRECTORIES


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate approval key {key!r}")
        result[key] = value
    return result


def record_for(raw, number):
    records = json.loads(raw, object_pairs_hook=unique_keys)
    if not isinstance(records, dict):
        raise ValueError("approval JSON must map PR numbers to records")
    record = records.get(str(number))
    if str(number) in records and not isinstance(record, dict):
        raise ValueError(f"approval for PR #{number} must be an object")
    return record


def approval_paths(record, field, default=None):
    paths = record.get(field, default)
    if not isinstance(paths, list) or not all(exact_path(path) for path in paths):
        raise ValueError(f"{field} must be a list of exact repository-relative paths")
    return set(paths)


def warn(message):
    if os.environ.get("GITHUB_ACTIONS") == "true":
        print(f"::warning title=Astra file scope::{message}", flush=True)
    else:
        print(f"Warning: {message}", file=sys.stderr)


def text_field(record, key):
    value = record.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"approval requires a nonempty {key}")
    return value


def check_scope(repo, event, setup_approvals=""):
    pr = event["pull_request"]
    number = event["number"]
    base = pr["base"]["sha"]
    head = pr["head"]["sha"]
    repository = pr["base"]["repo"]["id"]
    author = pr["user"]["id"]
    for field in (number, repository, author):
        if type(field) is not int or field <= 0:
            raise ValueError("expected positive numeric PR, repository, and author IDs")
    for sha in (base, head):
        if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{40}", sha):
            raise ValueError("expected full GitHub PR base and head commit SHAs")

    # Scope the exact synthetic merge being tested. Reject stale events and
    # accidental checkouts of the PR tip instead of diffing unrelated commits.
    merge = git(repo, "rev-list", "--parents", "-n", "1", "HEAD").decode().split()
    if merge[1:] != [base, head]:
        raise ValueError("checkout must be the GitHub PR merge commit with the event base and head as parents")

    task = None
    if git(repo, "ls-tree", base, "--", MANIFEST):
        task = record_for(git(repo, "show", f"{base}:{MANIFEST}"), number)

    if task is not None:
        text_field(task, "task_id")
        allowed = approval_paths(task, "allowed_files")
        approved_protected = approval_paths(task, "approved_protected_files", [])
    elif ((repository, number, author, base) == BOOTSTRAP and
          (pr["head"].get("repo") or {}).get("id") == repository):
        allowed = BOOTSTRAP_FILES
        approved_protected = BOOTSTRAP_FILES
        warn("Astra task requirement skipped for the explicitly authorized initial CI setup PR. File scope is still enforced.")
    else:
        setup = record_for(setup_approvals, number) if setup_approvals else None
        if setup is None:
            raise ValueError(f"No validated Astra task or authorized human setup exception for PR #{number}")
        if (type(setup.get("author_id")) is not int or setup["author_id"] != author or
                pr["user"]["type"] != "User" or setup.get("head_sha") != head or
                (pr["head"].get("repo") or {}).get("id") != repository):
            raise ValueError("human setup approval must match the PR author, head SHA, and same-repository source")
        text_field(setup, "reason")
        allowed = approval_paths(setup, "allowed_files")
        approved_protected = approval_paths(setup, "approved_protected_files", [])
        warn("Astra task requirement skipped for a maintainer-approved human setup PR. File scope is still enforced.")

    # --no-renames accounts for both ends of each rename, including protected deletions.
    changed = git(repo, "diff", "--name-only", "--no-renames", "-z", base, merge[0], "--")
    paths = {os.fsdecode(path) for path in changed.split(b"\0") if path}
    print(f"Checking approval for {len(paths)} changed paths in PR #{number}.")
    return sorted(path for path in paths if path not in allowed or
                  (protected(path) and path not in approved_protected))


def main():
    try:
        event_name = os.environ["GITHUB_EVENT_NAME"]
        if event_name in {"push", "workflow_dispatch"}:
            warn("PR file scope check skipped because this event has no pull request approval context.")
            return 0
        if event_name != "pull_request":
            raise ValueError("unsupported GitHub event for file scope check")
        event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
        unauthorized = check_scope(Path.cwd(), event, os.environ.get("ASTRA_HUMAN_SETUP_APPROVALS", ""))
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as error:
        print(f"Astra scope check failed: {error}", file=sys.stderr)
        return 1
    for path in unauthorized:
        print(f"Unauthorized changed path: {path!r}", file=sys.stderr)
    return bool(unauthorized)


if __name__ == "__main__":
    sys.exit(main())
