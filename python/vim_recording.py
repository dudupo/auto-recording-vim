#!/usr/bin/env python3
"""Record Vim sessions and manage a project's cumulative asciicast."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import uuid

from cast_merge import CastMergeError, append_casts, validate_cast


def find_project(directory: Path):
    """Return (root, policy), following the nearest explicit .lvimrc marker."""
    directory = directory.resolve()
    nearest_config = None
    for parent in (directory, *directory.parents):
        config = parent / ".lvimrc"
        if not config.is_file():
            continue
        if nearest_config is None:
            nearest_config = parent
        # The markers are ASCII. Other settings/comments may use a different
        # encoding, so do not decode the entire configuration as UTF-8.
        with config.open("rb") as stream:
            for number, line in enumerate(stream):
                if number == 0:
                    if line.startswith((b"\xff\xfe", b"\xfe\xff", b"\x00\x00\xfe\xff")):
                        raise ValueError(
                            f"{config}: UTF-16/UTF-32 configuration is not supported; "
                            "save this .lvimrc as UTF-8 to read its recording marker"
                        )
                    line = line.removeprefix(b"\xef\xbb\xbf")
                marker = line.rstrip(b"\r\n")
                if marker == b'" vimrec: on':
                    return parent, "on"
                if marker == b'" vimrec: off':
                    return parent, "off"
    return nearest_config, "unset"


def executable(name: str) -> str:
    path = shutil.which(name)
    if path is None:
        raise ValueError(f"{name} was not found on PATH")
    return str(Path(path).resolve())


def recording_root(directory: Path) -> Path:
    # The launcher's root remains fixed if :cd is used during a session.
    active_root = os.environ.get("VIMREC_PROJECT_ROOT")
    if active_root:
        root = Path(active_root).resolve()
        if not root.is_dir():
            raise ValueError(f"the active project directory no longer exists: {root}")
        return root
    root, _ = find_project(directory)
    if root is None:
        raise ValueError("no .lvimrc found; change to your project directory first")
    return root


def report_merge(result: dict) -> None:
    if result["appended"]:
        print(f"Appended {len(result['appended'])} recording(s): {result['history']}")
    elif result["skipped"]:
        print(f"Those recordings are already included: {result['history']}")
    else:
        print("No completed recordings were found.")


def record(vim_args: list[str], force: bool) -> int:
    editor = executable("vim")
    root, policy = find_project(Path.cwd())
    if not force and policy != "on":
        return subprocess.run([editor, *vim_args]).returncode
    root = root or Path.cwd().resolve()

    # A nested Vim already belongs to the current recorded terminal. Do not
    # start a second recorder or merge the same terminal output twice.
    if os.environ.get("VIMREC_SESSION_FILE"):
        return subprocess.run([editor, *vim_args]).returncode

    recorder = executable("asciinema")
    help_result = subprocess.run(
        [recorder, "rec", "--help"], capture_output=True
    )
    # Option names are ASCII even when a wrapper emits other encodings.
    help_output = help_result.stdout + b"\n" + help_result.stderr
    if help_result.returncode:
        detail = help_output.decode("utf-8", errors="backslashreplace").strip()
        raise ValueError(
            f"{recorder} rec --help failed (exit {help_result.returncode}): {detail}"
        )
    flags = []
    if b"--return" in help_output:
        flags.append("--return")
    if b"--output-format" in help_output:
        flags.extend(["--output-format", "asciicast-v2"])

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    session = root / f"vim-session-{stamp}-{uuid.uuid4().hex[:12]}.cast"
    unfinished = session.with_suffix(".cast.part")
    history = root / "vim-history.cast"

    env = os.environ.copy()
    env.update(
        VIMREC_PROJECT_ROOT=str(root),
        VIMREC_SESSION_FILE=str(unfinished),
        VIMREC_HISTORY_FILE=str(history),
    )
    print(f"Recording session: {session}", flush=True)
    print(f"Project history:   {history}", flush=True)

    previous_umask = os.umask(0o077)
    try:
        command = [recorder, "rec", *flags, "-c", shlex.join([editor, *vim_args]), str(unfinished)]
        result = subprocess.run(command, env=env)
        if not unfinished.is_file():
            raise ValueError("the recorder did not create a session file")
        # Finalize only after the recorder has exited and flushed its output.
        validate_cast(unfinished)
        unfinished.rename(session)
        try:
            report_merge(append_casts(root, [session]))
        except (CastMergeError, OSError) as exc:
            print(f"The completed session was kept at {session}", file=sys.stderr)
            raise ValueError(f"could not update project history: {exc}") from exc
        return result.returncode
    finally:
        os.umask(previous_umask)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    rec = sub.add_parser("record", help="launch Vim, optionally recording it")
    rec.add_argument("--force", action="store_true", help="record even without an on marker")
    rec.add_argument("vim_args", nargs=argparse.REMAINDER)
    for action in ("info", "merge", "append"):
        command = sub.add_parser(action)
        command.add_argument("--directory", type=Path, default=Path.cwd())
        if action == "append":
            command.add_argument("recordings", nargs="+", type=Path)
    args = parser.parse_args()

    if args.action == "record":
        vim_args = args.vim_args
        if vim_args[:1] == ["--"]:
            vim_args = vim_args[1:]
        return record(vim_args, args.force)

    root = recording_root(args.directory)
    if args.action == "info":
        history = root / "vim-history.cast"
        print(f"Project: {root}")
        print(f"History: {history}")
        print(f"History exists: {'yes' if history.is_file() else 'not yet'}")
        print(f"Completed session files: {len(list(root.glob('vim-session-*.cast')))}")
        print(f"Active session: {os.environ.get('VIMREC_SESSION_FILE', 'none from this launcher')}")
        return 0

    if args.action == "merge":
        sources = sorted(root.glob("vim-session-*.cast"))
    else:
        sources = []
        for path in args.recordings:
            path = path.expanduser()
            if not path.is_absolute():
                path = args.directory / path
            sources.append(path.resolve())
        active = os.environ.get("VIMREC_SESSION_FILE")
        if active and any(path == Path(active).resolve() for path in sources):
            raise ValueError("the current session is still recording; it is appended after Vim exits")
    report_merge(append_casts(root, sources))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("Recording interrupted; any unfinished .cast.part file was kept.", file=sys.stderr)
        sys.exit(130)
    except (CastMergeError, OSError, ValueError) as exc:
        print(f"vim-recording: {exc}", file=sys.stderr)
        sys.exit(1)
ys.exit(1) 
