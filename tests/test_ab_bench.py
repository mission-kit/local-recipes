#!/usr/bin/env python3
"""Tests for the coding model's A/B benchmark: no model, no container, no network."""
import contextlib
import io
import json
import pathlib
import sys
import tempfile
import types
import unittest
from unittest import mock

BENCH = pathlib.Path(__file__).resolve().parent.parent / "guides" / "coding-model" / "bench"
sys.path.insert(0, str(BENCH))
import ab_bench  # noqa: E402
import summarize  # noqa: E402

GIB4 = 4294967296
ADMISSION = ("[INFO] [cache] schema=component-cache-v1 event=ram_admission requested_bytes=4294967296 "
             "host_ceiling_bytes={0} owned_manifest_bytes=0 borrowable_bytes=0 proposed_grant_bytes={0} "
             "additional_bytes={0}\n")


class Harness(unittest.TestCase):
    def test_server_flags_change_only_speculative(self):
        server = ["serve", "--speculative", "mtp", "--sessions", "2"]
        self.assertEqual(ab_bench.server_flags(server, "off"), ["serve", "--speculative", "off", "--sessions", "2"])
        self.assertEqual(ab_bench.server_flags(server, None), server)
        self.assertEqual(server[2], "mtp")

    def test_cache_grant(self):
        self.assertEqual(ab_bench.cache_grant(ADMISSION.format(GIB4)), (GIB4, GIB4))
        self.assertEqual(ab_bench.cache_grant("x\n" + ADMISSION.format(68677632)), (GIB4, 68677632))
        self.assertEqual(ab_bench.cache_grant("no such line"), (None, None))

    def test_busy_asks_for_free_memory(self):
        args = types.SimpleNamespace(guard_unit=[], guard_file=[], min_available_gib=50)
        with mock.patch.object(ab_bench, "available_gib", return_value=45.0):
            self.assertEqual(len(ab_bench.busy(args)), 1)
            args.min_available_gib = None
            self.assertEqual(ab_bench.busy(args), [])
        args.min_available_gib = 50
        with mock.patch.object(ab_bench, "available_gib", return_value=50.0):
            self.assertEqual(ab_bench.busy(args), [])


class Summary(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = pathlib.Path(self.tmp.name)

    def write(self, name, labels, planned=2, granted=GIB4):
        """A pass with one short prompt; `labels` lists the measured runs in order, e.g. "ABAB"."""
        folder = self.dir / name
        folder.mkdir()
        seen, requests, runs = {}, [], []
        for label in labels:
            seen[label] = seen.get(label, 0) + 1
            common = {"run": seen[label], "discarded": False, "label": label, "recipe": label.lower(),
                      "tag": name, "speculative": name, "valid": True}
            requests.append({**common, "category": "short", "prompt_id": "short-1", "completion_tokens": 512,
                             "decode_tok_s": 100.0 if label == "A" else 80.0, "ttft_s": 0.1,
                             "prefill_tok_s": 500.0, "output_sha256": "0", "server": {"cached_tokens": 0}})
            runs.append({**common, "planned_runs": planned, "image": "img", "server_args": ["serve"],
                         "cache_requested_bytes": GIB4, "cache_granted_bytes": GIB4 if label == "A" else granted})
        for file, rows in (("requests.jsonl", requests), ("runs.jsonl", runs)):
            (folder / file).write_text("".join(json.dumps(r) + "\n" for r in rows))
        return str(folder)

    def summary(self, *dirs):
        with contextlib.redirect_stdout(io.StringIO()):
            summarize.main(list(dirs))
        return json.loads((pathlib.Path(dirs[0]) / "summary.json").read_text())

    def test_full_pass_has_no_gaps(self):
        mtp = self.write("mtp", "ABAB")
        self.assertEqual(self.summary(mtp)["gaps"], [])
        text = (self.dir / "mtp" / "summary.md").read_text()
        self.assertNotIn("NOT A FULL COMPARISON", text)
        self.assertIn("+25.0%", text)
        self.assertIn("same text in every run", text)

    def test_changed_text_is_reported(self):
        mtp = self.write("mtp", "ABAB")
        path = self.dir / "mtp" / "requests.jsonl"
        rows = path.read_text().splitlines()
        rows[-1] = rows[-1].replace('"output_sha256": "0"', '"output_sha256": "1"')
        path.write_text("\n".join(rows) + "\n")
        self.summary(mtp)
        self.assertIn("change of text: mtp B short-1.", (self.dir / "mtp" / "summary.md").read_text())

    def test_stopped_pass_and_missing_pass_are_reported(self):
        found = self.summary(self.write("mtp", "ABA"), str(self.dir / "off"))["gaps"]
        self.assertEqual(len(found), 2)
        self.assertIn("did not run", found[0])
        self.assertIn("B: 1 of 2", found[1])
        self.assertIn("NOT A FULL COMPARISON", (self.dir / "mtp" / "summary.md").read_text())

    def test_trimmed_cache_is_reported(self):
        found = self.summary(self.write("mtp", "ABAB", granted=68677632))["gaps"]
        self.assertEqual(len(found), 2)
        self.assertIn("run 1 B: RAM cache trimmed to 65 of 4096 MiB", found[0])


if __name__ == "__main__":
    unittest.main()
