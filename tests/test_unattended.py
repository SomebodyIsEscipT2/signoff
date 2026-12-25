"""What happens when nobody is watching: limits, outages, hangs, crashes and waiting work."""
import json
import os
import signal
import subprocess
import sys
import time
import unittest
from pathlib import Path

from test_signoff import CLI, Base, sh


class Unattended(Base):
    def config(self, **changes):
        path = self.repo / ".signoff/config.json"
        path.write_text(json.dumps(dict(json.loads(path.read_text()), **changes)))

    def crashing_builder(self, stdout="", stderr=""):
        self.fake("builder_dies", f"""
            import sys; sys.stdin.read(); print({stdout!r}); print({stderr!r}, file=sys.stderr); sys.exit(1)
        """)

    def two_tasks(self):
        self.so("init")
        self.so("add", "One", "--done", "d")
        self.so("add", "Two", "--done", "d")

    def git(self, *args, cwd=None):
        return sh(["git", *args], cwd or self.repo, self.env).stdout

    # --- stop for problems that hit every task ---

    def test_real_limit_messages_pause_instead_of_using_up_the_queue(self):
        self.two_tasks()
        for out, err in [("You've hit your session limit · resets 3am (America/Chicago)", ""),
                         ("You've hit your limit · resets Dec 27, 3am", ""),
                         ("You’ve hit your weekly limit", ""),
                         ("", "ERROR: You've hit your usage limit. Upgrade to Pro, or try again at 3:12 PM."),
                         ("API Error: 429 rate_limit_error", "")]:
            with self.subTest(out or err):
                self.crashing_builder(out, err)
                self.so("run", builder="builder_dies")
                self.assertEqual([self.status(1), self.status(2)], ["queued", "queued"])

    def test_no_internet_or_signed_out_pauses_too(self):
        self.two_tasks()
        for text, reason in [("API Error: Unable to connect to API (ENOTFOUND)", "connection"),
                             ("API Error: 529 Overloaded", "connection"),
                             ("ERROR: stream disconnected before completion: error sending request", "connection"),
                             ("Not logged in · Please run /login", "signed in")]:
            with self.subTest(text):
                self.crashing_builder(text)
                self.so("run", builder="builder_dies")
                self.assertEqual([self.status(1), self.status(2)], ["queued", "queued"])
                self.assertIn(reason, self.so("show", "1").stdout)

    def test_a_crash_in_a_task_about_rate_limits_is_not_a_plan_limit(self):
        self.so("init")
        self.so("add", "Rate limiting", "--done", "429 too many requests after 5 tries")
        self.fake("builder_dies", """
            import sys; print(sys.stdin.read()); print("Added the rate limit.\\nran 4 checks\\nok\\nsegfault"); sys.exit(1)
        """)
        self.so("run", builder="builder_dies")
        self.assertEqual(self.status(1), "needs-you")

    # --- hangs ---

    def test_a_hung_test_command_is_stopped_with_everything_it_started(self):
        mark = Path(self.tmp.name) / "still-running"
        self.init_and_add(test=f"(sleep 4; touch '{mark}') & sleep 30")
        self.config(timeout_minutes=1 / 60)
        start = time.time()
        self.so("run", "--max", "1")
        self.assertLess(time.time() - start, 4)
        self.assertIn("timed out", self.so("show", "1").stdout)
        time.sleep(4)
        self.assertFalse(mark.exists(), "the test's background process kept running")

    def test_stopping_the_runner_stops_its_agents(self):
        mark = Path(self.tmp.name) / "agent-finished"
        started = Path(self.tmp.name) / "agent-started"
        self.fake("builder_long", f"""
            import sys, time, pathlib
            sys.stdin.read(); pathlib.Path({str(started)!r}).touch(); time.sleep(4); pathlib.Path({str(mark)!r}).touch()
        """)
        self.init_and_add()
        env = dict(self.env, SIGNOFF_BUILDER_CMD=f"{sys.executable} {self.bin / 'builder_long.py'}")
        p = subprocess.Popen([sys.executable, CLI, "daemon"], cwd=self.repo, env=env,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            end = time.time() + 15
            while not started.exists() and time.time() < end:
                time.sleep(0.05)
            self.assertTrue(started.exists())
            p.send_signal(signal.SIGTERM)
            p.wait(timeout=3)
            time.sleep(4.5)
            self.assertFalse(mark.exists(), "the agent kept working after the runner was stopped")
            self.assertFalse((self.repo / ".signoff/daemon.pid").exists())
        finally:
            if p.poll() is None:
                p.kill(); p.wait()

    def test_test_output_that_is_not_text_does_not_break_a_task(self):
        self.init_and_add(test="printf '\\377\\376'")
        self.so("run", "--max", "1")
        self.assertEqual(self.status(1), "ready")

    # --- the runner ---

    def test_an_old_pid_now_used_by_another_program_does_not_block_the_runner(self):
        self.init_and_add(manual=False)
        other = subprocess.Popen(["sleep", "30"])
        try:
            (self.repo / ".signoff/daemon.pid").write_text(str(other.pid))
            self.so("daemon", "--interval", "0", "--cycles", "1")
            self.assertEqual(self.status(1), "landed")
        finally:
            other.kill(); other.wait()

    def test_a_staging_conflict_is_reported_once_with_how_to_fix_it(self):
        self.so("init")
        self.so("add", "First", "--done", "d")
        self.so("run", "--max", "1")  # hello.txt lands in staging
        (self.repo / "hello.txt").write_text("mine\n")
        self.git("add", "."); self.git("commit", "-qm", "mine")
        self.so("add", "Second", "--done", "d")
        out = self.so("daemon", "--interval", "0", "--cycles", "5").stdout
        self.assertEqual(out.count("problem:"), 1, out)
        self.assertIn("git merge main", out)
        self.assertNotIn("suggested", out)
        self.assertEqual(self.status(2), "queued")

    # --- your decisions stick ---

    def test_work_already_in_staging_cannot_be_dropped(self):
        self.init_and_add(manual=False)
        self.so("run", "--max", "1")
        r = self.so("drop", "1", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("already in signoff/staging", r.stderr)
        self.assertEqual(self.status(1), "landed")

    def test_a_task_dropped_while_it_is_being_built_stays_dropped(self):
        for name, ending in [("limit", "print('usage limit reached'); sys.exit(1)"), ("done", "print('done')")]:
            with self.subTest(name):
                self.fake("builder_dropped", f"""
                    import sys, re, subprocess
                    tid = re.search(r"Task #(\\d+)", sys.stdin.read()).group(1)
                    subprocess.run([sys.executable, {CLI!r}, "drop", tid], cwd={str(self.repo)!r}, check=True)
                    {ending}
                """)
                self.so("init")
                self.so("add", name, "--done", "d")
                r = self.so("run", "--max", "1", builder="builder_dropped")
                tid = 1 if name == "limit" else 2
                self.assertEqual(self.status(tid), "dropped", r.stdout + r.stderr)

    # --- what you wrote is what the agents get ---

    def test_headings_inside_a_task_are_kept(self):
        self.so("init")
        goal, done = "Rework it\n## History\nkeep this", "## Checklist\n- works\n## Goal\n- fast"
        self.so("add", "Notes", "--done", done, "--goal", goal)
        self.so("run", "--max", "1", builder="builder_nothing")
        t = json.loads(self.so("show", "1", "--json").stdout)
        self.assertEqual((t["goal"], t["done_when"]), (goal, done))

    def test_a_line_break_in_a_title_cannot_change_the_task(self):
        self.so("init")
        self.so("add", "Tidy up\nstatus: landed", "--done", "d")
        self.assertEqual(self.status(1), "queued")
        self.assertIn("Tidy up status: landed", self.so("list").stdout)

    # --- steps that build on each other ---

    def test_planned_steps_wait_for_the_step_before(self):
        self.so("init")
        self.so("plan", "greeting")
        self.fake("builder_steps", """
            import sys, re, time, pathlib
            tid = int(re.search(r"Task #(\\d+)", sys.stdin.read()).group(1))
            time.sleep(0.5)
            if tid == 2 and not pathlib.Path("step1.txt").exists(): sys.exit("step 1 is missing")
            pathlib.Path(f"step{tid}.txt").write_text("x"); print("done")
        """)
        self.so("daemon", "--interval", "0", "--cycles", "2", builder="builder_steps")
        self.assertEqual([self.status(1), self.status(2)], ["landed", "landed"])

    def test_builder_and_reviewer_know_a_task_is_only_one_step(self):
        self.so("init")
        self.so("plan", "greeting please")
        for role in ("builder", "reviewer"):
            self.fake(f"{role}_saves", f"""
                import sys, pathlib
                pathlib.Path({str(self.tmp.name)!r}, "{role}.txt").write_text(sys.stdin.read())
                pathlib.Path("hello.txt").write_text("x") if "{role}" == "builder" else None
                print("VERDICT: PASS")
            """)
        self.so("run", "--max", "1", builder="builder_saves", reviewer="reviewer_saves")
        for role in ("builder", "reviewer"):
            prompt = (Path(self.tmp.name) / f"{role}.txt").read_text()
            self.assertIn("only this step", prompt)
            self.assertIn("#2 Add a license badge", prompt)
            self.assertNotIn("Goal:\ngreeting please", prompt)
            self.assertIn("greeting please", prompt)

    def test_a_task_on_its_own_is_not_called_a_step(self):
        self.init_and_add()
        self.so("run", "--max", "1", builder="builder_echo")
        self.assertNotIn("only this step", (Path(self.tmp.name) / "last_prompt.txt").read_text())

    def test_when_nothing_changed_you_are_told_why(self):
        self.fake("builder_already", "import sys; sys.stdin.read(); print('hello.txt was already there.')")
        self.init_and_add()
        self.so("run", "--max", "1", builder="builder_already")
        self.assertEqual(self.status(1), "needs-you")
        self.assertIn("hello.txt was already there", self.so("show", "1").stdout)

    def test_a_waiting_step_does_not_hold_up_other_work_and_a_dropped_one_lets_go(self):
        self.so("init")
        self.so("add", "Step 1", "--done", "d")
        self.so("add", "Step 2", "--done", "d", "--after", "1", "--priority", "high")
        self.so("add", "Other", "--done", "d")
        self.so("ask", "1", "Which colour?")
        out = self.so("daemon", "--interval", "0", "--cycles", "4").stdout
        self.assertEqual([self.status(2), self.status(3)], ["queued", "landed"])
        self.assertNotIn("suggested", out)
        self.assertIn("waiting for #1", self.so("list").stdout)
        self.so("drop", "1")
        self.so("run", "--max", "1", builder="builder_echo")
        self.assertIn("Task #2", (Path(self.tmp.name) / "last_prompt.txt").read_text())

    def test_after_must_name_a_real_task(self):
        self.so("init")
        r = self.so("add", "Step", "--done", "d", "--after", "9", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("no task #9", r.stderr)


del Base  # imported for its helpers; it has no tests of its own

if __name__ == "__main__":
    unittest.main()
