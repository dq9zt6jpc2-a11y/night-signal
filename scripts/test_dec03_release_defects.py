#!/usr/bin/env python3
"""Regression in the event validator and audit for the Dec 3 release incident."""
from copy import deepcopy
import unittest
from unittest.mock import patch

import night_signal_operational_audit as audit
import night_signal_plus_editor as plus
import quality_gate

NEW = "2026-12-04"
OLD = "2026-12-03"
TITLE = "KDDI、ドローン向け衛星通信の先行提供を発表"
TRUNCATED = "ドローン向け通信サービスが衛星直接通信に対応すると..."


def card(title, summary):
    return {"title": title, "summary": summary, "detail": {
        "summary": summary, "summary_basis": {"confirmed_facts": [summary]}}}


class Dec03Incidents(unittest.TestCase):
    def test_exact_reader_punctuation_gate_still_applies(self):
        with self.assertRaises(SystemExit):
            quality_gate.validate_public_summary_language("root page card summary", TRUNCATED, OLD)
        self.assertEqual(plus.sealed_reader_defect(card(TITLE, TRUNCATED), []),
                         "repeated_public_summary_punctuation")
        self.assertEqual(plus.sealed_reader_defect(
            card(TITLE, TRUNCATED.replace("...", "発表した。")), []), "")

    def test_previous_copy_and_cosmetic_framing_but_not_new_facts(self):
        title = "LEGOとF1が2027年1月に4つのLEGO Cityセットを発売"
        summary = "新セットが発表された。 8チームが含まれる。 価格は4.99ドル。"
        prior = [{"title": title, "summary": summary.replace("8チーム", "新リリースには8チーム")}]
        self.assertEqual(plus.sealed_reader_defect(card(title, summary), prior),
                         "unchanged_previous_issue_copy")
        self.assertEqual(plus.sealed_reader_defect(
            card(title, summary.replace("4.99", "499")), prior), "")
        self.assertEqual(plus.sealed_reader_defect(
            card(title, summary.replace("含まれる", "含まれない")), prior), "")
        self.assertEqual(plus.sealed_reader_defect(
            card(title, summary + " 新たに発売地域を追加した。"), prior), "")
        ads = card("ChatGPT Business向け広告クレジット", "対象事業者に初回の広告費を補助する。")
        self.assertEqual(plus.sealed_reader_defect(ads, [ads]),
                         "unchanged_previous_issue_copy")

    def test_live_validator_pinpoints_rejected_event_and_keeps_historical_rule(self):
        req = {"request_id": "spacex-06", "_category_contract": {"label": "SpaceX"},
               "_records": [], "payload": {"events": [{"id": "g008", "previous_updates": []}]}}
        normalized = {"items": [{"event_id": "g008"}], "coverage_complete": True,
                      "rejected_items": [], "missing_event_ids": [], "conflicting_event_ids": [],
                      "missing_source_fact_ids_by_event": {}}
        with patch.object(plus.editor, "flatten_event_response", return_value=({}, True, {})), \
             patch.object(plus.editor, "sanitize_model_result", return_value={}), \
             patch.object(plus.core, "normalize_result", return_value=normalized), \
             patch.object(plus.editor, "category_config", return_value={"SpaceX": {"section_id": "spacex"}}), \
             patch.object(plus.editor, "item_card", side_effect=lambda *_: deepcopy(card(TITLE, TRUNCATED))):
            self.assertEqual(len(plus.cards_from_response({}, req, OLD)), 1)
            with self.assertRaises(plus.ReviewResponseValidationError) as caught:
                plus.cards_from_response({}, req, NEW)
        self.assertEqual(caught.exception.request_id, "spacex-06")
        self.assertEqual(caught.exception.details["rejected_items"], [
            {"event_id": "g008", "title": TITLE, "reasons": ["repeated_public_summary_punctuation"]}])

    def test_independent_quality_feedback_is_not_masked_by_missing_web_review(self):
        state = audit.classify_state(publication_verified=False, evidence_ready=True,
                                     review=None, owner_heartbeats={}, feedback={
                                         "status": "failed", "failed_stage": "gates",
                                         "independent_run_id": "47034435459", "recovery_attempt": 1})
        self.assertEqual(state["stage"], "review_correction_required")
        self.assertTrue(state["independent_review_quality_failed"])
        self.assertTrue(state["needs_editor_action"])
        self.assertFalse(state["recoverable"])


if __name__ == "__main__":
    unittest.main()
