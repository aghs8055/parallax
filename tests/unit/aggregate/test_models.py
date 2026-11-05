"""Unit tests for `parallax.aggregate.models` — the structured report schema."""

from parallax.aggregate.models import AggregatedReport, OpenQuestion, ReportFinding


def test_report_finding_defaults():
    """Report finding defaults."""
    f = ReportFinding(
        title="t",
        description="d",
        evidence_source="analysis",
        how_it_was_found="h",
        fix_suggestion="fix",
    )
    assert f.apis == []
    assert f.how_to_regenerate == []
    assert f.severity == "info"


def test_aggregated_report_defaults_to_empty_lists():
    """Aggregated report defaults to empty lists."""
    r = AggregatedReport(target_summary="s")
    assert r.bola_findings == []
    assert r.non_bola_findings == []
    assert r.open_questions == []


def test_aggregated_report_ignores_extra_fields():
    """Aggregated report ignores extra fields."""
    r = AggregatedReport.model_validate({"target_summary": "s", "surprise": 1})
    assert r.target_summary == "s"


def test_open_question_round_trips():
    """Open question round trips."""
    q = OpenQuestion(question="q?", why_unresolved="no evidence")
    assert q.suggested_next_step == ""
    assert q.model_dump()["question"] == "q?"
