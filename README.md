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

For a PR with a validated Astra task, have a maintainer record the task in
`.github/astra-tasks.json` on the target branch through a reviewed change.
This repository has no existing Astra manifest schema. CI uses the following
format, keyed by GitHub pull request number:

```json
{
  "123": {
    "task_id": "ASTRA-123",
    "allowed_files": ["services/example.html", "sitemap.xml"]
  }
}
```

Open the task PR as a draft to obtain its number, then update it against
`main` after the approval record lands. CI reads the record from the PR event's
base commit and checks every path in the merged result against it, including
both paths of a rename. The list uses exact repository-relative paths. A missing
manifest or task record is reported as a skipped scope check so CI can bootstrap
and run on unrelated PRs. An invalid matching record fails CI. Push and manual
runs have no PR approval to apply. The manifest records prior human validation
of Astra's task. CI does not contact Astra or verify its approval independently.

## GitHub repository settings

The workflow pins third-party actions to commit SHAs and uses read-only source
access. `.github/CODEOWNERS` nominates the repository owner for workflow,
validator, regression-test, Astra manifest, and AGENTS.md changes. To enforce
review, a repository admin must configure protection for `main`:

- Require a pull request and approval from a code owner for owned paths. Give
  at least one independent reviewer or team write access and add them to
  CODEOWNERS so the owner's own PRs can be reviewed. Dismiss stale approvals
  on new commits and require approval of the most recent reviewable push.
- Require the **Static website checks** status from GitHub Actions and require
  PRs to be up to date before merging. Disallow direct pushes, force pushes,
  deletion, and routine bypasses on `main`.
- For an independent check against workflow tampering, use a ruleset that
  requires a workflow maintained in a separately protected repository if
  available to your organization. A required status by name alone can be
  produced by a changed PR workflow.

Repository plan and access determine which settings are available. GitHub
currently reports `main` as unprotected and rejects the ruleset lookup for
this private repository with an upgrade requirement.

## Validation limits

CI does not run full HTML or CSS conformance checks, validate all foreign-content
parsing rules, inspect `srcset` or JS-generated references, resolve module
imports, or infer module mode for standalone `.js` files. It does not check
sitemap or robots directives, Schema.org vocabulary or rich-result eligibility,
browser behavior, accessibility, or third-party HTTP availability. Apache
and HostPapa runtime checks remain outside this offline suite.
