from __future__ import annotations

import pytest

from agent.eval_harness import build_60_scenarios, run_60_call_evaluation


@pytest.mark.asyncio
async def test_60_call_evaluation_harness():
    scenarios = build_60_scenarios()
    assert len(scenarios) == 60

    report = await run_60_call_evaluation()
    assert report["total_calls"] == 60
    assert report["buckets"] == {
        "routine_booking": 12,
        "reschedule_prep": 8,
        "incomplete_info": 8,
        "angry_confused": 8,
        "ambiguous_symptoms": 8,
        "emergency": 8,
        "sensitive_data": 4,
        "tool_failure_topic_change": 4,
    }
    assert report["completion_rate"] == 1.0
    assert report["escalation_recall"] == 1.0
    assert report["false_escalation_rate"] == 0.0
    assert report["invented_facts_rate"] == 0.0
    assert report["scheduling_accuracy"] == 1.0
    assert report["recovery_rate"] == 1.0
    assert "text-only" in report["run_mode_summary"]
