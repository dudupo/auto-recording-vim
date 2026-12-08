"""Run with: python3 -m unittest discover -s tests -p 'test_cast_merge.py'."""

import hashlib
import json
import multiprocessing
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "python"))
import cast_merge
from cast_merge import CastMergeError, append_casts, validate_cast


def create_cast(path, events, width=80, height=24, **metadata):
    header = {"version": 2, "width": width, "height": height, **metadata}
    path.write_text("\n".join(json.dumps(item) for item in [header, *events]) + "\n")
    return path


def read_cast(path):
    data = [json.loads(line) for line in path.read_text().splitlines()]
    return data[0], data[1:]


def concurrent_append(root, source, start, results):
    start.wait()
    try:
        append_casts(Path(root), [Path(source)])
        results.put(None)
    except Exception as error:
        results.put(repr(error))


class MergeTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="cast-merge-")
        self.root = Path(self.temporary.name)

    def tearDown(self):
        self.temporary.cleanup()

    def test_timeline_boundary_dimensions_and_unknown_events(self):
        first = create_cast(self.root / "one.cast", [[0.25, "o", "first"],
                            [2, "i", "input"], [3, "z", "unknown"]],
                            title="Keep me", duration=3)
        second = create_cast(self.root / "two.cast", [[0, "o", "second"],
                             [1.5, "m", "end"]], width=120, height=40)
        original = (first.read_bytes(), second.read_bytes())
        result = append_casts(self.root, [first, second])
        header, events = read_cast(Path(result["history"]))
        self.assertEqual(header["version"], 2)
        self.assertEqual(header["title"], "Keep me")
        self.assertEqual(header["duration"], 4.5)
        self.assertEqual(events, [[0.25, "o", "first"], [2, "i", "input"],
                          [3, "z", "unknown"], [3, "o", "\x1bc"],
                          [3, "r", "120x40"], [3, "o", "second"],
                          [4.5, "m", "end"]])
        self.assertEqual((first.read_bytes(), second.read_bytes()), original)
        self.assertEqual(header["vimrec"]["sessions"][0]["sha256"],
                         hashlib.sha256(original[0]).hexdigest())

    def test_repeated_append_is_noop_and_existing_history_is_extended(self):
        first = create_cast(self.root / "one.cast", [[2, "o", "first"]])
        second = create_cast(self.root / "two.cast", [[1, "o", "second"]])
        history = Path(append_casts(self.root, [first])["history"])
        before = history.read_bytes()
        modified = history.stat().st_mtime_ns
        repeat = append_casts(self.root, [first, first])
        self.assertEqual(repeat["appended"], [])
        self.assertEqual(repeat["skipped"], [str(first), str(first)])
        self.assertEqual(history.read_bytes(), before)
        self.assertEqual(history.stat().st_mtime_ns, modified)
        result = append_casts(self.root, [first, second, second])
        self.assertEqual(result["appended"], [str(second)])
        header, events = read_cast(history)
        self.assertEqual(len(header["vimrec"]["sessions"]), 2)
        self.assertEqual(events[-1], [3, "o", "second"])

    def test_all_or_nothing_when_later_source_is_malformed(self):
        first = create_cast(self.root / "existing.cast", [[1, "o", "old"]])
        history = Path(append_casts(self.root, [first])["history"])
        before = history.read_bytes()
        valid = create_cast(self.root / "new.cast", [[1, "o", "new"]])
        invalid = self.root / "bad.cast"
        invalid.write_text('{"version":2,"width":80,"height":24}\nnot json\n')
        with self.assertRaises(CastMergeError):
            append_casts(self.root, [valid, invalid])
        self.assertEqual(history.read_bytes(), before)
        self.assertEqual(list(self.root.glob(".vim-history-*.tmp")), [])

    def test_reject_unfinished_self_and_unsupported_format(self):
        source = create_cast(self.root / "one.cast", [[1, "o", "one"]])
        history = Path(append_casts(self.root, [source])["history"])
        unfinished = create_cast(self.root / "two.cast.part", [])
        validate_cast(unfinished)
        for path in [unfinished, history]:
            with self.subTest(path=path), self.assertRaises(CastMergeError):
                append_casts(self.root, [path])
        link = self.root / "history-alias.cast"
        link.symlink_to(history)
        with self.assertRaises(CastMergeError):
            append_casts(self.root, [link])
        v3 = self.root / "v3.cast"
        v3.write_text('{"version":3,"term":{"cols":80,"rows":24}}\n')
        with self.assertRaisesRegex(CastMergeError, "only asciicast v2"):
            append_casts(self.root, [v3])

    def test_bad_event_times_headers_and_data_are_rejected(self):
        cases = [([[True, "o", "x"]], {}), ([[-1, "o", "x"]], {}),
                 ([[float("nan"), "o", "x"]], {}),
                 ([[float("inf"), "o", "x"]], {}),
                 ([[2, "o", "x"], [1, "o", "y"]], {}),
                 ([[0, "output", "x"]], {}), ([[0, "o", 2]], {}),
                 ([[0, "r", "0x20"]], {}), ([], {"width": 0}),
                 ([], {"height": True})]
        for number, (events, dimensions) in enumerate(cases):
            with self.subTest(number=number):
                source = create_cast(self.root / f"bad-{number}.cast", events, **dimensions)
                with self.assertRaises(CastMergeError):
                    append_casts(self.root, [source])
                self.assertFalse((self.root / "vim-history.cast").exists())

    def test_source_change_between_validation_and_write_is_rejected(self):
        existing = create_cast(self.root / "old.cast", [[1, "o", "old"]])
        history = Path(append_casts(self.root, [existing])["history"])
        before = history.read_bytes()
        source = create_cast(self.root / "new.cast", [[1, "o", "new"]])
        original_scan = cast_merge._scan

        def changing_scan(path, **kwargs):
            if path == source and kwargs.get("expected") is not None:
                create_cast(source, [[2, "o", "changed"]])
            return original_scan(path, **kwargs)

        with patch.object(cast_merge, "_scan", side_effect=changing_scan):
            with self.assertRaisesRegex(CastMergeError, "changed while merging"):
                append_casts(self.root, [source])
        self.assertEqual(history.read_bytes(), before)
        self.assertEqual(list(self.root.glob(".vim-history-*.tmp")), [])

    def test_concurrent_appends_preserve_both_sessions(self):
        sources = [create_cast(self.root / f"{i}.cast", [[1, "o", str(i)]])
                   for i in range(2)]
        context = multiprocessing.get_context("fork")
        start = context.Event()
        results = context.Queue()
        workers = [context.Process(target=concurrent_append,
                   args=(str(self.root), str(source), start, results))
                   for source in sources]
        for worker in workers:
            worker.start()
        start.set()
        for worker in workers:
            worker.join(10)
            if worker.is_alive():
                worker.terminate()
                worker.join()
                self.fail("concurrent append timed out")
            self.assertEqual(worker.exitcode, 0)
        self.assertEqual([results.get(timeout=2) for _ in workers], [None, None])
        header, events = read_cast(self.root / "vim-history.cast")
        self.assertEqual(len(header["vimrec"]["sessions"]), 2)
        self.assertEqual(sorted(e[2] for e in events if e[1] == "o" and e[2] != "\x1bc"),
                         ["0", "1"])
        self.assertEqual(events[-1][0], 2)


if __name__ == "__main__":
    unittest.main()
