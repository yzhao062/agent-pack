"""Exercise the independent reader without contacting either provider."""

import importlib.util
import io
import json
import os
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "skills/polish/scripts/readability.py"
SPEC = importlib.util.spec_from_file_location("readability", SCRIPT)
reader = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(reader)


class WorkflowTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which("bash"), "requires bash")
    def test_failed_read_does_not_stop_checks(self):
        polish = SCRIPT.parents[1]
        skill = (polish / "SKILL.md").read_text(encoding="utf-8")
        command = next(line for line in skill.splitlines() if "$polish/scripts/readability.py" in line)
        with tempfile.TemporaryDirectory() as tmp:
            passage = Path(tmp) / "draft"
            passage.write_text("A passage.")
            env = dict(os.environ, python=sys.executable, polish=str(polish), passage=str(passage))
            result = subprocess.run(["bash", "-ec", command + "\necho diagnostics"], cwd=tmp,
                                    env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("readability: skipped", result.stderr)
        self.assertEqual(result.stdout.strip(), "diagnostics")


class ReadabilityTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.registry = self.base / ".agent-config/repo"
        self.script = self.registry / "scripts/agent_models.py"
        for path in (self.script, self.registry / "user/agent-models.json"):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        self.enter_patch(Path, "cwd").return_value = self.base
        self.lookup = self.enter_patch(subprocess, "check_output")
        self.lookup.side_effect = ["example tier\n", "actual=example-resolved tier status=ok\n"]
        self.run = self.enter_patch(subprocess, "run")
        self.run.side_effect = self.answer
        self.stdout = self.enter_patch(sys, "stdout", io.StringIO())
        self.stderr = self.enter_patch(sys, "stderr", io.StringIO())

    def enter_patch(self, obj, name, *args):
        context = patch.object(obj, name, *args)
        self.addCleanup(context.stop)
        return context.start()

    def answer(self, command, **kwargs):
        if "-p" in command:
            return subprocess.CompletedProcess(command, 0, stdout=json.dumps({
                "session_id": command[command.index("--session-id") + 1],
                "subtype": "success", "is_error": False, "result": "清楚。\nPASS",
            }))
        Path(command[command.index("-o") + 1]).write_text("清楚。\nPASS", encoding="utf-8")
        return subprocess.CompletedProcess(command, 0)

    def call(self, coordinator, text="选段"):
        args = ["reader", "--coordinator", coordinator, "--audience", "editors"]
        with patch.object(sys, "argv", args), patch.object(sys, "stdin", io.StringIO(text)):
            return reader.main()

    def check_dispatch(self, family):
        self.run.assert_called_once()
        command = self.run.call_args.args[0]
        opts = self.run.call_args.kwargs
        self.assertEqual(command[0], family)
        self.assertNotIn("选段", " ".join(command))
        self.assertIn("选段", opts["input"])
        self.assertIn("editors", opts["input"])
        self.assertFalse(opts["cwd"].exists())
        self.assertGreater(opts["timeout"], 0)
        self.assertIn("example", command)
        resolve, actual = [call.args[0] for call in self.lookup.call_args_list]
        self.assertEqual(resolve, [sys.executable, str(self.script), "resolve",
                                   "--family", family, "--role", "reviewer"])
        self.assertEqual(actual[2:9], ["actual", "--family", family, "--expect-model",
                                      "example", "--expect-effort", "tier"])
        self.assertEqual(self.stdout.getvalue(), "清楚。\nPASS\n")
        return command, opts, actual

    def test_codex_writes_claude_reads(self):
        with patch.dict(os.environ, CLAUDECODE="1", CLAUDE_CODE_EFFORT_LEVEL="other"):
            self.assertEqual(self.call("codex"), 0)
        command, opts, actual = self.check_dispatch("claude")
        self.assertEqual(command[command.index("--tools") + 1], "")
        self.assertIn("--strict-mcp-config", command)
        self.assertNotIn("CLAUDECODE", opts["env"])
        self.assertEqual(opts["env"]["CLAUDE_CODE_EFFORT_LEVEL"], "tier")
        self.assertEqual(actual[-2:], ["--session-id", command[command.index("--session-id") + 1]])

    def test_claude_writes_codex_reads(self):
        self.assertEqual(self.call("claude"), 0)
        command, opts, actual = self.check_dispatch("codex")
        self.assertIn("--ephemeral", command)
        self.assertIn("--ignore-user-config", command)
        self.assertEqual(command[command.index("--sandbox") + 1], "read-only")
        self.assertIn('model_reasoning_effort="tier"', command)
        self.assertEqual(actual[-2:], ["--stderr-file", opts["stderr"].name])

    def test_binary_and_registry_overrides_keep_the_callers_base_directory(self):
        for coordinator, variable, binary in [
            ("codex", "CLAUDE_BIN", "tools/custom-claude"),
            ("claude", "CODEX_BIN", "custom-codex"),
            ("claude", "CODEX_BIN", " ~/bin/custom-codex "),
        ]:
            with self.subTest(coordinator=coordinator), patch.dict(
                os.environ, {variable: binary, "AGENT_MODELS_FILE": "configs/models.json"}
            ):
                self.lookup.reset_mock()
                self.lookup.side_effect = ["example tier", "actual=example tier status=ok"]
                self.assertEqual(self.call(coordinator), 0)
                command = self.run.call_args.args[0]
                expected = os.path.expanduser(binary.strip())
                self.assertEqual(command[0], os.path.abspath(expected) if "/" in expected else expected)
                self.assertNotEqual(self.run.call_args.kwargs["cwd"], self.base)
                for call in self.lookup.call_args_list:
                    self.assertIsNone(call.kwargs.get("cwd"))

    def test_unknown_or_mismatched_model_cannot_supply_advice(self):
        for status in ("unknown", "mismatch", "ok\nstatus=mismatch"):
            with self.subTest(status=status):
                self.lookup.side_effect = ["example tier", "actual=example tier status=" + status]
                self.assertEqual(self.call("claude"), 1)
                self.assertEqual(self.stdout.getvalue(), "")

    def test_timeout_no_retry(self):
        self.run.side_effect = subprocess.TimeoutExpired("claude", 120)
        self.assertEqual(self.call("codex"), 1)
        self.run.assert_called_once()
        self.assertEqual(self.stdout.getvalue(), "")

    def test_error_envelope_is_not_advice(self):
        def failed_answer(command, **kwargs):
            result = self.answer(command, **kwargs)
            reply = json.loads(result.stdout)
            reply.update(is_error=True, result="not advice")
            result.stdout = json.dumps(reply)
            return result

        self.run.side_effect = failed_answer
        self.assertEqual(self.call("codex"), 1)
        self.assertIn("did not return a successful result", self.stderr.getvalue())
        self.assertEqual(self.stdout.getvalue(), "")

    def test_missing_registry(self):
        self.script.unlink()
        self.assertEqual(self.call("codex"), 1)
        self.run.assert_not_called()

    def test_source_pair_when_consumer_pair_is_incomplete(self):
        (self.registry / "user/agent-models.json").unlink()
        script = self.base / "scripts/agent_models.py"
        script.parent.mkdir()
        script.touch()
        (self.base / "user").mkdir()
        (self.base / "user/agent-models.json").touch()
        self.assertEqual(reader.resolver(), [sys.executable, str(script)])

    def test_vendor_failure_does_not_echo_passage(self):
        self.run.side_effect = None
        self.run.return_value = subprocess.CompletedProcess("claude", 1, stdout="Not logged in: 选段")
        self.assertEqual(self.call("codex"), 1)
        self.assertIn("login required", self.stderr.getvalue())
        self.assertNotIn("选段", self.stderr.getvalue())
        self.assertEqual(self.stdout.getvalue(), "")
        self.run.assert_called_once()

    def test_echoed_passage_is_not_an_error_category(self):
        def echo(command, **kwargs):
            print(kwargs["input"], file=kwargs["stderr"])
            print("network failure", file=kwargs["stderr"])
            return subprocess.CompletedProcess(command, 1, stdout="")

        self.run.side_effect = echo
        self.assertEqual(self.call("claude", "We set a quota."), 1)
        self.assertIn("CLI error", self.stderr.getvalue())
        self.assertNotIn("quota", self.stderr.getvalue())

    def test_registry_failure_skips_reader(self):
        self.lookup.side_effect = subprocess.CalledProcessError(1, "resolve")
        self.assertEqual(self.call("claude"), 1)
        self.run.assert_not_called()
        self.assertEqual(self.stdout.getvalue(), "")

    def test_empty_passage(self):
        with self.assertRaises(SystemExit):
            self.call("codex", "   ")
        self.lookup.assert_not_called()
        self.run.assert_not_called()
