"""Read-only correction preflight. Does not edit state or authorize dispatch."""
import hashlib
import json

from night_signal_claim_scope import digest, validate
from night_signal_correction_delta import validated_delta


def check(old_issue, staged_issue, correction_proof, original_bytes, facts,
          claims, scope_receipt, *, trusted_scope_sha256):
    """The caller must pin the scope digest from an independent trusted channel.

    The independent reviewer must inspect both the claim citations and the
    exact rendered replacement, not just a draft detached from the card.
    """
    if digest(scope_receipt) != trusted_scope_sha256:
        raise ValueError("scope receipt differs from the independently pinned receipt")
    result = validated_delta(old_issue, staged_issue, correction_proof)
    slug = result["corrected_detail_slug"]
    matches = [c for c in json.loads(staged_issue)["cards"] if c["detail"]["slug"] == slug]
    if len(matches) != 1 or digest(matches[0]) != scope_receipt.get("rendered_card_sha256"):
        raise ValueError("rendered replacement is not the independently reviewed card")
    if not claims or claims[0].get("text") != matches[0]["title"]:
        raise ValueError("reviewed headline differs from rendered headline")
    source_sha256 = hashlib.sha256(original_bytes).hexdigest()
    if source_sha256 != correction_proof.get("authoritative_source_sha256"):
        raise ValueError("original differs from the source pinned to this correction")
    return result | validate(correction_proof["base_event_identity_sha256"],
                             source_sha256, claims, facts, scope_receipt)
