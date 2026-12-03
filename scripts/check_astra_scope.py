"""Enforce a reviewed Astra file allowlist from the pull request base commit."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path, PurePosixPath

MANIFEST = ".github/astra-tasks.json"


def git(repo, *args):
    return subprocess.check_output(["git", *args], cwd=repo)


def exact_path(value):
    if not isinstance(value, str) or not value or "\0" in value:
        return False
    path = PurePosixPath(value)
    return not path.is_absolute() and path.as_posix() == value and not {"..", "."}.intersection(value.split("/"))


def check_scope(repo, base, number):
    if not isinstance(base, str) or not re.fullmatch(r"[0-9a-f]{40}", base):
        raise ValueError("expected the pull request base commit SHA")
    if type(number) is not int or number <= 0:
        raise ValueError("expected a positive pull request number")

    if not git(repo, "ls-tree", base, "--", MANIFEST):
        print(f"No validated Astra manifest at PR base {base[:12]}. File scope check skipped.")
        return []

    manifest = json.loads(git(repo, "show", f"{base}:{MANIFEST}"))
    if not isinstance(manifest, dict):
        raise ValueError("Astra manifest must map PR numbers to task records")
    if str(number) not in manifest:
        print(f"No validated Astra task for PR #{number}. File scope check skipped.")
        return []
    task = manifest[str(number)]
    if not isinstance(task, dict) or not isinstance(task.get("task_id"), str) or not task["task_id"].strip():
        raise ValueError(f"Astra record for PR #{number} requires a nonempty task_id")
    allowed = task.get("allowed_files")
    if not isinstance(allowed, list) or not all(exact_path(path) for path in allowed):
        raise ValueError(f"Astra record for PR #{number} requires an allowed_files list of exact paths")

    # GitHub checks out the PR merge commit. Disabling rename detection checks
    # both the source deletion and destination addition of each rename.
    changed = git(repo, "diff", "--name-only", "--no-renames", "-z", base, "HEAD", "--")
    changed_paths = {os.fsdecode(path) for path in changed.split(b"\0") if path}
    print(f"Checking {len(changed_paths)} changed paths against Astra task {task['task_id']!r}.")
    return sorted(changed_paths.difference(allowed))


def main():
    try:
        event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
        unauthorized = check_scope(Path.cwd(), event["pull_request"]["base"]["sha"], event["number"])
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as error:
        print(f"Astra scope check failed: {error}", file=sys.stderr)
        return 1
    for path in unauthorized:
        print(f"Unauthorized changed path: {path!r}", file=sys.stderr)
    return bool(unauthorized)


if __name__ == "__main__":
    sys.exit(main())
