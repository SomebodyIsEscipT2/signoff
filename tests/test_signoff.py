"""End-to-end tests for signoff, using fake agents instead of real AIs."""
import os
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path

CLI = str(Path(__file__).resolve().parent.parent / "bin" / "signoff")


def sh(args, cwd, env=None, check=True):
    p = subprocess.run(args, cwd=cwd, capture_output=True, text=True, env=env)
    if check and p.returncode != 0:
        raise AssertionError(f"{args} failed ({p.returncode}):\n{p.stdout}\n{p.stderr}")
    return p


class Base(unittest.TestCase):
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
                        GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t", SIGNOFF_NOTIFY="0", SIGNOFF_POPUP="0")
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
        self.fake("builder_question", """
            import sys; sys.stdin.read(); print("Two ways to do this.\\nQUESTION: Should hello be uppercase?")
        """)
        self.fake("builder_limit", """
            import sys; sys.stdin.read(); print("Claude usage limit reached. Try again later."); sys.exit(1)
        """)
        # writes the prompt it got next to the repo, so tests can see what the builder was told
        self.fake("builder_echo", f"""
            import sys, pathlib
            pathlib.Path({str(self.tmp.name)!r}, "last_prompt.txt").write_text(sys.stdin.read())
            pathlib.Path("hello.txt").write_text("hello\\n")
            print("Added hello.txt")
        """)
        self.fake("planner", """
            import sys; sys.stdin.read()
            print("TASK: Add greet() | calc.py has greet() returning 'hi' | high")
            print("TASK: Test greet() | a unit test covers greet() | normal")
        """)
        # records when each build starts and ends, so tests can see builds overlap
        self.fake("builder_slow", f"""
            import sys, re, time, pathlib
            tid = re.search(r"Task #(\\d+)", sys.stdin.read()).group(1)
            log = pathlib.Path({str(self.tmp.name)!r}, "timeline.txt")
            with log.open("a") as f: f.write(f"start {{tid}} {{time.time()}}\\n")
            time.sleep(1.5)
            pathlib.Path(f"t{{tid}}.txt").write_text(tid + "\\n")
            with log.open("a") as f: f.write(f"end {{tid}} {{time.time()}}\\n")
            print("done")
        """)
        # every task writes the same file differently: parallel builds must conflict
        self.fake("builder_same_file", """
            import sys, re, time, pathlib
            tid = re.search(r"Task #(\\d+)", sys.stdin.read()).group(1)
            time.sleep(0.5)
            pathlib.Path("shared.txt").write_text("from task " + tid + "\\n")
            print("done")
        """)
        self.fake("planner_useless", "import sys; sys.stdin.read(); print('I am not sure.')")
        self.fake("suggester", """
            import sys; sys.stdin.read()
            print("TASK: Add a CONTRIBUTING file | CONTRIBUTING.md explains how to run tests | low")
            print("TASK: Add a license badge | README shows the MIT badge | normal")
        """)

    def tearDown(self):
        self.tmp.cleanup()

    def fake(self, name, code):
        p = self.bin / f"{name}.py"
        p.write_text(textwrap.dedent(code))
        return p

    def so(self, *args, builder="builder_ok", reviewer="reviewer_pass", suggester="suggester", check=True, cwd=None):
        env = dict(self.env,
                   SIGNOFF_BUILDER_CMD=f"{sys.executable} {self.bin / (builder + '.py')}",
                   SIGNOFF_REVIEWER_CMD=f"{sys.executable} {self.bin / (reviewer + '.py')}",
                   SIGNOFF_SUGGESTER_CMD=f"{sys.executable} {self.bin / (suggester + '.py')}")
        return sh([sys.executable, CLI, *args], cwd or self.repo, env, check)

    def status(self, tid):
        out = self.so("show", str(tid)).stdout
        return next(l.split(":", 1)[1].strip() for l in out.splitlines() if l.startswith("status:"))

    def init_and_add(self, test="", manual=True, attempts=None):
        """manual=True keeps v0.1 behaviour (approve each task); False lands in staging."""
        args = ["init"] + (["--test", test] if test else []) + (["--no-auto-land"] if manual else [])
        args += ["--max-attempts", str(attempts)] if attempts else []
        self.so(*args)
        self.so("add", "Add hello", "--done", "hello.txt says hello")


