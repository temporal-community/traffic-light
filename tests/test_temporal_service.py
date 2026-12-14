"""Tests for Standalone Activity dispatch configuration."""

from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import cast

from temporalio.client import Client
from temporalio.common import RetryPolicy

from traffic_light.model import LightStates, SetLightsCommand
from traffic_light.service import TASK_QUEUE, TemporalLightService


class RecordingTemporalClient:
    """Record the typed subset of Temporal Client calls used by the service."""

    def __init__(self) -> None:
        """Initialize an empty call log."""
        self.activity_ids: list[str] = []
        self.arguments: list[object] = []
        self.retry_policies: list[RetryPolicy] = []
        self.task_queues: list[str] = []

    async def execute_activity_method(
        self,
        activity_method: Callable[..., Awaitable[LightStates]],
        argument: object = None,
        *,
        id: str,
        task_queue: str,
        schedule_to_close_timeout: timedelta,
        start_to_close_timeout: timedelta,
        retry_policy: RetryPolicy,
        summary: str,
    ) -> LightStates:
        """Record one dispatch and return a confirmed all-off snapshot."""
        del activity_method, schedule_to_close_timeout, start_to_close_timeout, summary
        self.activity_ids.append(id)
        self.arguments.append(argument)
        self.retry_policies.append(retry_policy)
        self.task_queues.append(task_queue)
        return LightStates(red=False, yellow=False, green=False)


async def test_set_lights_dispatches_batch_activity_with_three_attempts() -> None:
    """A snapshot uses the shared queue, unique ID, and agreed retry limit."""
    recording_client = RecordingTemporalClient()
    service = TemporalLightService(cast(Client, recording_client), lambda: "epoch-1")
    desired = LightStates(red=True, yellow=False, green=True)

    await service.set_lights(desired)
    await service.set_lights(desired)

    assert recording_client.arguments == [
        SetLightsCommand(states=desired, epoch="epoch-1"),
        SetLightsCommand(states=desired, epoch="epoch-1"),
    ]
    assert recording_client.task_queues == [TASK_QUEUE, TASK_QUEUE]
    assert [policy.maximum_attempts for policy in recording_client.retry_policies] == [3, 3]
    assert len(set(recording_client.activity_ids)) == 2


async def test_get_state_dispatches_read_activity_without_input() -> None:
    """State refresh executes the generic read Activity on the same queue."""
    recording_client = RecordingTemporalClient()
    service = TemporalLightService(cast(Client, recording_client), lambda: "epoch-1")

    states = await service.get_light_state()

    assert states == LightStates(red=False, yellow=False, green=False)
    assert recording_client.arguments == [None]
    assert recording_client.task_queues == [TASK_QUEUE]
