"""Fail closed before dispatching a changed-validator replay. Never publish here."""
import hashlib
import re
import sys
import tempfile
from pathlib import Path

import night_signal_independent_editor as engine


def bound_inputs(saved, date, run, restored):
    if not re.fullmatch(r"20\d\d-\d\d-\d\d", date) or not re.fullmatch(r"[1-9]\d*", run):
        return False
    engine.require_saved_finalization(saved)
    receipt = engine.editor.read_json(saved / "efficiency_receipt.json")
    packet = restored / date / "editor_packet.json"
    evidence = restored / date / "evidence.json"
    if packet.read_bytes() != (saved / "state" / date / packet.name).read_bytes():
        return False
    expected = dict(contract="night-signal-efficiency-v1", mode="continuation",
                    issue_date=date, run_id=run, measured=True, validated_review=False,
                    blocked_reason="inference_disabled_for_finalization",
                    packet_sha256=hashlib.sha256(packet.read_bytes()).hexdigest(),
                    evidence_sha256=hashlib.sha256(evidence.read_bytes()).hexdigest())
    if any(type(receipt.get(k)) is not type(v) or receipt[k] != v for k, v in expected.items()):
        return False
    for field in ("calls_started", "reported_calls", "estimated_calls", "spent_micro_neurons",
                  "inflight_micro_neurons", "charged_upper_estimate_micro_neurons"):
        if type(receipt.get(field)) is not int or receipt[field] != 0:
            return False

    marker = engine.editor.read_json(saved / engine.FINALIZATION_BINDING)
    key = marker.get("checkpoint_id", "")
    if not re.fullmatch(r"[a-f0-9]{64}", key):
        return False
    if engine.restore_finalization_input(saved, date, key, engine.ROOT / "state") is None:
        return False

    return True


def eligible(saved, date, run, restored):
    if not bound_inputs(saved, date, run, restored):
        return False
    packet = restored / date / "editor_packet.json"
    evidence = restored / date / "evidence.json"

    def disabled(*args, **kwargs):
        raise RuntimeError("Inference forbidden during replay")

    # run_review checks checkpoint, review digest, history and current publication
    # before applying the full importer. Discard output, never create a release.
    with tempfile.TemporaryDirectory() as temp:
        target = Path(temp)
        engine.run_review(packet, evidence, target, disabled, resume=saved, finalization_only=True)
        return (target / "candidate_review.json").is_file()


if __name__ == "__main__":
    _, folder, date, run, root = sys.argv
    sys.exit(0 if eligible(Path(folder), date, run, Path(root)) else 1)
