import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from check_astra_scope import MANIFEST, check_scope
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

    def record(self, allowed, number="1"):
        path = self.repo / MANIFEST
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps({number: {"task_id": "test", "allowed_files": allowed}}))

    def test_missing_base_manifest_allows_bootstrap(self):
        base = self.git("rev-parse", "HEAD")
        self.record(["old.html"])
        self.commit()
        self.assertEqual(check_scope(self.repo, base, 1), [])

    def test_unrelated_task_does_not_apply(self):
        self.record([], number="2")
        base = self.commit()
        (self.repo / "old.html").unlink()
        self.commit()
        self.assertEqual(check_scope(self.repo, base, 1), [])

    def test_rename_checks_both_paths_and_base_policy_wins(self):
        self.record(["new.html"])
        base = self.commit()
        (self.repo / "old.html").rename(self.repo / "new.html")
        self.record(["old.html", "new.html", MANIFEST])
        self.commit()
        self.assertEqual(check_scope(self.repo, base, 1), [MANIFEST, "old.html"])

    def test_exact_allowed_path_passes(self):
        self.record(["file with spaces.html"])
        base = self.commit()
        (self.repo / "file with spaces.html").touch()
        self.commit()
        self.assertEqual(check_scope(self.repo, base, 1), [])

    def test_invalid_validated_task_fails(self):
        self.record(["../old.html"])
        base = self.commit()
        with self.assertRaisesRegex(ValueError, "exact paths"):
            check_scope(self.repo, base, 1)
