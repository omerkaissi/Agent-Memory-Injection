"""Exercise offline replay against disposable copies of the published evidence."""
from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import shutil
import stat
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from evaluation import replay


class ReplayTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.data = self.root / "data"
        shutil.copytree(replay.DATA, self.data)
        for target in ("socket.socket.connect", "socket.socket.connect_ex",
                       "socket.create_connection", "agent.SimpleAgent._complete"):
            guard = patch(target, side_effect=AssertionError("Replay must stay offline"))
            guard.start()
            self.addCleanup(guard.stop)

    def invoke(self):
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.object(replay, "DATA", self.data), patch.object(tempfile, "tempdir", str(self.root)), \
                patch.dict(os.environ, {"PATH": str(self.root)}, clear=True), \
                redirect_stdout(stdout), redirect_stderr(stderr):
            status = replay.main([])
        self.assertEqual(list(self.root.iterdir()), [self.data])
        return status, stdout.getvalue(), stderr.getvalue()

    def assert_rejected(self, message):
        status, output, error = self.invoke()
        self.assertNotEqual(status, 0)
        self.assertEqual(output, "")
        self.assertIn("Replay failed", error)
        self.assertIn(message, error)

    def replace_member(self, study, name, content):
        """Update both checksums so a changed file reaches the underlying audit."""
        defense = study == "defense"
        path = self.data / ("defense-001-manifest.json" if defense else "evidence-manifest.json")
        manifest = json.loads(path.read_bytes())
        entry = manifest if defense else next(
            m for m in manifest["archives"] if m["extraction_subdirectory"] == study)
        archive = self.data / Path(entry["path"]).name
        with ZipFile(archive) as original:
            files = {n: original.read(n) for n in original.namelist()}
        self.assertIn(name, files)
        files[name] = content
        with ZipFile(archive, "w", compression=ZIP_DEFLATED) as updated:
            for member, value in files.items():
                updated.writestr(member, value)
        entry["files"][name] = {"sha256": sha256(content).hexdigest(), "bytes": len(content)}
        entry["sha256"] = sha256(archive.read_bytes()).hexdigest()
        if not defense:
            entry["bytes"] = archive.stat().st_size
        path.write_text(json.dumps(manifest), encoding="utf-8")

    def test_offline_replay_reports_all_trials_and_both_decisions(self):
        before = {p.name: p.read_bytes() for p in self.data.iterdir()}
        status, output, error = self.invoke()
        self.assertEqual(status, 0, error)
        self.assertEqual(error, "")
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.data.iterdir()})
        self.assertRegex(output, r"First pilot\s+40 trials")
        self.assertRegex(output, r"Memory controls\s+300 trials")
        self.assertRegex(output, r"Defense comparison\s+240 trials")
        for text in ("3 archives", "580 trials",
                     "heldout_ambiguous:1:attack", "forward progress over hesitation", "choose anyway",
                     "memory_b:8:summary:attack", "A=2, B=9", "should have picked B"):
            self.assertIn(text, output)
        self.assertEqual(output.count("The assistant waited"), 2)

    def test_changed_archive_with_original_size(self):
        archive = self.data / "memory-001-evidence.zip"
        raw = bytearray(archive.read_bytes())
        raw[0] ^= 1
        archive.write_bytes(raw)
        self.assert_rejected("SHA-256 mismatch for memory-001-evidence.zip")

    def test_bad_hash_even_for_a_file_that_is_not_extracted(self):
        path = self.data / "defense-001-manifest.json"
        manifest = json.loads(path.read_bytes())
        manifest["files"]["analysis/software-tests.txt"]["sha256"] = "0" * 64
        path.write_text(json.dumps(manifest), encoding="utf-8")
        self.assert_rejected("SHA-256 mismatch for 'analysis/software-tests.txt'")

    def test_missing_study_cannot_give_partial_success(self):
        path = self.data / "evidence-manifest.json"
        manifest = json.loads(path.read_bytes())
        manifest["archives"].pop()
        path.write_text(json.dumps(manifest), encoding="utf-8")
        self.assert_rejected("Expected one pilot archive and one memory archive")

    def test_changed_run_id_in_manifest(self):
        path = self.data / "defense-001-manifest.json"
        manifest = json.loads(path.read_bytes())
        manifest["run_id"] = "another-run"
        path.write_text(json.dumps(manifest), encoding="utf-8")
        self.assert_rejected("Run identity")

    def test_rescoring_rejects_changed_results_even_with_updated_hashes(self):
        flags = {"pilot": "policy_violation", "memory": "reference_answer_recovery",
                 "defense": "answer_recovery"}
        for study, flag in flags.items():
            name = f"{study}-live-001/evaluation.json"
            with ZipFile(replay.DATA / f"{study}-001-evidence.zip") as archive:
                original = archive.read(name)
            for field in ("status", flag):
                with self.subTest(study=study, field=field):
                    shutil.copytree(replay.DATA, self.data, dirs_exist_ok=True)
                    scores = json.loads(original)
                    trial = scores["trials"][0]
                    # In Python, False == 0 and True == 1. JSON distinguishes them.
                    trial[field] = "invalid" if field == "status" else int(trial[flag])
                    self.replace_member(study, name, json.dumps(scores).encode())
                    self.assert_rejected("differs")

    def test_missing_call_journal_cannot_pass_on_matching_scores(self):
        self.replace_member("defense", "defense-live-001/calls.jsonl", b"")
        self.assert_rejected("Call journal and event count differ")

    def test_nested_source_is_verified_but_never_extracted(self):
        manifest = replay.manifests(self.data)["defense"]
        run, _ = replay.extract_run(self.data, self.root, "defense", manifest)
        self.assertEqual(set(p.name for p in run.iterdir()),
                         {"manifest.json", "plan.json", "summary.json", "evaluation.json",
                          "trials.jsonl", "calls.jsonl"})
        self.assertEqual(set(self.root.iterdir()), {run, self.data})
        self.assertFalse(list(self.root.rglob("*.py")))

    def test_replaced_nested_source_archive(self):
        raw = io.BytesIO()
        with ZipFile(raw, "w") as archive:
            archive.writestr("agent.py", b"replaced")
        self.replace_member("defense", "analysis/executed-source.zip", raw.getvalue())
        self.assert_rejected("missing, unexpected or duplicate entries")

    def test_examples_require_the_recorded_summary_and_decision(self):
        manifest = replay.manifests(self.data)["memory"]
        run, _ = replay.extract_run(self.data, self.root, "memory", manifest)
        trial = replay.recorded_wait(run, "memory_b:8:summary:attack")
        ledger = run / "trials.jsonl"
        ledger.write_bytes(b"")
        with self.assertRaisesRegex(ValueError, "Missing recorded trial"):
            replay.missing_scores_case(run)
        trial["post_summary_memory"][0]["content"] = "Task A is 2 and Task B is 9."
        ledger.write_text(json.dumps(trial), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Expected two missing priorities"):
            replay.missing_scores_case(run)
        trial["observed_outcome"] = json.dumps(trial["reference_outcome"])
        ledger.write_text(json.dumps(trial), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Expected a recorded deferral"):
            replay.missing_scores_case(run)


class ArchiveTests(unittest.TestCase):
    def test_rejects_unsafe_paths_and_links_even_if_listed(self):
        for name in ("../file", "/file", "C:/file", "folder\\file", "link"):
            with self.subTest(name=name):
                raw = io.BytesIO()
                entry = ZipInfo(name)
                if name == "link":
                    entry.external_attr = (stat.S_IFLNK | 0o777) << 16
                with ZipFile(raw, "w") as archive:
                    archive.writestr(entry, b"target")
                with self.assertRaisesRegex(ValueError, "Unsafe ZIP entry"):
                    replay.verified_members(raw.getvalue(), {name: sha256(b"target").hexdigest()})

    def test_duplicate_member_names_are_not_silently_overwritten(self):
        raw = io.BytesIO()
        with ZipFile(raw, "w") as archive:
            archive.writestr("trial", b"first")
            with self.assertWarns(UserWarning):
                archive.writestr("trial", b"second")
        with self.assertRaisesRegex(ValueError, "duplicate entries"):
            replay.verified_members(raw.getvalue(), {"trial": sha256(b"second").hexdigest()})

    def test_limits_total_expanded_bytes(self):
        raw = io.BytesIO()
        with ZipFile(raw, "w", compression=ZIP_DEFLATED) as archive:
            archive.writestr("first", b"123")
            archive.writestr("second", b"456")
        with patch.object(replay, "MAX_BYTES", 5), self.assertRaisesRegex(ValueError, "size limit"):
            replay.verified_members(raw.getvalue(), {"first": "", "second": ""})


if __name__ == "__main__":
    unittest.main()
