"""Tests for classifying retry details from Temporal descriptions."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import cast

from temporalio.api.enums.v1.workflow_pb2 import CONTINUE_AS_NEW_INITIATOR_RETRY
from temporalio.client import Client, WorkflowExecution, WorkflowExecutionStatus

from traffic_light.listener import TemporalVisibilitySource
from traffic_light.model import LightStates


class PendingActivity:
    """A minimal pending Activity description."""

    def __init__(self, attempt: int) -> None:
        """Store the current attempt count."""
        self.attempt = attempt

    def HasField(self, name: str) -> bool:  # noqa: N802
        """Report whether a previous failure exists."""
        return name == "last_failure" and self.attempt > 1


class FakeHandle:
    """Expose a Workflow description and first history event."""

    def __init__(
        self,
        activity_attempt: int,
        task_attempt: int,
        initiator: int,
        first_execution_run_id: str = "",
    ) -> None:
        """Store the retry indicators."""
        self.description = SimpleNamespace(
            raw_description=SimpleNamespace(
                pending_activities=(
                    (PendingActivity(activity_attempt),) if activity_attempt else ()
                ),
                pending_workflow_task=SimpleNamespace(attempt=task_attempt),
            )
        )
        self.initiator = initiator
        self.first_execution_run_id = first_execution_run_id

    async def describe(self) -> SimpleNamespace:
        """Return pending attempts."""
        return self.description

    async def fetch_history_events(self, *, page_size: int) -> AsyncIterator[SimpleNamespace]:
        """Return the first start event."""
        assert page_size == 1
        yield SimpleNamespace(
            workflow_execution_started_event_attributes=SimpleNamespace(
                initiator=self.initiator,
                first_execution_run_id=self.first_execution_run_id,
            )
        )


def execution(
    workflow_id: str,
    run_id: str,
    status: WorkflowExecutionStatus,
    *,
    first_run_id: str | None = None,
    close_time: datetime | None = None,
) -> WorkflowExecution:
    """Create a Visibility run without SDK network calls."""
    return cast(
        WorkflowExecution,
        SimpleNamespace(
            id=workflow_id,
            run_id=run_id,
            status=status,
            close_time=close_time,
            raw_info=SimpleNamespace(first_run_id=first_run_id or ""),
        ),
    )


class FakeClient:
    """Return configured running and terminal runs."""

    def __init__(
        self,
        running: list[WorkflowExecution],
        completed: list[WorkflowExecution],
        failed: list[WorkflowExecution],
        handles: dict[str, FakeHandle],
    ) -> None:
        """Store the three Visibility groups."""
        self.running = running
        self.completed = completed
        self.failed = failed
        self.handles = handles

    def list_workflows(self, query: str) -> AsyncIterator[WorkflowExecution]:
        """Yield the appropriate group for a Visibility query."""
        if query.startswith('ExecutionStatus = "Running"'):
            group = self.running
        elif query.startswith('ExecutionStatus = "Completed"'):
            group = self.completed
        else:
            group = self.failed

        async def yield_group() -> AsyncIterator[WorkflowExecution]:
            for item in group:
                yield item

        return yield_group()

    def get_workflow_handle(self, workflow_id: str, *, run_id: str) -> FakeHandle:
        """Return the matching fake description."""
        del workflow_id
        return self.handles[run_id]


async def test_activity_and_workflow_task_retries_drive_yellow_and_red() -> None:
    """A retry is yellow; three failed attempts add red, independently of green."""
    client = FakeClient(
        running=[
            execution("healthy", "run-1", WorkflowExecutionStatus.RUNNING),
            execution("recovering", "run-2", WorkflowExecutionStatus.RUNNING),
            execution("stuck", "run-3", WorkflowExecutionStatus.RUNNING),
        ],
        completed=[],
        failed=[],
        handles={
            "run-1": FakeHandle(0, 0, 0),
            "run-2": FakeHandle(2, 0, 0),
            "run-3": FakeHandle(0, 4, 0),
        },
    )
    source = TemporalVisibilitySource(cast(Client, client), "example.account")

    result = await source.get_snapshot(datetime.now(UTC) - timedelta(seconds=60))

    assert result.desired_states() == LightStates(red=True, yellow=True, green=True)
    assert {item.workflow_id for item in result.retrying} == {"recovering", "stuck"}
    assert [item.workflow_id for item in result.errors] == ["stuck"]
    assert result.errors[0].url.endswith("/workflows/stuck/run-3")


async def test_workflow_retry_is_yellow_and_prior_failure_is_red_until_recovery() -> None:
    """A later successful run suppresses the earlier failed attempt's red."""
    failed_at = datetime(2026, 9, 25, 18, 29, tzinfo=UTC)
    retry = execution("job", "run-2", WorkflowExecutionStatus.RUNNING)
    failed = execution("job", "run-1", WorkflowExecutionStatus.FAILED, close_time=failed_at)
    client = FakeClient(
        running=[retry],
        completed=[],
        failed=[failed],
        handles={
            "run-1": FakeHandle(0, 0, 0, "run-1"),
            "run-2": FakeHandle(0, 0, CONTINUE_AS_NEW_INITIATOR_RETRY, "run-1"),
        },
    )
    source = TemporalVisibilitySource(cast(Client, client), "example.account")

    during_retry = await source.get_snapshot(failed_at - timedelta(seconds=1))
    assert during_retry.desired_states() == LightStates(red=True, yellow=True, green=False)

    client.running = []
    client.completed = [
        execution(
            "job",
            "run-2",
            WorkflowExecutionStatus.COMPLETED,
            close_time=failed_at + timedelta(seconds=10),
        )
    ]
    recovered = await source.get_snapshot(failed_at - timedelta(seconds=1))
    assert recovered.desired_states() == LightStates(red=False, yellow=False, green=True)


