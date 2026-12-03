"""Validate the site's checked-out source without running a web server."""

import hashlib
import json
import re
import subprocess
import sys
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath
from urllib.parse import quote, unquote, urljoin, urlsplit

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = "https://asimcpa.com"
HOSTS = {"asimcpa.com", "www.asimcpa.com"}
HTML_SUFFIXES = {".html", ".shtml"}
CSS_REFERENCES = re.compile(
    r"""url\(\s*(?:"([^"]*)"|'([^']*)'|([^\s)"']+))\s*\)|@import\s+["']([^"']+)["']""",
    re.IGNORECASE,
)
CSS_COMMENT_OR_STRING = re.compile(r"""(/\*.*?\*/)|"[^"\n]*"|'[^'\n]*'""", re.DOTALL)
# Existing truncated inline script in services.html. A changed script must pass validation.
SERVICES_SCRIPT_TAIL_SHA256 = "d6f3eb765d5723a2ccd513937391d34cb4ba0456d0c0dfc758e953d12ff48997"
JAVASCRIPT_TYPES = {"", "text/javascript", "application/javascript", "module"}


def page_url(path):
    relative_url = quote(path.as_posix())
    if path.name == "index.html":
        relative_url = relative_url.removesuffix("index.html")
    return f"{ORIGIN}/{relative_url}"


class Page(HTMLParser):
    def __init__(self, source):
        super().__init__(convert_charrefs=True)
        self.in_head = False
        self.block = None
        self.ids = set()
        self.references = []
        self.descriptions = []
        self.canonicals = []
        self.titles = []
        self.scripts = []
        self.styles = []
        self.feed(source)
        self.unclosed_content = self.rawdata if self.block else ""
        self.close()

    def handle_starttag(self, tag, attrs):
        attrs = {name: value or "" for name, value in attrs}
        line, _ = self.getpos()
        if tag == "head":
            self.in_head = True
        if "id" in attrs:
            self.ids.add(attrs["id"])
        if tag == "a" and "name" in attrs:
            self.ids.add(attrs["name"])
        if self.in_head:
            if tag == "meta" and attrs.get("name", "").lower() == "description":
                self.descriptions.append(attrs.get("content", "").strip())
            if tag == "link" and "canonical" in attrs.get("rel", "").lower().split():
                self.canonicals.append(attrs.get("href", "").strip())
        for name in ("href", "src", "poster", "action", "formaction"):
            if name in attrs:
                self.references.append((line, attrs[name]))
        if tag == "object" and "data" in attrs:
            self.references.append((line, attrs["data"]))
        if "style" in attrs:
            self.styles.append((line, attrs["style"]))
        for name, value in attrs.items():
            if name.startswith("on"):
                self.scripts.append((line, "handler", value))
        if tag in {"script", "style"} or (tag == "title" and self.in_head):
            kind = attrs.get("type", "").split(";", 1)[0].strip().lower()
            self.block = (tag, line, kind, "src" in attrs, [])

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_data(self, data):
        if self.block:
            self.block[-1].append(data)

    def handle_endtag(self, tag):
        if tag == "head":
            self.in_head = False
        if self.block and self.block[0] == tag:
            _, line, kind, external, chunks = self.block
            content = "".join(chunks)
            if tag == "title":
                self.titles.append(content.strip())
            elif tag == "style":
                self.styles.append((line, content))
            elif kind == "application/ld+json" or (not external and kind in JAVASCRIPT_TYPES):
                self.scripts.append((line, kind, content))
            self.block = None


def css_references(source, first_line=1):
    def blank_comment(match):
        if match[1] is None:
            return match[0]
        return re.sub(r"[^\n]", " ", match[0])

    source = CSS_COMMENT_OR_STRING.sub(blank_comment, source)
    for match in CSS_REFERENCES.finditer(source):
        value = next(group for group in match.groups() if group is not None)
        yield first_line + source.count("\n", 0, match.start()), value


