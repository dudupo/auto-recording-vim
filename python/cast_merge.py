"""Append finalized asciicast v2 sessions to a project's history atomically."""

from __future__ import annotations

from dataclasses import dataclass
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
import tempfile
from typing import Callable


class CastMergeError(ValueError):
    """An input recording is invalid, unsupported, or changed while read."""


@dataclass
class _Cast:
    path: Path
    header: dict
    sha256: str
    last_time: float
    fingerprint: tuple[int, ...]


def _fingerprint(info: os.stat_result) -> tuple[int, ...]:
    return (info.st_dev, info.st_ino, info.st_size,
            info.st_mtime_ns, info.st_ctime_ns)


def _positive_integer(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _reject_constant(value: str) -> None:
    raise ValueError(f"non-finite JSON constant {value}")


def _json_line(raw: bytes, path: Path, number: int) -> object:
    try:
        return json.loads(raw.decode("utf-8"), parse_constant=_reject_constant)
    except (UnicodeError, ValueError) as error:
        raise CastMergeError(f"{path}:{number}: invalid JSON: {error}") from error


def _time(value: object, path: Path, number: int) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise CastMergeError(f"{path}:{number}: event time must be a number")
    try:
        result = float(value)
    except OverflowError as error:
        raise CastMergeError(f"{path}:{number}: event time is too large") from error
    if not math.isfinite(result) or result < 0:
        raise CastMergeError(f"{path}:{number}: event time must be finite and nonnegative")
    return result


def _unchanged(recording: _Cast) -> None:
    try:
        current = _fingerprint(recording.path.stat())
    except OSError as error:
        raise CastMergeError(f"Recording changed while merging: {recording.path}") from error
    if current != recording.fingerprint:
        raise CastMergeError(f"Recording changed while merging: {recording.path}")


def _scan(path: Path, *, expected: _Cast | None = None,
          emit: Callable[[list], None] | None = None) -> _Cast:
    """Validate/hash a stable snapshot, optionally streaming events to emit."""
    digest = hashlib.sha256()
    last_time = 0.0
    with path.open("rb") as source:
        initial_stat = os.fstat(source.fileno())
        if not stat.S_ISREG(initial_stat.st_mode):
            raise CastMergeError(f"Recording is not a regular file: {path}")
        initial = _fingerprint(initial_stat)
        if expected is not None and initial != expected.fingerprint:
            raise CastMergeError(f"Recording changed while merging: {path}")
        raw = source.readline()
        digest.update(raw)
        header = _json_line(raw, path, 1)
        if not isinstance(header, dict):
            raise CastMergeError(f"{path}: first line must be a recording header")
        if type(header.get("version")) is not int or header["version"] != 2:
            raise CastMergeError(
                f"{path}: only asciicast v2 inputs are supported; "
                "record in v2 format before appending"
            )
        if not (_positive_integer(header.get("width")) and
                _positive_integer(header.get("height"))):
            raise CastMergeError(f"{path}: header width and height must be positive integers")

        for number, raw in enumerate(source, 2):
            digest.update(raw)
            if not raw.strip():
                continue
            event = _json_line(raw, path, number)
            if not isinstance(event, list) or len(event) != 3:
                raise CastMergeError(f"{path}:{number}: expected [time, code, data]")
            timestamp = _time(event[0], path, number)
            if timestamp < last_time:
                raise CastMergeError(f"{path}:{number}: event times must be nondecreasing")
            if not isinstance(event[1], str) or len(event[1]) != 1:
                raise CastMergeError(f"{path}:{number}: event code must be one character")
            if not isinstance(event[2], str):
                raise CastMergeError(f"{path}:{number}: event data must be a string")
            try:
                event[1].encode("utf-8")
                event[2].encode("utf-8")
            except UnicodeError as error:
                raise CastMergeError(f"{path}:{number}: event text is not valid UTF-8") from error
            if event[1] == "r":
                dimensions = re.fullmatch(r"([0-9]+)x([0-9]+)", event[2])
                if dimensions is None or any(int(n) <= 0 for n in dimensions.groups()):
                    raise CastMergeError(f"{path}:{number}: invalid resize dimensions")
            last_time = timestamp
            if emit is not None:
                emit(event)

        if _fingerprint(os.fstat(source.fileno())) != initial:
            raise CastMergeError(f"Recording changed while merging: {path}")

    recording = _Cast(path, header, digest.hexdigest(), last_time, initial)
    _unchanged(recording)  # Also detects replacement of the pathname itself.
    if expected is not None and recording.sha256 != expected.sha256:
        raise CastMergeError(f"Recording changed while merging: {path}")
    return recording


def _sessions(header: dict) -> list[dict[str, str]]:
    metadata = header.get("vimrec")
    if metadata is None:
        return []
    if not isinstance(metadata, dict) or metadata.get("version") != 1:
        raise CastMergeError("History has unsupported vimrec metadata")
    sessions = metadata.get("sessions")
    if not isinstance(sessions, list):
        raise CastMergeError("History has invalid vimrec session metadata")
    for session in sessions:
        if (not isinstance(session, dict) or
                not isinstance(session.get("sha256"), str) or
                re.fullmatch(r"[0-9a-f]{64}", session["sha256"]) is None or
                not isinstance(session.get("name"), str)):
            raise CastMergeError("History has invalid vimrec session metadata")
    return [dict(session) for session in sessions]


def validate_cast(path: Path) -> None:
    """Validate a stable asciicast v2 file, including a finished .part file.

    Call this only after the recorder has exited. Unlike append_casts, this
    validation-only operation permits the temporary .part suffix and writes
    nothing, allowing the launcher to validate before finalizing the filename.
    """
    _scan(Path(path).expanduser().absolute())


def append_casts(root: Path, sources: list[Path]) -> dict:
    """Append sources once, in argument order, with no gaps between sessions.

    The output is root/vim-history.cast. All sources must be finalized v2
    casts. Each append is transactional, including its SHA256 deduplication
    metadata. Original session files are only read. Repeating an append is a
    no-op for identical bytes. Existing untracked v2 histories are accepted,
    but their earlier sessions cannot retrospectively be deduplicated.
    """
    root = Path(root).expanduser().resolve(strict=True)
    if not root.is_dir():
        raise CastMergeError(f"Project root is not a directory: {root}")
    history = root / "vim-history.cast"
    paths = [Path(path).expanduser().absolute() for path in sources]
    for path in paths:
        if path.name.endswith(".part"):
            raise CastMergeError(f"Unfinished .part recording cannot be appended: {path}")
        if path.resolve() == history.resolve():
            raise CastMergeError("The combined history cannot be appended to itself")
        if history.exists() and path.exists() and os.path.samefile(path, history):
            raise CastMergeError("The combined history cannot be appended to itself")

    lock_path = root / ".vim-history.lock"
    lock_flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
    lock_fd = os.open(lock_path, lock_flags, 0o600)
    with os.fdopen(lock_fd, "a+b") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        if history.is_symlink():
            raise CastMergeError("The history output must not be a symbolic link")
        previous = _scan(history) if history.exists() else None
        sessions = _sessions(previous.header) if previous else []
        known = {item["sha256"] for item in sessions}
        pending: list[_Cast] = []
        inspected: list[_Cast] = []
        skipped: list[str] = []
        for path in paths:
            recording = _scan(path)
            inspected.append(recording)
            if recording.sha256 in known:
                skipped.append(str(path))
                continue
            known.add(recording.sha256)
            pending.append(recording)
            sessions.append({"sha256": recording.sha256, "name": path.name})

        result = {"history": str(history),
                  "appended": [str(item.path) for item in pending],
                  "skipped": skipped}
        if not pending:
            for recording in inspected:
                _unchanged(recording)
            if previous is not None:
                _unchanged(previous)
            return result

        header = dict(previous.header if previous else pending[0].header)
        header["vimrec"] = {"version": 1, "sessions": sessions}
        duration = (previous.last_time if previous else 0.0)
        for recording in pending:
            duration += recording.last_time
        if not math.isfinite(duration):
            raise CastMergeError("Combined recording duration is too large")
        if "duration" in header:
            header["duration"] = duration

        temp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                    mode="w", encoding="utf-8", newline="\n", dir=root,
                    prefix=".vim-history-", suffix=".tmp", delete=False) as output:
                temp_path = Path(output.name)

                def write(value: object) -> None:
                    output.write(json.dumps(value, ensure_ascii=False,
                                            allow_nan=False, separators=(",", ":")))
                    output.write("\n")

                write(header)
                offset = 0.0
                have_session = previous is not None
                if previous is not None:
                    _scan(history, expected=previous, emit=write)
                    offset = previous.last_time
                for recording in pending:
                    if have_session:
                        # Independent sessions start with a clean terminal.
                        write([offset, "o", "\x1bc"])
                        write([offset, "r", f"{recording.header['width']}x{recording.header['height']}"])

                    def append_event(event: list) -> None:
                        timestamp = offset + float(event[0])
                        if not math.isfinite(timestamp):
                            raise CastMergeError("Combined event time is too large")
                        write([timestamp, event[1], event[2]])

                    _scan(recording.path, expected=recording, emit=append_event)
                    offset += recording.last_time
                    have_session = True
                output.flush()
                os.fsync(output.fileno())

            for recording in inspected:
                _unchanged(recording)
            if previous is not None:
                _unchanged(previous)
            elif history.exists():
                raise CastMergeError("History appeared while merging")
            os.replace(temp_path, history)
            temp_path = None
            return result
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)