async def test_continue_as_new_is_healthy_and_third_activity_failure_is_red() -> None:
    """A normal run chain is not a retry; repeated Activity failures need attention."""
    client = FakeClient(
        running=[
            execution("continued", "run-2", WorkflowExecutionStatus.RUNNING, first_run_id="run-1"),
            execution("stuck", "run-3", WorkflowExecutionStatus.RUNNING),
        ],
        completed=[],
        failed=[],
        handles={
            "run-2": FakeHandle(0, 0, 1),
            "run-3": FakeHandle(4, 0, 0),
        },
    )
    source = TemporalVisibilitySource(cast(Client, client), "example.account")

    result = await source.get_snapshot(datetime.now(UTC) - timedelta(seconds=60))

    assert [item.workflow_id for item in result.healthy] == ["continued"]
    assert [item.workflow_id for item in result.retrying] == ["stuck"]
    assert [item.workflow_id for item in result.errors] == ["stuck"]


async def test_unrelated_completed_run_does_not_hide_failure_with_reused_id() -> None:
    """Only a success in the same retry chain clears an earlier failed run."""
    failed_at = datetime(2026, 9, 25, 18, 29, tzinfo=UTC)
    client = FakeClient(
        running=[],
        completed=[
            execution(
                "reused-id",
                "run-2",
                WorkflowExecutionStatus.COMPLETED,
                close_time=failed_at + timedelta(seconds=10),
            )
        ],
        failed=[
            execution("reused-id", "run-1", WorkflowExecutionStatus.FAILED, close_time=failed_at)
        ],
        handles={
            "run-1": FakeHandle(0, 0, 0, "run-1"),
            "run-2": FakeHandle(0, 0, 0, "run-2"),
        },
    )
    source = TemporalVisibilitySource(cast(Client, client), "example.account")

    result = await source.get_snapshot(failed_at - timedelta(seconds=1))

    assert result.desired_states() == LightStates(red=True, yellow=False, green=True)
