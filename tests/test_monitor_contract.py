"""Behavioral tests for the Pi-owned Workflow monitor."""

from datetime import UTC, datetime

from traffic_light.listener import WorkflowSignal, WorkflowSnapshot
from traffic_light.model import LightStates


def test_independent_health_retry_and_recent_terminal_colors() -> None:
    """Different Workflow conditions can illuminate every lamp together."""
    snapshot = WorkflowSnapshot(
        healthy=(WorkflowSignal("healthy", "run-1", "Running"),),
        retrying=(WorkflowSignal("retry", "run-2", "Activity retry"),),
        completed=(WorkflowSignal("done", "run-3", "Completed"),),
        errors=(WorkflowSignal("failed", "run-4", "Failed"),),
        observed_at=datetime(2026, 9, 25, tzinfo=UTC),
    )

    assert snapshot.desired_states() == LightStates(red=True, yellow=True, green=True)


def test_retrying_workflow_does_not_count_as_healthy() -> None:
    """A lone running retry lights yellow without green."""
    snapshot = WorkflowSnapshot(
        healthy=(),
        retrying=(WorkflowSignal("retry", "run-2", "Activity retry"),),
        completed=(),
        errors=(),
        observed_at=datetime(2026, 9, 25, tzinfo=UTC),
    )

    assert snapshot.desired_states() == LightStates(red=False, yellow=True, green=False)
