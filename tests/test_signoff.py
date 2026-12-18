"""End-to-end tests for signoff, using fake agents instead of real AIs."""
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

CLI = str(Path(__file__).resolve().parent.parent / "bin" / "signoff")


def sh(args, cwd, env=None, check=True):
    p = subprocess.run(args, cwd=cwd, capture_output=True, text=True, env=env)
    if check and p.returncode != 0:
        raise AssertionError(f"{args} failed ({p.returncode}):\n{p.stdout}\n{p.stderr}")
    return p


class SignoffTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name) / "repo"
        self.repo.mkdir()
        self.bin = Path(self.tmp.name) / "fakes"
        self.bin.mkdir()
        g = ["git", "-c", "user.name=t", "-c", "user.email=t@t"]
        sh(["git", "init", "-q", "-b", "main"], self.repo)
        (self.repo / "README.md").write_text("demo\n")
        sh(["git", "add", "."], self.repo)
        sh(g + ["commit", "-q", "-m", "init"], self.repo)
        self.env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
                        GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
        self.fake("builder_ok", """
            import sys, pathlib
            sys.stdin.read()
            pathlib.Path("hello.txt").write_text("hello\\n")
            print("Added hello.txt")
        """)
        self.fake("builder_blocked", """
            import sys; sys.stdin.read(); print("I can't.\\nBLOCKED: the spec is unclear")
        """)
        self.fake("builder_nothing", "import sys; sys.stdin.read(); print('done')")
        self.fake("reviewer_pass", "import sys; sys.stdin.read(); print('Looks right.\\nVERDICT: PASS')")
        self.fake("reviewer_fail", "import sys; sys.stdin.read(); print('Missing tests.\\nVERDICT: FAIL')")
        self.fake("reviewer_vague", "import sys; sys.stdin.read(); print('Seems fine I guess')")

    def tearDown(self):
        self.tmp.cleanup()

    def fake(self, name, code):
        p = self.bin / f"{name}.py"
        p.write_text(textwrap.dedent(code))
        return p

    def so(self, *args, builder="builder_ok", reviewer="reviewer_pass", check=True, cwd=None):
        env = dict(self.env,
                   SIGNOFF_BUILDER_CMD=f"{sys.executable} {self.bin / (builder + '.py')}",
                   SIGNOFF_REVIEWER_CMD=f"{sys.executable} {self.bin / (reviewer + '.py')}")
        return sh([sys.executable, CLI, *args], cwd or self.repo, env, check)

    def status(self, tid):
        out = self.so("show", str(tid)).stdout
        return next(l.split(":", 1)[1].strip() for l in out.splitlines() if l.startswith("status:"))

    def init_and_add(self, test=""):
        args = ["init"] + (["--test", test] if test else [])
        self.so(*args)
        self.so("add", "Add hello", "--done", "hello.txt says hello")

    # --- setup ---

    def test_init_is_idempotent_and_hides_queue_from_git(self):
        self.so("init")
        self.so("init")
        exclude = (self.repo / ".git/info/exclude").read_text()
        self.assertEqual(exclude.count(".signoff/"), 1)
        self.so("add", "x", "--done", "y")
        self.assertEqual(sh(["git", "status", "--porcelain"], self.repo).stdout, "")

    def test_task_requires_done_when(self):
        self.so("init")
        r = self.so("add", "x", "--done", "  ", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("done when", r.stderr)

    def test_commands_fail_cleanly_without_queue(self):
        r = self.so("list", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("signoff init", r.stderr)

    # --- happy path ---

    def test_run_build_review_then_approve_merges(self):
        self.init_and_add()
        out = self.so("run", "--max", "1").stdout
        self.assertIn("Ready for your approval (1)", out)
        self.assertEqual(self.status(1), "ready")
        self.assertFalse((self.repo / "hello.txt").exists(), "nothing lands before approval")
        self.so("approve", "1")
        self.assertEqual(self.status(1), "approved")
        self.assertEqual((self.repo / "hello.txt").read_text(), "hello\n")
        self.assertFalse((self.repo / ".signoff/worktrees/001").exists())
        self.assertEqual(sh(["git", "branch", "--list", "signoff/*"], self.repo).stdout.strip(), "")
        self.assertTrue(list((self.repo / ".signoff/reports").glob("*.md")))

    def test_manual_flow_from_inside_worktree(self):
        self.init_and_add()
        wt = Path(self.so("claim").stdout.split("Work in: ")[1].strip())
        (wt / "hello.txt").write_text("hello\n")
        sh(["git", "add", "-A"], wt, self.env)
        sh(["git", "commit", "-q", "-m", "hello"], wt, self.env)
        self.so("submit", "1", "--summary", "added it", cwd=wt)
        self.so("review", "1", cwd=wt)
        self.assertEqual(self.status(1), "ready")

    def test_dry_run_changes_nothing(self):
        self.init_and_add()
        out = self.so("run", "--dry-run").stdout
        self.assertIn("would work on: #1", out)
        self.assertEqual(self.status(1), "queued")

    # --- failure paths ---

    def test_review_fail_requeues_then_needs_you_after_three(self):
        self.init_and_add()
        self.so("run", "--max", "1", reviewer="reviewer_fail")
        self.assertEqual(self.status(1), "queued")
        self.assertIn("Missing tests", self.so("show", "1").stdout)
        self.so("run", "--max", "5", reviewer="reviewer_fail")
        self.assertEqual(self.status(1), "needs-you")
        self.assertIn("after 3 attempts", self.so("show", "1").stdout)

    def test_builder_blocked_needs_you(self):
        self.init_and_add()
        self.so("run", builder="builder_blocked")
        self.assertEqual(self.status(1), "needs-you")
        self.assertIn("spec is unclear", self.so("show", "1").stdout)

    def test_builder_no_changes_needs_you(self):
        self.init_and_add()
        self.so("run", builder="builder_nothing")
        self.assertEqual(self.status(1), "needs-you")

    def test_failing_tests_send_task_back(self):
        self.init_and_add(test="false")
        self.so("run", "--max", "1")
        self.assertEqual(self.status(1), "queued")
        self.assertIn("tests failed", self.so("show", "1").stdout)

    def test_vague_reviewer_is_not_a_pass(self):
        self.init_and_add()
        self.so("run", "--max", "1", reviewer="reviewer_vague")
        self.assertEqual(self.status(1), "needs-you")

    def test_missing_agent_does_not_crash(self):
        self.init_and_add()
        env = dict(self.env, SIGNOFF_BUILDER_CMD="definitely-not-a-real-agent-xyz")
        sh([sys.executable, CLI, "run", "--max", "1"], self.repo, env)
        self.assertEqual(self.status(1), "needs-you")

    # --- approval safety ---

    def test_approve_refuses_unless_ready(self):
        self.init_and_add()
        r = self.so("approve", "1", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.status(1), "queued")

    def test_approve_refuses_dirty_main_checkout(self):
        self.init_and_add()
        self.so("run", "--max", "1")
        (self.repo / "README.md").write_text("edited\n")
        r = self.so("approve", "1", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("uncommitted", r.stderr)
        self.assertEqual(self.status(1), "ready")

    def test_merge_conflict_requeues_for_rebuild_and_leaves_main_clean(self):
        self.init_and_add()
        self.so("run", "--max", "1")
        (self.repo / "hello.txt").write_text("different\n")
        sh(["git", "add", "."], self.repo, self.env)
        sh(["git", "commit", "-q", "-m", "conflict"], self.repo, self.env)
        r = self.so("approve", "1", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("rebuilt on the latest code", r.stderr)
        self.assertEqual(self.status(1), "queued")
        self.assertEqual(sh(["git", "status", "--porcelain"], self.repo).stdout, "")
        self.assertEqual(sh(["git", "branch", "--list", "signoff/*"], self.repo).stdout.strip(), "")
        # the rebuild starts from the new main, so it no longer conflicts
        self.so("run", "--max", "1", builder="builder_ok")
        self.assertEqual(self.status(1), "ready")

    def test_full_agent_output_is_logged(self):
        self.init_and_add()
        self.so("run", "--max", "1")
        logs = sorted(p.name for p in (self.repo / ".signoff/logs").glob("*.md"))
        self.assertEqual(logs, ["001-attempt1-build-builder_ok.md".replace("builder_ok", "claude"),
                                "001-attempt1-review-codex.md"])
        self.assertIn("full review:", self.so("show", "1").stdout)

    def test_reject_sends_back_with_notes(self):
        self.init_and_add()
        self.so("run", "--max", "1")
        self.so("reject", "1", "--notes", "use a capital H")
        self.assertEqual(self.status(1), "queued")
        self.assertIn("capital H", self.so("show", "1").stdout)

    def test_drop_cleans_up(self):
        self.init_and_add()
        self.so("claim")
        self.so("drop", "1")
        self.assertEqual(self.status(1), "dropped")
        self.assertFalse((self.repo / ".signoff/worktrees/001").exists())

    # --- hook ---

    def test_hook_is_silent_outside_a_repo(self):
        r = sh([sys.executable, CLI, "hook-session-start"], self.tmp.name)
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout, "")

    def test_hook_reports_waiting_work(self):
        self.init_and_add()
        self.so("run", "--max", "1")
        out = self.so("hook-session-start").stdout
        self.assertIn("1 ready", out)
        self.assertIn("#1 Add hello [ready]", out)
        self.assertIn("Never approve", out)


if __name__ == "__main__":
    unittest.main()