def reference_error(value, base, files, pages):
    try:
        url = urlsplit(urljoin(base, value))
    except ValueError as error:
        return f"invalid URL {value!r}: {error}"
    if url.scheme not in {"http", "https"} or url.hostname not in HOSTS:
        return None
    path = unquote(url.path) or "/"
    if path == "/cdn-cgi/l/email-protection" or re.fullmatch(
        r"/cdn-cgi/scripts/[a-f0-9]+/cloudflare-static/email-decode\.min\.js", path
    ):
        return None
    if path.endswith("/"):
        path += "index.html"
    target = PurePosixPath(path.lstrip("/"))
    if target not in files:
        return f"missing local target for {value!r} ({target})"
    fragment = unquote(url.fragment).split(":~:", 1)[0]
    if fragment and target in pages and fragment not in pages[target].ids:
        return f"missing fragment {fragment!r} in {target}"
    return None


def invalid_constant(value):
    raise ValueError(f"{value} is not a JSON value")


def check_script(kind, source):
    if kind == "application/ld+json":
        try:
            data = json.loads(source, parse_constant=invalid_constant)
            objects = data if isinstance(data, list) else [data]
            if not objects or any(not isinstance(item, dict) or not item for item in objects):
                return "JSON-LD must contain an object or a nonempty array of objects"
        except ValueError as error:
            return f"invalid JSON-LD: {error}"
        return None
    if kind == "handler":
        source = f"function handler(event) {{\n{source}\n}}"
    mode = "module" if kind == "module" else "commonjs"
    result = subprocess.run(
        ["node", "--check", f"--input-type={mode}"],
        input=source, capture_output=True, text=True,
    )
    return result.stderr.strip() if result.returncode else None


def main():
    listed = subprocess.check_output(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=ROOT
    )
    files = {
        PurePosixPath(path)
        for path in listed.decode().split("\0")
        if path and (ROOT / path).is_file()
    }
    pages = {
        path: Page((ROOT / path).read_text(encoding="utf-8"))
        for path in sorted(files)
        if path.suffix in HTML_SUFFIXES
    }
    errors = []
    counts = dict.fromkeys(("HTML pages", "SHTML documents", "stylesheets", "URL references inspected",
                            "JavaScript snippets/files", "JSON-LD blocks"), 0)

    def check_references(path, base, references):
        for line, value in references:
            counts["URL references inspected"] += 1
            if error := reference_error(value, base, files, pages):
                errors.append(f"{path}:{line}: {error}")

    for path, page in pages.items():
        if page.block:
            tag, line, *_ = page.block
            digest = hashlib.sha256(page.unclosed_content.encode()).hexdigest()
            message = f"{path}:{line}: unclosed <{tag}>"
            if path.as_posix() == "services.html" and tag == "script" and digest == SERVICES_SCRIPT_TAIL_SHA256:
                print(f"Warning: {message} (existing truncated script)", file=sys.stderr)
            else:
                errors.append(message)
        base = page_url(path)
        if path.suffix == ".html":
            counts["HTML pages"] += 1
            for label, values in (("title", page.titles), ("meta description", page.descriptions)):
                if len(values) != 1 or not values[0]:
                    errors.append(f"{path}: expected one nonempty {label} in <head>")
            if page.canonicals != [base]:
                errors.append(f"{path}: expected one canonical in <head> with URL {base}")
        else:
            counts["SHTML documents"] += 1
        check_references(path, base, page.references)
        for line, css in page.styles:
            check_references(path, base, css_references(css, line))
        for line, kind, source in page.scripts:
            category = "JSON-LD blocks" if kind == "application/ld+json" else "JavaScript snippets/files"
            counts[category] += 1
            if error := check_script(kind, source):
                errors.append(f"{path}:{line}: {error}")

    for path in sorted(files):
        if path.suffix == ".css":
            counts["stylesheets"] += 1
            css = (ROOT / path).read_text(encoding="utf-8")
            check_references(path, page_url(path), css_references(css))
        elif path.suffix in {".js", ".mjs", ".cjs"}:
            counts["JavaScript snippets/files"] += 1
            result = subprocess.run(["node", "--check", ROOT / path], capture_output=True, text=True)
            if result.returncode:
                errors.append(f"{path}: {result.stderr.strip()}")

    if not counts["HTML pages"]:
        errors.append("No public HTML pages found")
    for error in errors:
        print(error, file=sys.stderr)
    print(", ".join(f"{count} {label}" for label, count in counts.items()))
    print(f"Website checks {'failed' if errors else 'passed'} ({len(errors)} errors).")
    return bool(errors)


if __name__ == "__main__":
    sys.exit(main())