class SignoffTest(Base):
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

    def test_review_fail_requeues_then_asks_you_after_max_attempts(self):
        self.init_and_add(attempts=3)
        self.so("run", "--max", "1", reviewer="reviewer_fail")
        self.assertEqual(self.status(1), "queued")
        self.assertIn("Missing tests", self.so("show", "1").stdout)
        self.so("run", "--max", "5", reviewer="reviewer_fail")
        self.assertEqual(self.status(1), "question")
        self.assertIn("tried 3 times", self.so("show", "1").stdout)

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

    def test_reviewer_is_told_the_tests_already_passed(self):
        seen = Path(self.tmp.name, "review_prompt.txt")
        self.fake("reviewer_echo", f"""
            import sys, pathlib
            pathlib.Path({str(seen)!r}).write_text(sys.stdin.read())
            print("ok\\nVERDICT: PASS")
        """)
        self.init_and_add(test="echo 7 passed")
        self.so("run", "--max", "1", reviewer="reviewer_echo")
        self.assertEqual(self.status(1), "ready")
        prompt = seen.read_text()
        self.assertIn("PASSED", prompt)
        self.assertIn("7 passed", prompt)

    def test_failing_tests_skip_the_reviewer(self):
        seen = Path(self.tmp.name, "reviewer_ran")
        self.fake("reviewer_mark", f"""
            import sys, pathlib
            sys.stdin.read(); pathlib.Path({str(seen)!r}).touch()
            print("ok\\nVERDICT: PASS")
        """)
        self.init_and_add(test="false")
        self.so("run", "--max", "1", reviewer="reviewer_mark")
        self.assertEqual(self.status(1), "queued")
        self.assertFalse(seen.exists())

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
        self.assertIn("approve", out)



    # --- v0.2: deadlines ---

    def test_most_urgent_task_goes_first(self):
        self.so("init")
        self.so("add", "Later", "--done", "x")
        self.so("add", "Low", "--done", "x", "--priority", "low")
        self.so("add", "Soon", "--done", "x", "--due", "tomorrow")
        self.so("add", "Urgent", "--done", "x", "--priority", "high")
        self.assertIn("Soon", self.so("claim").stdout)
        self.assertIn("Urgent", self.so("claim").stdout)
        self.assertIn("Later", self.so("claim").stdout)

    def test_deadline_words_and_bad_deadlines(self):
        self.so("init")
        self.so("add", "a", "--done", "x", "--due", "friday")
        due = next(l for l in self.so("show", "1").stdout.splitlines() if l.startswith("due:"))
        self.assertRegex(due, r"due: \d{4}-\d{2}-\d{2}")
        r = self.so("add", "b", "--done", "x", "--due", "someday", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("deadline", r.stderr)

    # --- v0.2: staging lane ---

    def test_auto_land_puts_work_in_staging_not_main_then_ship(self):
        self.init_and_add(manual=False)
        self.so("run", "--max", "1")
        self.assertEqual(self.status(1), "landed")
        self.assertFalse((self.repo / "hello.txt").exists(), "main is untouched until you ship")
        staged = sh(["git", "show", "signoff/staging:hello.txt"], self.repo).stdout
        self.assertEqual(staged, "hello\n")
        self.assertIn("Shipped 1 task", self.so("ship").stdout)
        self.assertEqual(self.status(1), "shipped")
        self.assertEqual((self.repo / "hello.txt").read_text(), "hello\n")

    def test_later_tasks_build_on_landed_work(self):
        self.init_and_add(manual=False)
        self.so("add", "Second", "--done", "hello.txt still there")
        self.so("run", "--max", "1")
        wt = Path(self.so("claim").stdout.split("Work in: ")[1].strip())
        self.assertTrue((wt / "hello.txt").exists(), "task 2 starts from staging, which has task 1")

    def test_ship_refuses_dirty_checkout(self):
        self.init_and_add(manual=False)
        self.so("run", "--max", "1")
        (self.repo / "README.md").write_text("edited\n")
        r = self.so("ship", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("uncommitted", r.stderr)
        self.assertEqual(self.status(1), "landed")

    # --- v0.2: questions ---

    def test_builder_question_pauses_task_and_answer_resumes_it(self):
        self.init_and_add(manual=False)
        self.so("run", "--max", "1", builder="builder_question")
        self.assertEqual(self.status(1), "question")
        self.assertIn("uppercase", self.so("questions").stdout)
        self.so("answer", "1", "No, keep it lowercase")
        self.assertEqual(self.status(1), "queued")
        self.so("run", "--max", "1", builder="builder_echo")
        self.assertEqual(self.status(1), "landed")
        prompt = (Path(self.tmp.name) / "last_prompt.txt").read_text()
        self.assertIn("keep it lowercase", prompt)
        self.assertIn("Should hello be uppercase", prompt)

    def test_question_does_not_stop_other_tasks(self):
        self.init_and_add(manual=False)
        self.so("run", "--max", "1", builder="builder_question")
        self.so("add", "Other", "--done", "hello.txt exists")
        self.so("run", "--max", "1")
        self.assertEqual(self.status(1), "question")
        self.assertEqual(self.status(2), "landed")

    # --- v0.2: usage limits ---

    def test_usage_limit_requeues_without_using_an_attempt(self):
        self.init_and_add(manual=False)
        self.so("run", "--max", "3", builder="builder_limit")
        self.assertEqual(self.status(1), "queued")
        show = self.so("show", "1").stdout
        self.assertIn("attempts: 0", show)
        self.assertIn("usage limit", show)
        self.assertEqual(show.count("usage limit; will retry"), 1, "the run stops at the first limit")

    # --- v0.2: always-on runner + suggestions ---

    def test_daemon_works_queue_then_suggests_next_tasks(self):
        self.init_and_add(manual=False)
        out = self.so("daemon", "--interval", "0", "--cycles", "3").stdout
        self.assertEqual(self.status(1), "landed")
        self.assertIn("suggested 2 task(s)", out)
        self.assertEqual(self.status(2), "suggested")
        self.assertEqual(self.status(3), "suggested")
        self.assertFalse((self.repo / ".signoff/daemon.pid").exists())
        # suggestions wait for you; accepting queues them
        self.so("accept", "2")
        self.assertEqual(self.status(2), "queued")

    def test_daemon_does_not_resuggest_while_suggestions_wait(self):
        self.init_and_add(manual=False)
        self.so("daemon", "--interval", "0", "--cycles", "5")
        titles = [l for l in self.so("list", "--status", "suggested").stdout.splitlines()]
        self.assertEqual(len(titles), 2)

    def test_daemon_refuses_second_copy(self):
        self.init_and_add()
        self.so("drop", "1")
        env = dict(self.env, SIGNOFF_SUGGESTER_CMD=f"{sys.executable} {self.bin / 'planner_useless.py'}")
        first = subprocess.Popen([sys.executable, CLI, "daemon"], cwd=self.repo, env=env, stdout=subprocess.DEVNULL)
        try:
            pid = self.repo / ".signoff/daemon.pid"
            end = time.time() + 15
            while not (pid.exists() and pid.read_text() == str(first.pid)) and time.time() < end:
                time.sleep(0.05)
            r = self.so("daemon", "--interval", "0", "--cycles", "1", check=False)
            self.assertEqual(r.returncode, 1)
            self.assertIn("already going", r.stderr)
        finally:
            first.terminate(); first.wait()

    def test_daemon_resumes_half_done_build_after_crash(self):
        self.init_and_add(manual=False)
        self.so("claim")
        self.assertEqual(self.status(1), "building")
        self.so("daemon", "--interval", "0", "--cycles", "1")
        self.assertEqual(self.status(1), "landed")

    # --- v0.3: chat-bar planning ---

    def test_plan_splits_a_request_into_queued_tasks_with_deadline(self):
        self.so("init")
        out = self.so("plan", "Add a greeting", "--due", "tomorrow", suggester="planner").stdout
        self.assertIn("Add greet()", out)
        self.assertEqual(self.status(1), "queued")
        self.assertEqual(self.status(2), "queued")
        self.assertIn("priority: high", self.so("show", "1").stdout)
        self.assertRegex(self.so("show", "2").stdout, r"due: \d{4}-")

    def test_plan_falls_back_to_one_task(self):
        self.so("init")
        self.so("plan", "Make the README friendlier", suggester="planner_useless")
        show = self.so("show", "1").stdout
        self.assertIn("Make the README friendlier", show)
        self.assertIn("fully done", show)


class PanelServerTest(Base):
    """The panel's local API, run in-process."""

    def setUp(self):
        super().setUp()
        import importlib.machinery, importlib.util, json, threading, urllib.request
        self.json, self.urlreq = json, urllib.request
        loader = importlib.machinery.SourceFileLoader("signoff_mod", CLI)
        spec = importlib.util.spec_from_loader("signoff_mod", loader)
        self.m = importlib.util.module_from_spec(spec)
        loader.exec_module(self.m)
        self.so("init")
        self.old_env = dict(os.environ)
        os.environ.update(SIGNOFF_NOTIFY="0", SIGNOFF_POPUP="0",
                          SIGNOFF_SUGGESTER_CMD=f"{sys.executable} {self.bin / 'planner.py'}")
        self.q = self.m.Queue(self.repo)
        self.m.start_runner = lambda q: False   # don't spawn real runners from tests
        self.srv, self.token = self.m.make_server(self.q)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        os.environ.clear(); os.environ.update(self.old_env)
        super().tearDown()

    def call(self, path, body=None, token=True):
        req = self.urlreq.Request(self.base + path, method="POST" if body is not None else "GET",
                                  data=self.json.dumps(body).encode() if body is not None else None)
        if token:
            req.add_header("X-Signoff-Token", self.token)
        try:
            with self.urlreq.urlopen(req, timeout=10) as r:
                return r.status, self.json.loads(r.read() or b"{}")
        except self.urlreq.HTTPError as e:
            return e.code, self.json.loads(e.read() or b"{}")

    def test_page_loads_but_api_needs_token(self):
        with self.urlreq.urlopen(self.base + "/", timeout=10) as r:
            self.assertIn(b"Tell it what you want", r.read())
        self.assertEqual(self.call("/api/state", token=False)[0], 403)
        self.assertEqual(self.call("/api/plan", {"text": "x"}, token=False)[0], 403)
        code, state = self.call("/api/state")
        self.assertEqual(code, 200)
        self.assertEqual(state["project"], "repo")
        self.assertFalse(state["runner"]["on"])

    def test_state_groups_tasks_by_request(self):
        for t in ("Plan", "Build", "Test"):
            self.so("add", t, "--done", "x", "--goal", "Project build", "--due", "today")
        self.so("add", "Other", "--done", "x", "--goal", "Landing page")
        self.so("claim", "1")
        goals = self.call("/api/state")[1]["goals"]
        self.assertEqual(goals[0]["goal"], "Project build", "the request being worked on comes first")
        self.assertEqual([t["title"] for t in goals[0]["tasks"]], ["Plan", "Build", "Test"])
        self.assertEqual((goals[0]["done"], goals[0]["total"]), (0, 3))
        self.assertTrue(goals[0]["due"])
        self.assertEqual(goals[1]["title"], "Other", "a one-task request is titled by its task")

    def test_answer_question_from_panel(self):
        self.so("add", "Add hello", "--done", "hello.txt says hello")
        self.so("ask", "1", "Uppercase or lowercase?")
        state = self.call("/api/state")[1]
        self.assertEqual(state["questions"][0]["question"], "Uppercase or lowercase?")
        self.assertEqual(self.call("/api/answer", {"id": "1", "text": "lowercase"})[0], 200)
        self.assertEqual(self.status(1), "queued")
        self.assertEqual(self.call("/api/state")[1]["questions"], [])

    def test_answer_drop_gives_up(self):
        self.so("add", "Add hello", "--done", "x")
        self.so("ask", "1", "Really?")
        self.call("/api/answer", {"id": "1", "text": "drop"})
        self.assertEqual(self.status(1), "dropped")

    def test_accept_and_skip_suggestions(self):
        self.so("suggest")
        self.assertEqual(len(self.call("/api/state")[1]["suggested"]), 2)
        self.call("/api/accept", {"id": "1"})
        self.call("/api/drop", {"id": "2"})
        self.assertEqual(self.status(1), "queued")
        self.assertEqual(self.status(2), "dropped")

    def test_chat_bar_plans_in_background(self):
        import time
        code, _ = self.call("/api/plan", {"text": "Add a greeting", "due": "friday"})
        self.assertEqual(code, 200)
        for _ in range(50):
            st = self.call("/api/state")[1]
            if not st["planning"] and st["queued"]:
                break
            time.sleep(0.2)
        self.assertEqual([t["title"] for t in st["queued"]], ["Add greet()", "Test greet()"])

    def test_bad_input_is_a_clean_error(self):
        self.assertEqual(self.call("/api/plan", {"text": "  "})[0], 400)
        self.assertEqual(self.call("/api/plan", {"text": "x", "due": "someday"})[0], 400)
        self.assertEqual(self.call("/api/accept", {"id": "99"})[0], 400)
        self.assertEqual(self.call("/api/ship", {})[0], 400)


class ParallelTest(Base):
    """v0.4: the runner works on several tasks at once."""

    def timeline(self):
        rows = (Path(self.tmp.name) / "timeline.txt").read_text().split()
        return {(rows[i], rows[i + 1]): float(rows[i + 2]) for i in range(0, len(rows), 3)}

    def test_two_workers_build_at_the_same_time(self):
        self.so("init", "--workers", "2")
        self.so("add", "One", "--done", "t1.txt exists")
        self.so("add", "Two", "--done", "t2.txt exists")
        self.so("daemon", "--interval", "0", "--cycles", "2", builder="builder_slow")
        self.assertEqual(self.status(1), "landed")
        self.assertEqual(self.status(2), "landed")
        tl = self.timeline()
        self.assertLess(tl[("start", "2")], tl[("end", "1")], "task 2 started before task 1 finished")
        files = sh(["git", "ls-tree", "--name-only", "signoff/staging"], self.repo).stdout.split()
        self.assertIn("t1.txt", files)
        self.assertIn("t2.txt", files)

    def test_one_worker_builds_one_at_a_time(self):
        self.so("init", "--workers", "1")
        self.so("add", "One", "--done", "t1.txt exists")
        self.so("add", "Two", "--done", "t2.txt exists")
        self.so("daemon", "--interval", "0", "--cycles", "2", builder="builder_slow")
        tl = self.timeline()
        self.assertGreaterEqual(tl[("start", "2")], tl[("end", "1")])

    def test_parallel_conflict_is_rebuilt_and_both_land(self):
        self.so("init", "--workers", "2")
        self.so("add", "One", "--done", "shared.txt mentions task 1")
        self.so("add", "Two", "--done", "shared.txt mentions task 2")
        self.so("daemon", "--interval", "0", "--cycles", "3", builder="builder_same_file")
        self.assertEqual(self.status(1), "landed")
        self.assertEqual(self.status(2), "landed")
        history = self.so("show", "1").stdout + self.so("show", "2").stdout
        self.assertIn("overlaps work that landed first", history)
        self.assertEqual(sh(["git", "status", "--porcelain"], self.repo).stdout, "", "main checkout untouched")

    def test_workers_flag_overrides_config(self):
        self.so("init", "--workers", "1")
        out = self.so("daemon", "--interval", "0", "--cycles", "1", "--workers", "3").stdout
        self.assertIn("3 workers", out)

    def test_concurrent_adds_get_unique_ids(self):
        self.so("init")
        env = dict(self.env)
        procs = [subprocess.Popen([sys.executable, CLI, "add", f"Task {i}", "--done", "x"], cwd=self.repo,
                                  env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE) for i in range(8)]
        for pr in procs:
            pr.wait()
            self.assertEqual(pr.returncode, 0)
        files = sorted(p.name.split("-")[0] for p in (self.repo / ".signoff/tasks").glob("*.md"))
        self.assertEqual(files, [f"{i:03d}" for i in range(1, 9)])


class CombinedTest(Base):
    """Work that passes on its own must also pass once it's merged with everything else."""

    CHECK = "for f in test_*.py; do python3 -B $f || exit 1; done"

    def setUp(self):
        super().setUp()
        (self.repo / "shop.py").write_text("def price():\n    return 5\n")
        (self.repo / "test_shop.py").write_text("import shop\nassert shop.price() == 5\n")
        self.commit("shop")
        # Task 1 renames price() to cost(). Task 2 adds a cart that calls price(), and only
        # uses cost() once it's told about the failure. Each is fine alone; together they break.
        self.fake("builder_clash", f"""
            import sys, re, pathlib
            prompt = sys.stdin.read()
            tid = re.search(r"Task #(\\d+)", prompt).group(1)
            if tid == "1":
                pathlib.Path("shop.py").write_text("def cost():\\n    return 5\\n")
                pathlib.Path("test_shop.py").write_text("import shop\\nassert shop.cost() == 5\\n")
            else:
                pathlib.Path({self.tmp.name!r}, "cart_prompt.txt").write_text(prompt)
                name = "cost" if "combined test FAIL" in prompt else "price"
                pathlib.Path("cart.py").write_text(f"import shop\\ndef total(n):\\n    return shop.{{name}}() * n\\n")
                pathlib.Path("test_cart.py").write_text("import cart\\nassert cart.total(2) == 10\\n")
            print("done, all tests pass")
        """)
        # the same clash, but the cart is never fixed
        self.fake("builder_stubborn", """
            import sys, re, pathlib
            tid = re.search(r"Task #(\\d+)", sys.stdin.read()).group(1)
            if tid == "1":
                pathlib.Path("shop.py").write_text("def cost():\\n    return 5\\n")
                pathlib.Path("test_shop.py").write_text("import shop\\nassert shop.cost() == 5\\n")
            else:
                pathlib.Path("cart.py").write_text("import shop\\ndef total(n):\\n    return shop.price() * n\\n")
                pathlib.Path("test_cart.py").write_text("import cart\\nassert cart.total(2) == 10\\n")
            print("done, all tests pass")
        """)

    def commit(self, msg):
        sh(["git", "add", "-A"], self.repo, self.env)
        sh(["git", "commit", "-q", "-m", msg], self.repo, self.env)

    def head(self, ref="main"):
        return sh(["git", "rev-parse", ref], self.repo).stdout.strip()

    def clash(self, builder, *init):
        """Build both tasks from the same starting point, then review them one after the other."""
        self.so("init", "--test", self.CHECK, *init)
        self.so("add", "Rename price", "--done", "x")
        self.so("add", "Add cart", "--done", "x")
        for tid in ("1", "2"):
            wt = Path(self.so("claim", tid).stdout.split("Work in: ")[1].strip())
            env = dict(self.env)
            subprocess.run([sys.executable, str(self.bin / f"{builder}.py")], input=f"Task #{tid}",
                           cwd=wt, text=True, env=env, check=True, capture_output=True)
            sh(["git", "add", "-A"], wt, self.env)
            sh(["git", "commit", "-q", "-m", f"task {tid}"], wt, self.env)
            self.so("submit", tid, cwd=wt)

    def passes(self, ref):
        """Do the tests pass on a clean copy of this commit?"""
        copy = Path(self.tmp.name) / f"copy-{ref.replace('/', '-')}"
        sh(["git", "clone", "-q", str(self.repo), str(copy)], self.repo)
        sh(["git", "checkout", "-q", self.head(ref)], copy)
        return subprocess.run(self.CHECK, shell=True, cwd=copy, capture_output=True).returncode == 0

    def test_work_that_only_breaks_when_merged_never_reaches_staging(self):
        self.clash("builder_clash")
        self.so("review", "1")
        self.so("review", "2")
        self.assertEqual(self.status(1), "landed")
        self.assertEqual(self.status(2), "queued")
        self.assertIn("combined test FAIL", self.so("show", "2").stdout)
        self.assertTrue(self.passes("signoff/staging"))

    def test_builder_sees_the_combined_failure_and_fixes_it(self):
        self.clash("builder_clash")
        self.so("review", "1")
        self.so("review", "2")
        self.so("run", "--max", "1", builder="builder_clash")
        self.assertEqual(self.status(2), "landed")
        self.assertIn("has no attribute 'price'", Path(self.tmp.name, "cart_prompt.txt").read_text())
        self.so("ship")
        self.assertEqual(self.status(2), "shipped")
        self.assertTrue(self.passes("main"))

    def test_work_that_keeps_breaking_the_merge_asks_you(self):
        self.clash("builder_stubborn", "--max-attempts", "2")
        self.so("review", "1")
        self.so("review", "2")
        self.so("run", "--max", "5", builder="builder_stubborn")
        self.assertEqual(self.status(2), "question")
        self.assertTrue(self.passes("signoff/staging"))

    def break_main_under_staging(self):
        """Land the rename in staging while main gains a new use of the old name."""
        self.so("init", "--test", self.CHECK)
        self.so("add", "Rename price", "--done", "x")
        self.so("run", "--max", "1", builder="builder_clash")
        self.assertEqual(self.status(1), "landed")
        (self.repo / "test_new.py").write_text("import shop\nassert shop.price() == 5\n")
        self.commit("someone else's work")

    def test_ship_refuses_when_the_result_would_break_main(self):
        self.break_main_under_staging()
        before = self.head()
        r = self.so("ship", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("nothing shipped", r.stderr)
        self.assertEqual(self.head(), before)
        self.assertEqual(self.status(1), "landed")
        self.assertEqual(sh(["git", "status", "--porcelain"], self.repo).stdout, "")

    def test_a_fix_task_unblocks_a_refused_ship(self):
        self.break_main_under_staging()
        self.so("ship", check=False)
        self.fake("builder_fix", """
            import sys, pathlib
            sys.stdin.read()
            pathlib.Path("test_new.py").write_text("import shop\\nassert shop.cost() == 5\\n")
            print("done")
        """)
        self.so("add", "Fix the new test", "--done", "x")
        self.so("run", "--max", "1", builder="builder_fix")
        self.so("ship")
        self.assertEqual(self.status(2), "shipped")
        self.assertTrue(self.passes("main"))

    def test_a_landing_problem_stops_and_asks_instead_of_reviewing_forever(self):
        self.so("init", "--test", "true")
        self.so("add", "Add hello", "--done", "x")
        self.so("claim", "1")
        staging = self.repo / ".signoff/worktrees/staging"
        (staging / "hello.txt").write_text("in the way\n")  # blocks git from updating staging
        wt = self.repo / ".signoff/worktrees/001"
        (wt / "hello.txt").write_text("hello\n")
        sh(["git", "add", "-A"], wt, self.env)
        sh(["git", "commit", "-q", "-m", "hello"], wt, self.env)
        self.so("submit", "1", cwd=wt)
        self.so("review", "1")
        self.assertEqual(self.status(1), "needs-you")
        self.assertIn("couldn't land", self.so("show", "1").stdout)

    def test_approve_refuses_when_the_result_would_break_main(self):
        self.clash("builder_clash", "--no-auto-land")
        self.so("review", "1")
        self.so("review", "2")
        self.so("approve", "1")
        before = self.head()
        r = self.so("approve", "2", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("nothing merged", r.stderr)
        self.assertEqual(self.head(), before)
        self.assertEqual(self.status(2), "queued")
        self.assertTrue(self.passes("main"))

    def test_the_same_code_is_not_tested_twice(self):
        runs = Path(self.tmp.name) / "runs.txt"
        self.so("init", "--test", f"echo run >> {runs}")
        self.so("add", "Rename price", "--done", "x")
        self.so("run", "--max", "1", builder="builder_clash")
        self.so("ship")
        self.assertEqual(self.status(1), "shipped")
        self.assertEqual(runs.read_text().count("run"), 1)

    def test_scratch_copies_are_removed(self):
        self.clash("builder_clash")
        self.so("review", "1")
        self.so("review", "2")
        self.assertEqual(list((self.repo / ".signoff/worktrees").glob("check-*")), [])

    def test_the_queue_stays_usable_while_the_combined_test_runs(self):
        tmp = Path(self.tmp.name)
        self.so("init", "--test", "true")
        self.so("add", "Rename price", "--done", "x")
        self.so("run", "--max", "1", builder="builder_clash")
        (self.repo / "other.txt").write_text("main moved on\n")
        self.commit("other")
        waiter = self.fake("waiter", f"""
            import pathlib, sys, time
            tmp = pathlib.Path({self.tmp.name!r})
            (tmp / "started").touch()
            end = time.time() + 20
            while time.time() < end:
                if (tmp / "go").exists(): sys.exit(0)
                time.sleep(0.05)
            sys.exit(1)
        """)
        cfg = self.repo / ".signoff/config.json"
        cfg.write_text(cfg.read_text().replace('"test_cmd": "true"', f'"test_cmd": "{sys.executable} {waiter}"'))
        ship = subprocess.Popen([sys.executable, CLI, "ship"], cwd=self.repo, env=self.env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            for _ in range(200):
                if (tmp / "started").exists():
                    break
                time.sleep(0.05)
            self.assertTrue((tmp / "started").exists(), "ship never ran the tests")
            self.so("add", "Added meanwhile", "--done", "x")
        finally:
            (tmp / "go").touch()
            out, err = ship.communicate(timeout=60)
        self.assertEqual(ship.returncode, 0, err)
        self.assertEqual(self.status(1), "shipped")


class OpenAndAppTest(Base):
    """v0.5: opening a project sets everything up; the app launcher."""

    def setUp(self):
        super().setUp()
        import importlib.machinery, importlib.util
        loader = importlib.machinery.SourceFileLoader("signoff_mod2", CLI)
        spec = importlib.util.spec_from_loader("signoff_mod2", loader)
        self.m = importlib.util.module_from_spec(spec)
        loader.exec_module(self.m)
        self.old_env = dict(os.environ)
        os.environ["SIGNOFF_HOME"] = str(Path(self.tmp.name) / "home")

    def tearDown(self):
        os.environ.clear(); os.environ.update(self.old_env)
        super().tearDown()

    def test_detects_common_test_commands(self):
        d = Path(self.tmp.name)
        cases = {
            "node": ({"package.json": '{"scripts": {"test": "vitest run"}}'}, "npm test"),
            "nodeless": ({"package.json": '{"scripts": {"test": "echo \\"Error: no test specified\\" && exit 1"}}'}, ""),
            "rust": ({"Cargo.toml": "[package]"}, "cargo test"),
            "py": ({"test_x.py": ""}, "python3 -m unittest -q"),
            "pytest": ({"pyproject.toml": "[tool.pytest.ini_options]"}, "python3 -m pytest -q"),
            "make": ({"Makefile": "build:\n\ttrue\ntest:\n\ttrue\n"}, "make test"),
            "none": ({"README.md": "hi"}, ""),
        }
        for name, (files, want) in cases.items():
            root = d / name
            root.mkdir()
            for f, body in files.items():
                (root / f).write_text(body)
            self.assertEqual(self.m.detect_test_cmd(root), want, name)

    def test_open_project_sets_up_queue_once(self):
        (self.repo / "test_calc.py").write_text("")
        q = self.m.open_project(self.repo)
        cfg = q.config()
        self.assertEqual(cfg["test_cmd"], "python3 -m unittest -q")
        self.assertTrue(cfg["auto_land"])
        cfg["workers"] = 5; q.save_config(cfg)
        self.assertEqual(self.m.open_project(self.repo).config()["workers"], 5, "doesn't reset an existing queue")

    def test_open_project_from_a_subfolder_uses_repo_root(self):
        sub = self.repo / "src"; sub.mkdir()
        self.assertEqual(self.m.open_project(sub).root.resolve(), self.repo.resolve())

    def test_open_project_refuses_non_git_folder(self):
        plain = Path(self.tmp.name) / "plain"; plain.mkdir()
        with self.assertRaises(self.m.SignoffError) as e:
            self.m.open_project(plain)
        self.assertIn("isn't a git repository", str(e.exception))

    def test_last_project_is_remembered(self):
        self.assertIsNone(self.m.last_project())
        self.m.remember_project(self.repo)
        self.assertEqual(self.m.last_project(), self.repo)

    def test_app_launcher_is_a_runnable_bundle(self):
        app = self.m.install_app(Path(self.tmp.name) / "Signoff.app")
        script = app / "Contents/MacOS/Signoff"
        self.assertTrue(os.access(script, os.X_OK))
        body = script.read_text()
        self.assertIn(" open ", body)
        self.assertIn("export PATH=", body, "the app needs your PATH to find claude and codex")
        self.assertIn("<key>CFBundleExecutable</key><string>Signoff</string>", (app / "Contents/Info.plist").read_text())

    def test_brand_new_repo_without_commits(self):
        fresh = Path(self.tmp.name) / "fresh"; fresh.mkdir()
        sh(["git", "init", "-q", "-b", "main"], fresh)
        q = self.m.open_project(fresh)
        self.assertEqual(q.config()["base_branch"], "main")
        q.add("x", "y")
        with self.assertRaises(self.m.SignoffError) as e:
            self.m.claim(q)
        self.assertIn("first commit", str(e.exception))

    def test_switch_project_from_panel(self):
        import json, threading, urllib.request
        other = Path(self.tmp.name) / "other"; other.mkdir()
        sh(["git", "init", "-q", "-b", "main"], other)
        q = self.m.open_project(self.repo)
        opened = []
        self.m.spawn_open = lambda path: opened.append(Path(path))
        srv, token = self.m.make_server(q)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            def post(body):
                req = urllib.request.Request(f"http://127.0.0.1:{srv.server_address[1]}/api/switch", method="POST",
                                             data=json.dumps(body).encode(), headers={"X-Signoff-Token": token})
                try:
                    with urllib.request.urlopen(req, timeout=10) as r:
                        return r.status, json.loads(r.read())
                except urllib.error.HTTPError as e:
                    return e.code, json.loads(e.read())
            code, body = post({"path": str(other)})
            self.assertEqual((code, body.get("close")), (200, True))
            self.assertEqual(opened, [other])
            self.assertTrue((other / ".signoff/config.json").exists(), "the new project is set up")
            plain = Path(self.tmp.name) / "plain"; plain.mkdir()
            code, body = post({"path": str(plain)})
            self.assertEqual(code, 400)
            self.assertIn("git", body["error"])
        finally:
            srv.shutdown(); srv.server_close()


if __name__ == "__main__":
    unittest.main()
