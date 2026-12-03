# Asim Nazir CPA website

## Run the website checks locally

Install Git, Python 3.12, and Node.js 24. From the repository root, run:

```sh
python3 scripts/check_website.py
```

GitHub Actions runs the same command on pull requests targeting `main`. The
validator scans tracked and unignored files in the checkout and exits with a
nonzero status when a check fails.

- Public HTML pages must have one nonempty title and meta description in the
  head, plus one self-referencing HTTPS canonical on `asimcpa.com`. Directory
  index pages use their directory URL.
- Same-site HTML links, fragments and asset paths are resolved against local
  files. The checker also inspects CSS `url()` and `@import` references. Third-party
  URLs and Cloudflare's generated email-protection endpoints are outside the
  offline checks.
- Node checks syntax in inline scripts, event handlers, and standalone
  JavaScript files. JSON-LD blocks are parsed as strict JSON and checked for
  object structure. Schema.org semantics and browser behavior require separate
  validation.
- HostPapa's `.shtml` error documents receive static reference and script
  checks and are exempt from public-page SEO requirements. Server-side
  includes, Apache rewrite rules, and HTTP error responses require a configured
  web server.

The existing truncated inline script at the end of `services.html` produces a
warning while its contents match the recorded fingerprint. A changed or newly
unclosed script fails validation. Remove the exception when the legacy script
is repaired.
