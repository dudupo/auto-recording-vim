"""Launcher policy and recorder CLI contracts; no interactive terminal required."""

from contextlib import ExitStack, redirect_stdout
import io
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "python"))
import vim_recording


class LauncherTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory(
            prefix="vim-launcher-")))
        self.project = self.root / "lattice study's project"
        self.project.mkdir()
        self.child = self.project / "src" / "lwe"
        self.child.mkdir(parents=True)
        self.stack.enter_context(patch.dict(os.environ))
        for key in ("VIMREC_PROJECT_ROOT", "VIMREC_SESSION_FILE", "VIMREC_HISTORY_FILE"):
            os.environ.pop(key, None)

    def marker(self, directory, policy):
        (directory / ".lvimrc").write_text(f'" vimrec: {policy}\n')

    def test_discovers_marked_project_from_nested_directory(self):
        self.marker(self.project, "on")
        self.assertEqual(vim_recording.find_project(self.child), (self.project, "on"))

    def test_nearest_explicit_policy_overrides_parent_and_unrelated_config(self):
        self.marker(self.project, "on")
        intermediate = self.child.parent
        (intermediate / ".lvimrc").write_text("setlocal expandtab\n")
        self.assertEqual(vim_recording.find_project(self.child), (self.project, "on"))
        self.marker(intermediate, "off")
        self.assertEqual(vim_recording.find_project(self.child), (intermediate, "off"))
        # Also exercise CRLF and a marker without a terminating newline.
        (self.child / ".lvimrc").write_bytes(b'setlocal tabstop=4\r\n" vimrec: on')
        self.assertEqual(vim_recording.find_project(self.child), (self.child, "on"))

    def test_unrelated_lvimrc_does_not_enable_recording(self):
        (self.project / ".lvimrc").write_text("setlocal shiftwidth=4\n")
        self.assertEqual(vim_recording.find_project(self.child), (self.project, "unset"))

    def test_active_root_is_preserved_after_directory_changes(self):
        unrelated = self.root / "other project"
        unrelated.mkdir()
        self.marker(unrelated, "on")
        with patch.dict(os.environ, {"VIMREC_PROJECT_ROOT": str(self.project)}):
            self.assertEqual(vim_recording.recording_root(unrelated), self.project)

    def test_unmarked_launch_uses_plain_editor_without_looking_up_recorder(self):
        (self.project / ".lvimrc").write_text("setlocal expandtab\n")
        editor = str(self.root / "bin with spaces" / "vim")
        args = ["-p", "space name.py", "apostrophe's.py"]
        with patch.object(vim_recording.Path, "cwd", return_value=self.child), \
                patch.object(vim_recording, "executable", return_value=editor) as lookup, \
                patch.object(vim_recording.subprocess, "run",
                             return_value=subprocess.CompletedProcess([], 23)) as run:
            self.assertEqual(vim_recording.record(args, force=False), 23)
        lookup.assert_called_once_with("vim")
        run.assert_called_once_with([editor, *args])

    def test_active_session_does_not_start_a_nested_recorder(self):
        self.marker(self.project, "on")
        editor = str(self.root / "vim")
        with patch.dict(os.environ, {"VIMREC_SESSION_FILE": "/active.cast.part"}), \
                patch.object(vim_recording.Path, "cwd", return_value=self.child), \
                patch.object(vim_recording, "executable", return_value=editor) as lookup, \
                patch.object(vim_recording.subprocess, "run",
                             return_value=subprocess.CompletedProcess([], 0)) as run:
            self.assertEqual(vim_recording.record(["lwe.py"], force=True), 0)
        lookup.assert_called_once_with("vim")
        run.assert_called_once_with([editor, "lwe.py"])

    def exercise_recording(self, help_text, *, force=False):
        editor = str(self.root / "tools with 'quotes' and spaces" / "vim")
        recorder = str(self.root / "tools with spaces" / "asciinema")
        args = ["-p", "lwe.py", "space name.py", "apostrophe's.py", 'double"quote.py',
                "$(printf must-not-expand).py", "`printf must-not-expand`.py",
                "line\nbreak.py", "עברית.py", ""]
        calls = []

        def run(command, **kwargs):
            calls.append((command, kwargs))
            if command == [recorder, "rec", "--help"]:
                return subprocess.CompletedProcess(command, 0, help_text, "")
            self.assertEqual(command[:2], [recorder, "rec"])
            command_index = command.index("-c")
            # The recorder parses this single argument as a shell command.
            self.assertEqual(shlex.split(command[command_index + 1]), [editor, *args])
            session = Path(command[-1])
            self.assertEqual(session.parent, self.project)
            self.assertEqual(session.suffixes[-2:], [".cast", ".part"])
            env = kwargs["env"]
            self.assertEqual(env["VIMREC_PROJECT_ROOT"], str(self.project))
            self.assertEqual(env["VIMREC_SESSION_FILE"], str(session))
            self.assertEqual(env["VIMREC_HISTORY_FILE"], str(self.project / "vim-history.cast"))
            session.write_text(json.dumps({"version": 2, "width": 80, "height": 24})
                               + '\n[0.1,"o","sample"]\n')
            return subprocess.CompletedProcess(command, 0)

        with patch.object(vim_recording.Path, "cwd", return_value=self.child), \
                patch.object(vim_recording, "executable",
                             side_effect=lambda name: {"vim": editor, "asciinema": recorder}[name]), \
                patch.object(vim_recording.subprocess, "run", side_effect=run), \
                redirect_stdout(io.StringIO()):
            self.assertEqual(vim_recording.record(args, force=force), 0)
        self.assertEqual(len(calls), 2)
        self.assertEqual(len(list(self.project.glob("vim-session-*.cast"))), 1)
        self.assertEqual(list(self.project.glob("*.cast.part")), [])
        self.assertTrue((self.project / "vim-history.cast").is_file())
        return calls[1][0]

    def test_asciinema_2_omits_unsupported_options_and_preserves_argv(self):
        self.marker(self.project, "on")
        command = self.exercise_recording("usage: rec [-c COMMAND] [--stdin] FILENAME")
        self.assertNotIn("--return", command)
        self.assertNotIn("--output-format", command)

    def test_supported_recorder_requests_v2_output_and_exit_status(self):
        self.marker(self.project, "on")
        command = self.exercise_recording("rec --return --output-format FORMAT -c COMMAND FILE")
        self.assertIn("--return", command)
        self.assertEqual(command[command.index("--output-format") + 1], "asciicast-v2")

    def test_force_records_despite_off_marker(self):
        self.marker(self.project, "off")
        command = self.exercise_recording("rec -c COMMAND FILENAME", force=True)
        self.assertEqual(command[1], "rec")

    def test_cli_delimiter_preserves_vim_options_and_force_is_launcher_only(self):
        vim_args = ["-p", "space name.py", "+set number", "--", "-filename"]
        for force_args, force in [([], False), (["--force"], True)]:
            with self.subTest(force=force), \
                    patch.object(sys, "argv", ["vim_recording.py", "record", *force_args,
                                               "--", *vim_args]), \
                    patch.object(vim_recording, "record", return_value=19) as record:
                self.assertEqual(vim_recording.main(), 19)
                record.assert_called_once_with(vim_args, force)


if __name__ == "__main__":
    unittest.main()
