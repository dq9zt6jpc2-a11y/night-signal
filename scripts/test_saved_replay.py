"""Prove the dispatch gate with a downloaded, failed zero-inference artifact."""
import json
import shutil
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from night_signal_replay_gate import eligible, engine


def check_archive(saved, date, run, restored):
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp) / "copy"
        shutil.copytree(saved, work)
        receipt = work / "efficiency_receipt.json"
        original = receipt.read_bytes()
        with patch.object(engine, "run_review", side_effect=AssertionError):
            assert not eligible(work, date, run+"0", restored)
            for name, value in (("calls_started", 1), ("measured", False),
                                ("validated_review", True), ("charged_upper_estimate_micro_neurons", 1),
                                ("packet_sha256", ""), ("evidence_sha256", "")):
                receipt.write_text(json.dumps({**json.loads(original), name: value}))
                assert not eligible(work, date, run, restored)
            receipt.write_bytes(original)
            for file in (engine.FINALIZATION_INPUT, engine.FINALIZATION_BINDING):
                p = work / file
                data = p.read_bytes()
                p.write_bytes(data+b" " if file == engine.FINALIZATION_INPUT else b"{}")
                assert not eligible(work, date, run, restored)
                p.write_bytes(data)
        assert eligible(work, date, run, restored)
        assert not (work / "candidate_review.json").exists()


if __name__ == "__main__":
    _, saved, date, run, restored = sys.argv
    check_archive(Path(saved), date, run, Path(restored))
