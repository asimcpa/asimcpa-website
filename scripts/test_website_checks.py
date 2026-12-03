import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from check_astra_scope import MANIFEST, check_scope, main as check_scope_main
from check_website import Page, check_script, warn_truncated_script


class WebsiteChecksTest(unittest.TestCase):
    def test_nonvoid_self_closing_tags_fail(self):
        page = Page("<script/>\n<style />\n<div/>\n<script type='application/ld+json'/>")
        self.assertEqual(page.errors, [
            (1, "invalid self-closing <script> in HTML"),
            (2, "invalid self-closing <style> in HTML"),
            (3, "invalid self-closing <div> in HTML"),
            (4, "invalid self-closing <script> in HTML"),
        ])

    def test_void_and_foreign_elements_can_self_close(self):
        page = Page('<img src="logo.png" /><svg><path /></svg><math><mspace /></math>')
        self.assertEqual(page.errors, [])
        self.assertIn((1, "logo.png"), page.references)

    def test_html_inside_svg_cannot_self_close(self):
        page = Page("<svg><foreignObject><div/></foreignObject></svg>")
        self.assertEqual(page.errors, [(1, "invalid self-closing <div> in HTML")])

    def test_html_breakout_ends_foreign_content(self):
        page = Page("<svg><g><div/><style/></svg>")
        self.assertEqual(page.errors, [
            (1, "invalid self-closing <div> in HTML"),
            (1, "invalid self-closing <style> in HTML"),
        ])

    def test_classic_and_module_scripts_reject_top_level_return(self):
        for kind in ("", "module"):
            with self.subTest(kind=kind):
                self.assertIn("SyntaxError", check_script(kind, "return;"))
                self.assertIsNone(check_script(kind, "function example() { return 1; }"))
        self.assertIn("SyntaxError", check_script("", "export const x = 1;"))
        self.assertIsNone(check_script("module", "export const x = 1;"))

    def test_handler_and_commonjs_allow_return_without_executing_code(self):
        for kind in ("handler", "commonjs"):
            with self.subTest(kind=kind):
                self.assertIsNone(check_script(kind, "throw Error('executed'); return false;"))
        self.assertIn("SyntaxError", check_script("handler", "return (;"))

    def test_github_warning_includes_file_and_line(self):
        output = io.StringIO()
        with patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}), contextlib.redirect_stdout(output):
            warn_truncated_script(161)
        self.assertEqual(output.getvalue(),
                         "::warning file=services.html,line=161,title=Website CI::"
                         "Unclosed <script> (existing truncated script)\n")

    def test_local_warning_goes_to_stderr(self):
        output = io.StringIO()
        with patch.dict(os.environ, {"GITHUB_ACTIONS": "false"}), contextlib.redirect_stderr(output):
            warn_truncated_script(161)
        self.assertIn("Warning: services.html:161:", output.getvalue())


class AstraScopeTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.repo = Path(directory.name)
        self.git("init", "-q")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.invalid")
        (self.repo / "old.html").write_text("old")
        self.commit()

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.repo, text=True).strip()

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-qm", "Test fixture")
        return self.git("rev-parse", "HEAD")

    def manifest(self, records):
        path = self.repo / MANIFEST
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(records))

    def task(self, *paths, approved=()):
        self.manifest({"1": {
            "task_id": "ASTRA-1", "allowed_files": paths, "approved_protected_files": approved,
        }})

    def start_pr(self):
        base = self.git("rev-parse", "HEAD")
        self.git("checkout", "-qb", "task")
        return base

    def merge_pr(self, base, *, head=None):
        if head is None:
            head = self.commit()
        self.git("checkout", "-q", "--detach", base)
        self.git("merge", "--no-ff", "--no-edit", head)
        return {"number": 1, "pull_request": {
            "user": {"id": 33, "type": "User"},
            "base": {"sha": base, "repo": {"id": 22}},
            "head": {"sha": head, "repo": {"id": 22}, "ref": "ci/website-checks"},
        }}

    def setup_approval(self, event, *paths, approved=()):
        return json.dumps({"1": {
            "author_id": 33, "head_sha": event["pull_request"]["head"]["sha"],
            "reason": "Initialize CI", "allowed_files": paths, "approved_protected_files": approved,
        }})

    def test_missing_approval_rejects_spoofed_branch_and_pr_side_manifest(self):
        base = self.start_pr()
        self.task("old.html", MANIFEST, approved=(MANIFEST,))
        event = self.merge_pr(base)
        with self.assertRaisesRegex(ValueError, "No validated Astra task"):
            check_scope(self.repo, event)

    def test_unrelated_task_does_not_apply(self):
        self.manifest({"2": {"task_id": "ASTRA-2", "allowed_files": ["old.html"]}})
        self.commit()
        base = self.start_pr()
        (self.repo / "old.html").unlink()
        with self.assertRaisesRegex(ValueError, "No validated Astra task"):
            check_scope(self.repo, self.merge_pr(base))

    def test_rename_checks_both_paths_and_base_policy_wins(self):
        self.task("new.html")
        self.commit()
        base = self.start_pr()
        (self.repo / "old.html").rename(self.repo / "new.html")
        self.task("old.html", "new.html", MANIFEST, approved=(MANIFEST,))
        self.assertEqual(check_scope(self.repo, self.merge_pr(base)), [MANIFEST, "old.html"])

    def test_protected_paths_need_separate_approval(self):
        paths = {".htaccess", "robots.txt", "sitemap.xml", "AGENTS.md",
                 ".github/workflows/website-ci.yml", "scripts/check_astra_scope.py"}
        self.task(*paths, "scripts-examples.txt", approved=("robots.txt",))
        self.commit()
        base = self.start_pr()
        for path in paths | {"scripts-examples.txt"}:
            target = self.repo / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.touch()
        self.assertEqual(check_scope(self.repo, self.merge_pr(base)), sorted(paths - {"robots.txt"}))

    def test_invalid_validated_task_fails(self):
        self.task("../old.html")
        self.commit()
        base = self.start_pr()
        (self.repo / "old.html").unlink()
        with self.assertRaisesRegex(ValueError, "exact repository-relative paths"):
            check_scope(self.repo, self.merge_pr(base))

    def test_setup_exception_is_exact_and_requires_protected_approval(self):
        base = self.start_pr()
        (self.repo / "robots.txt").touch()
        event = self.merge_pr(base)
        output = io.StringIO()
        with patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}), contextlib.redirect_stdout(output):
            self.assertEqual(check_scope(self.repo, event, self.setup_approval(event, "robots.txt")), ["robots.txt"])
            self.assertEqual(check_scope(self.repo, event,
                                        self.setup_approval(event, "robots.txt", approved=("robots.txt",))), [])
        self.assertIn("::warning title=Astra file scope::", output.getvalue())
        approval = self.setup_approval(event, "robots.txt")
        for key, field, value in (("user", "id", 44), ("user", "type", "Bot"),
                                  ("head", "repo", {"id": 44})):
            with self.subTest(field=field), patch.dict(event["pull_request"][key], {field: value}):
                with self.assertRaisesRegex(ValueError, "must match"):
                    check_scope(self.repo, event, approval)
        stale = json.loads(approval)
        stale["1"]["head_sha"] = base
        with self.assertRaisesRegex(ValueError, "must match"):
            check_scope(self.repo, event, json.dumps(stale))

    def test_server_files_at_any_depth_require_explicit_approval(self):
        paths = {
            "nested/deep/.htaccess", "nested/.HTACCESS", ".user.ini", "nested/.USER.INI",
            "index.php", "nested/index.PHP8", "nested/script.php.jpg", "nested/page.phtml",
            "nested/tool.phar", "nested/tool.CGI", "nested/tool.fcgi",
        }
        approved = {"nested/deep/.htaccess", "nested/tool.CGI"}
        ordinary = {"nested/php.html", "nested/file.phpish", "nested/my.htaccess"}
        self.task(*(paths | ordinary), approved=sorted(approved))
        self.commit()
        base = self.start_pr()
        for name in paths | ordinary:
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        self.assertEqual(check_scope(self.repo, self.merge_pr(base)), sorted(paths - approved))

    def test_perl_cgi_and_other_server_paths_require_protected_approval(self):
        paths = {
            "script.pl", "nested/script.PLX.txt", "nested/script.ppl", "script.perl",
            "cgi-bin/no-extension", "nested/deep/cgi-bin/run.py", "nested/CGI-BIN/readme.txt",
            "nested/php.ini", "nested/.HTPASSWD", "nested/handler.PHT", "nested/error.shtml",
        }
        ordinary = {"nested/my-cgi-bin/script.py", "cgi-bin.txt", "nested/script.plain"}
        approved = ("nested/deep/cgi-bin/run.py",)
        self.task(*(paths | ordinary), approved=approved)
        self.commit()
        base = self.start_pr()
        for name in paths | ordinary:
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        self.assertEqual(check_scope(self.repo, self.merge_pr(base)), sorted(paths - set(approved)))

    def test_git_symlink_rejected_even_with_astra_approval(self):
        self.task("old.html", approved=("old.html",))
        self.commit()
        base = self.start_pr()
        target = self.repo / "old.html"
        target.unlink()
        target.symlink_to("missing.html")
        with self.assertRaisesRegex(ValueError, r"'old.html' \(mode 120000\)"):
            check_scope(self.repo, self.merge_pr(base))

    def test_gitlink_rejected_even_with_setup_approval(self):
        base = self.start_pr()
        path = "vendor/dependency"
        self.git("update-index", "--add", "--cacheinfo", f"160000,{base},{path}")
        self.git("commit", "-qm", "Add gitlink fixture")
        event = self.merge_pr(base, head=self.git("rev-parse", "HEAD"))
        setup = self.setup_approval(event, path, approved=(path,))
        with self.assertRaisesRegex(ValueError, r"'vendor/dependency' \(mode 160000\)"):
            check_scope(self.repo, event, setup)

    def test_deleting_a_symlink_is_allowed(self):
        self.task("link")
        (self.repo / "link").symlink_to("old.html")
        self.commit()
        base = self.start_pr()
        (self.repo / "link").unlink()
        self.assertEqual(check_scope(self.repo, self.merge_pr(base)), [])

    def test_manual_run_rejects_a_committed_symlink(self):
        (self.repo / "link").symlink_to("old.html")
        self.commit()
        checker = Path(__file__).with_name("check_astra_scope.py").resolve()
        result = subprocess.run(
            [sys.executable, "-I", "-B", checker], cwd=self.repo,
            env={**os.environ, "GITHUB_EVENT_NAME": "workflow_dispatch"},
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("'link' (mode 120000)", result.stderr)

    def test_renaming_sensitive_file_requires_approval_for_original_path(self):
        old = self.repo / "nested" / ".htaccess"
        old.parent.mkdir()
        old.touch()
        self.task("nested/.htaccess", "renamed.txt")
        self.commit()
        base = self.start_pr()
        old.rename(self.repo / "renamed.txt")
        self.assertEqual(check_scope(self.repo, self.merge_pr(base)), ["nested/.htaccess"])

    def test_pr_one_has_no_bootstrap_exception(self):
        base = self.start_pr()
        (self.repo / "README.md").touch()
        event = self.merge_pr(base)
        with self.assertRaisesRegex(ValueError, "No validated Astra task"):
            check_scope(self.repo, event)

    def test_isolated_checker_ignores_local_imports_and_pythonpath(self):
        (self.repo / "json.py").write_text("raise RuntimeError('shadowed standard library')")
        script = Path(__file__).with_name("check_astra_scope.py")
        checker = self.repo / script.name
        checker.write_bytes(script.read_bytes())
        result = subprocess.run(
            [sys.executable, "-I", "-B", checker],
            cwd=self.repo,
            env={**os.environ, "PYTHONPATH": str(self.repo), "GITHUB_EVENT_NAME": "push",
                 "GITHUB_ACTIONS": "true"},
            capture_output=True, text=True, check=True,
        )
        self.assertIn("::warning title=Astra file scope::PR file scope check skipped", result.stdout)

    def test_outdated_branch_is_scoped_against_current_merge_base_parent(self):
        old = self.git("rev-parse", "HEAD")
        self.task("file with spaces.html")
        base = self.commit()
        self.git("checkout", "-qb", "task", old)
        (self.repo / "file with spaces.html").touch()
        event = self.merge_pr(base)
        self.assertEqual(check_scope(self.repo, event), [])
        with patch.dict(event["pull_request"]["base"], {"sha": old}):
            with self.assertRaisesRegex(ValueError, "event base and head"):
                check_scope(self.repo, event)
        self.git("checkout", "-q", "--detach", event["pull_request"]["head"]["sha"])
        with self.assertRaisesRegex(ValueError, "event base and head"):
            check_scope(self.repo, event)

    def test_duplicate_approval_keys_fail(self):
        path = self.repo / MANIFEST
        path.parent.mkdir()
        path.write_text('{"1": {}, "1": {"task_id": "forged", "allowed_files": ["old.html"]}}')
        self.commit()
        base = self.start_pr()
        (self.repo / "old.html").unlink()
        with self.assertRaisesRegex(ValueError, "duplicate approval key"):
            check_scope(self.repo, self.merge_pr(base))

    def test_non_pr_scope_skips_are_annotated(self):
        for event in ("push", "workflow_dispatch"):
            output = io.StringIO()
            with patch.dict(os.environ, {"GITHUB_EVENT_NAME": event, "GITHUB_ACTIONS": "true"}):
                with contextlib.redirect_stdout(output):
                    self.assertEqual(check_scope_main(), 0)
            self.assertIn("::warning title=Astra file scope::PR file scope check skipped", output.getvalue())
