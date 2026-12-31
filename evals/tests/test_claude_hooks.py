import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
HOOKS_DIR = REPO / "hooks" / "claude"
PRETOOL = HOOKS_DIR / "pretool_guard.py"
STOP = HOOKS_DIR / "stop_check.py"
SNIPPET = HOOKS_DIR / "settings.snippet.json"


def run_hook(script: Path, raw_input: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(script)],
        input=raw_input,
        capture_output=True,
        text=True,
        check=False,
    )


class ClaudeHooksTests(unittest.TestCase):
    def test_settings_snippet_matches_claude_hook_contract(self):
        data = json.loads(SNIPPET.read_text())
        hooks = data["hooks"]
        pre = hooks["PreToolUse"]
        self.assertTrue(pre and isinstance(pre[0].get("matcher"), str) and pre[0]["matcher"])
        self.assertIn("pretool_guard.py", pre[0]["hooks"][0]["command"])
        stop = hooks["Stop"]
        self.assertTrue(stop)
        self.assertNotIn("matcher", stop[0])
        self.assertIn("stop_check.py", stop[0]["hooks"][0]["command"])

    def test_pretool_blocks_force_push_and_protected_edits(self):
        blocked_commands = (
            "git push --force",
            "git push -f origin main",
            "git push --force-with-lease",
            "git push --force-with-lease=main",
            "git push --force-if-includes",
            "git -C repo push -uf origin main",
            "git push origin +main",
            "git push origin -- +HEAD:main",
            "echo ok && git push -f",
            "echo ok; git push --force origin main",
            "echo ok\ngit push -f",
            "echo ok;\ngit push -f",
            "true\r\ngit push --force",
            "(git push -f origin main)",
            "true && (git push -f)",
            "echo $(git push -f)",
            "git push -o ci.variable=k=v origin +main",
            "sudo -u root git push -f origin main",
            "env -u FOO git push --force",
        )
        for cmd in blocked_commands:
            with self.subTest(cmd=cmd):
                proc = run_hook(PRETOOL, json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}}))
                self.assertEqual(proc.returncode, 2, f"expected block for {cmd!r}, got {proc.returncode}")
                self.assertEqual(proc.stdout, "")
                self.assertTrue(proc.stderr.strip())

        blocked_edits = (
            {"tool_name": "Edit", "tool_input": {"file_path": "USER.md"}},
            {"tool_name": "Edit", "tool_input": {"file_path": "user.md"}},
            {"tool_name": "Write", "tool_input": {"file_path": "/tmp/proj/USER.md"}},
            {"tool_name": "MultiEdit", "tool_input": {"edits": [{"file_path": "USER.md"}]}},
            {"tool_name": "Write", "tool_input": {"file_path": ".env"}},
            {"tool_name": "Write", "tool_input": {"file_path": ".ENV"}},
            {"tool_name": "Write", "tool_input": {"file_path": ".env.production"}},
            {"tool_name": "Edit", "tool_input": {"file_path": "certs/server.key"}},
            {"tool_name": "Edit", "tool_input": {"file_path": "certs/server.KEY"}},
            {"tool_name": "Write", "tool_input": {"file_path": "tls.pem"}},
            {"tool_name": "Write", "tool_input": {"file_path": "CREDENTIALS.JSON"}},
            {"tool_name": "NotebookEdit", "tool_input": {"notebook_path": "id_ed25519"}},
        )
        for payload in blocked_edits:
            with self.subTest(payload=payload):
                proc = run_hook(PRETOOL, json.dumps(payload))
                self.assertEqual(proc.returncode, 2)
                self.assertEqual(proc.stdout, "")
                self.assertTrue(proc.stderr.strip())

    def test_pretool_allows_safe_commands_edits_reads_and_bad_json(self):
        allowed_payloads = (
            {"tool_name": "Bash", "tool_input": {"command": "git push origin main"}},
            {"tool_name": "Bash", "tool_input": {"command": "git push -ofoo origin main"}},
            {"tool_name": "Bash", "tool_input": {"command": "git push -o +foo origin main"}},
            {"tool_name": "Bash", "tool_input": {"command": "git push --push-option=+foo origin main"}},
            {"tool_name": "Bash", "tool_input": {"command": "command -v git push -f"}},
            {"tool_name": "Bash", "tool_input": {"command": "git status"}},
            {"tool_name": "Bash", "tool_input": {"command": 'echo "git push --force"'}},
            {"tool_name": "Bash", "tool_input": {"command": 'git commit -m "avoid git push -f"'}},
            {"tool_name": "Edit", "tool_input": {"file_path": "README.md"}},
            {"tool_name": "Write", "tool_input": {"file_path": ".env.example"}},
            {"tool_name": "Write", "tool_input": {"file_path": ".env.sample"}},
            {"tool_name": "Write", "tool_input": {"file_path": ".env.template"}},
            {"tool_name": "Read", "tool_input": {"file_path": "USER.md"}},
        )
        for payload in allowed_payloads:
            with self.subTest(payload=payload):
                proc = run_hook(PRETOOL, json.dumps(payload))
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(proc.stdout, "")

        malformed = run_hook(PRETOOL, "{not valid json")
        self.assertEqual(malformed.returncode, 0)
        self.assertEqual(malformed.stdout, "")

    def test_stop_check_blocks_whitespace_errors_and_breaks_loops(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.email", "test@example.invalid"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.name", "Test"], cwd=repo, check=True)
            target = repo / "note.txt"
            target.write_text("clean\n")
            subprocess.run(["git", "add", "note.txt"], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-qm", "init"], cwd=repo, check=True)

            clean = run_hook(STOP, json.dumps({"cwd": str(repo)}))
            self.assertEqual(clean.returncode, 0)
            self.assertEqual(clean.stdout, "")

            # Introduce trailing whitespace so `git diff --check` fails.
            target.write_text("dirty   \n")
            dirty = run_hook(STOP, json.dumps({"cwd": str(repo)}))
            self.assertEqual(dirty.returncode, 0)
            data = json.loads(dirty.stdout)
            self.assertEqual(data["decision"], "block")
            self.assertTrue(data["reason"].strip())

            loop_guard = run_hook(STOP, json.dumps({"cwd": str(repo), "stop_hook_active": True}))
            self.assertEqual(loop_guard.returncode, 0)
            self.assertEqual(loop_guard.stdout, "")

            non_git = Path(tmp) / "plain"
            non_git.mkdir()
            outside = run_hook(STOP, json.dumps({"cwd": str(non_git)}))
            self.assertEqual(outside.returncode, 0)
            self.assertEqual(outside.stdout, "")


if __name__ == "__main__":
    unittest.main()
