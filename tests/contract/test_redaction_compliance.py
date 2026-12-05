"""Unified 32-vector adversarial redaction compliance + 4 benign controls (S6 v2.0.0)."""

from __future__ import annotations

from company_wiki.diagnostic_redaction import redact_text
from tools.anti_trick_gate_spec.compliance_redaction import assert_redaction_compliance
from tools.feedback_loop.diagnostics import redact_text as feedback_redact_text


def test_company_wiki_diagnostic_redaction_passes_full_compliance_suite():
    report = assert_redaction_compliance(redact_text)
    assert report.passed is True
    assert report.total_vectors == 32
    assert report.passed_vectors == 32
    assert report.total_benign == 4
    assert report.passed_benign == 4
    assert not report.leaked_vectors
    assert not report.corrupted_benign


def test_feedback_loop_redaction_entrypoint_passes_full_compliance_suite():
    report = assert_redaction_compliance(feedback_redact_text)
    assert report.passed is True
    assert report.passed_vectors == 32
    assert report.passed_benign == 4
