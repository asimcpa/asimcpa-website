# Asim Nazir CPA website

## Run the website checks locally

Install Git, Python 3.12, and Node.js 24. From the repository root, run:

```sh
python3 -B -m unittest discover -s scripts -p 'test_*.py'
python3 -B scripts/check_website.py
```

GitHub Actions runs both commands on pull requests targeting `main`, pushes to
`main`, and manual runs. GitHub enables manual dispatch once the workflow file
is on the default branch. The validator scans tracked and unignored files in the checkout and exits with a
nonzero status when a check fails.

- HTML and SHTML reject self-closing syntax on non-void HTML elements.
- Public HTML pages must have one nonempty title and meta description in the
  head, plus one self-referencing HTTPS canonical on `asimcpa.com`. Directory
  index pages use their directory URL.
- Same-site HTML links, fragments and asset paths are resolved against local
  files. The checker also inspects CSS `url()` and `@import` references. Third-party
  URLs and Cloudflare's generated email-protection endpoints are outside the
  offline checks.
- Node parses inline classic scripts and standalone `.js` as browser-style
  classic scripts. Inline modules and `.mjs` use module syntax. Inline event
  handlers use function-body syntax and `.cjs` uses CommonJS. JSON-LD blocks
  are parsed as strict JSON and checked for object structure.
- HostPapa's `.shtml` error documents receive static reference and script
  checks and are exempt from public-page SEO requirements. Server-side
  includes, Apache rewrite rules, and HTTP error responses require a configured
  web server.

The existing truncated inline script at the end of `services.html` produces a
file-and-line GitHub Actions annotation and a local warning while its contents
match the recorded fingerprint. A changed or newly
unclosed script fails validation. Remove the exception when the legacy script
is repaired.

## Astra task file scope

Every PR targeting `main` needs a validated Astra task unless it qualifies for
an explicitly authorized human setup exception. GitHub account names, PR labels,
and branch names cannot distinguish Codex from a human using the same account.
CI therefore applies the same default to every PR.

A maintainer records the validated task in `.github/astra-tasks.json` on
`main` through a reviewed change. Key the records by GitHub PR number:

```json
{
  "123": {
    "task_id": "ASTRA-123",
    "allowed_files": ["services/example.html", "sitemap.xml"],
    "approved_protected_files": ["sitemap.xml"]
  }
}
```

Open the task PR as a draft to obtain its number, then update it against
`main` after the approval record lands. CI reads the manifest from the base
parent of GitHub's synthetic PR merge commit. Both merge parents must match
the event's base and head SHAs. If the run reports a mismatch, update the PR
against `main` and trigger a fresh PR run. CI diffs the verified base parent
against the merge result, including additions, deletions, and both paths of
a rename. The lists contain exact repository-relative paths. The following paths must appear in **both** lists:

- Root `robots.txt`, `sitemap.xml`, and `AGENTS.md`, plus anything under root
  `.github/` or `scripts/`.
- `.htaccess` and `.user.ini` at any depth, and files with a PHP or CGI handler
  extension at any depth. The gate detects `.php`, `.php0` through `.php9`,
  `.phtml`, `.phar`, `.cgi`, and `.fcgi`, ignoring case and checking each
  extension in names such as `script.php.jpg`. Approval still requires the
  exact path with its original spelling.

Review the Astra record before adding it to the manifest. CI does not independently verify
Astra's approval.

### Human setup exception

For human-initiated setup or approval-manifest maintenance, a repository
administrator can create or update the Actions repository variable
`ASTRA_HUMAN_SETUP_APPROVALS` after reviewing the proposed files. It is a JSON
object keyed by PR number. Each record requires the numeric GitHub `author_id`,
the exact PR `head_sha`, a nonempty `reason`, and the same file lists shown
above. The source branch must be in this repository and attributed to a GitHub
user. The admin must verify human initiation before entering the record because
GitHub's user type alone cannot distinguish human and automated activity.
Refresh the approval after head changes and remove it after the setup is done.
Keep edit access to this variable with trusted administrators.

Each exception emits a GitHub warning and still enforces approved file paths.
Pushes and manual runs emit a warning that PR scope was skipped because they
do not have PR approval context.

## GitHub repository settings

The workflow pins actions to commit SHAs, uses read-only source access, and
runs the base commit's Astra checker on PRs using Python isolated mode
(`-I`) to exclude local and user site imports and ignore `PYTHON*` environment
variables. CODEOWNERS lists the repository owner for the protected paths
using case-sensitive patterns. The Astra checker also catches mixed-case
server filenames that GitHub's patterns can miss. These controls still depend on
GitHub enforcing review because a PR can edit its own workflow, and push or
manual runs cannot enforce PR approval.

- Invite a second human as a collaborator with **Write** access. For an
  organization team, give the team explicit write access and make it visible.
  After they accept, add their GitHub handle or team to each protected pattern
  in `.github/CODEOWNERS`. Listing two owners permits either one to satisfy a
  code-owner requirement. Configure the review rules separately if two
  approvals are required. The second person can independently review changes
  submitted by the repository owner's account.
- Protect `main` with required PRs, code-owner approval, dismissal of stale
  approvals, and approval of the most recent reviewable push. Require
  **Static website checks** from GitHub Actions and up-to-date PR branches.
  Restrict direct pushes, force pushes, deletion, and bypass permissions.
- Where supported, configure a ruleset that requires a workflow from a
  separately protected repository. A status check name alone cannot
  guarantee that the trusted workflow ran.

GitHub reports `main` as unprotected and returned a plan restriction for the
private repository's ruleset lookup. Until these settings can be enforced,
review the diff and approvals manually before merging. CI cannot prevent a
direct push or a modified workflow from bypassing review.

## Validation limits

CI does not run full HTML or CSS conformance checks, validate all foreign-content
parsing rules, inspect `srcset` or JS-generated references, resolve module
imports, or infer module mode for standalone `.js` files. It does not check
sitemap or robots directives, Schema.org vocabulary or rich-result eligibility,
browser behavior, accessibility, or third-party HTTP availability. Apache
and HostPapa runtime checks remain outside this offline suite.
