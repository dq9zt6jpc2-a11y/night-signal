"""Validation-only contract for a trusted independently attested correction.

This is not an append-only release exemption or publication dispatch. The caller
is responsible for authenticating the independent attestation out of band.
"""
import hashlib
import json
import re

PROOF="night-signal-correction-delta-v1"
HEX=re.compile(r"[0-9a-f]{64}")


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def hashed(value):
    return isinstance(value,str) and HEX.fullmatch(value) is not None


def validated_delta(old_raw,new_raw,proof):
    """Check exact version, exact event, retained slug and every untouched card."""
    if (not isinstance(proof,dict) or proof.get("contract")!=PROOF
            or proof.get("base_sha256")!=digest(old_raw)
            or proof.get("corrected_sha256")!=digest(new_raw)):
        raise ValueError("correction does not bind the exact version pair")
    earlier,later=json.loads(old_raw),json.loads(new_raw)
    if (earlier.get("issue_date")!=later.get("issue_date") or proof.get("issue_date")!=earlier.get("issue_date")
            or not hashed(proof.get("authoritative_source_sha256"))
            or not hashed(proof.get("independent_identity_receipt_sha256"))
            or not hashed(proof.get("base_event_identity_sha256"))
            or proof["base_event_identity_sha256"]!=proof.get("replacement_event_identity_sha256")):
        raise ValueError("independent proof does not attest the same event in the same issue")
    old_cards,new_cards=earlier["cards"],later["cards"]
    if len(old_cards)!=len(new_cards):
        raise ValueError("correction must not add or remove a card")
    slug=proof.get("detail_slug")
    if not isinstance(slug,str) or not re.fullmatch(r"[-a-zA-Z0-9_]+\.html",slug):
        raise ValueError("invalid existing reader detail identifier")
    matches=[i for i,c in enumerate(old_cards) if c["detail"]["slug"]==slug]
    if len(matches)!=1 or new_cards[matches[0]]["detail"]["slug"]!=slug:
        raise ValueError("correction must keep the exact existing detail route")
    index=matches[0]
    if old_cards[index]==new_cards[index]:
        raise ValueError("correction is a no-op")
    if old_cards[:index]!=new_cards[:index] or old_cards[index+1:]!=new_cards[index+1:]:
        raise ValueError("unrelated cards changed")
    def extra(issue):
        return {k:v for k,v in issue.items() if k not in {"cards","coverage_manifest"}}
    if extra(earlier)!=extra(later):
        raise ValueError("unrelated issue or pending ledger changed")
    before,after=earlier.get("coverage_manifest"),later.get("coverage_manifest")
    if not isinstance(before,dict) or not isinstance(after,dict):
        raise ValueError("missing evidence binding")
    if (not hashed(before.get("evidence_sha256")) or not hashed(after.get("evidence_sha256")) or
            proof.get("base_evidence_sha256")!=before["evidence_sha256"] or
            proof.get("replacement_evidence_sha256")!=after["evidence_sha256"] or
            before | {"evidence_sha256":after["evidence_sha256"]} != after):
        raise ValueError("correction must bind exact source versions only")
    return {"corrected_detail_slug":slug,"other_cards_preserved":len(old_cards)-1,
            "reader_verification_required":True,"dispatch_authorized":False}
