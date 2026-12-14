"""Temporal client service for Standalone Activity execution."""

from collections.abc import Callable
from datetime import timedelta
from typing import Final
from uuid import uuid4

from temporalio.client import Client
from temporalio.common import RetryPolicy

from traffic_light.activities import RelayActivities
from traffic_light.model import LightStates, SetLightsCommand

TASK_QUEUE: Final = "traffic-light-gpio"
SCHEDULE_TO_CLOSE_TIMEOUT: Final = timedelta(seconds=10)
START_TO_CLOSE_TIMEOUT: Final = timedelta(seconds=3)


def command_retry_policy() -> RetryPolicy:
    """Build the retry policy for idempotent absolute GPIO writes.

    :returns: Three-attempt policy with brief bounded backoff.
    """
    return RetryPolicy(
        initial_interval=timedelta(milliseconds=250),
        backoff_coefficient=2.0,
        maximum_interval=timedelta(seconds=1),
        maximum_attempts=3,
    )


class TemporalLightService:
    """Execute relay operations as Temporal Standalone Activities."""

    def __init__(self, client: Client, epoch_supplier: Callable[[], str]) -> None:
        """Create a light service.

        :param client: Connected Temporal client.
        """
        self._client = client
        self._epoch_supplier = epoch_supplier

    async def get_light_state(self) -> LightStates:
        """Execute a source-of-truth GPIO read and await its result.

        :returns: Confirmed state of all GPIO channels.
        """
        return await self._client.execute_activity_method(
            RelayActivities.get_light_state,
            id=f"get-light-state-{uuid4()}",
            task_queue=TASK_QUEUE,
            schedule_to_close_timeout=SCHEDULE_TO_CLOSE_TIMEOUT,
            start_to_close_timeout=START_TO_CLOSE_TIMEOUT,
            retry_policy=command_retry_policy(),
            summary="Read traffic-light GPIO state",
        )

    async def set_lights(self, states: LightStates) -> LightStates:
        """Execute one complete absolute relay-state command.

        :param states: Desired state of all three colors.
        :returns: Confirmed state of all GPIO channels.
        """
        enabled_colors = [color for color, enabled in states.as_dict().items() if enabled]
        summary = "Set traffic light: " + (", ".join(enabled_colors) or "all off")
        return await self._client.execute_activity_method(
            RelayActivities.set_lights,
            SetLightsCommand(states=states, epoch=self._epoch_supplier()),
            id=f"set-lights-{uuid4()}",
            task_queue=TASK_QUEUE,
            schedule_to_close_timeout=SCHEDULE_TO_CLOSE_TIMEOUT,
            start_to_close_timeout=START_TO_CLOSE_TIMEOUT,
            retry_policy=command_retry_policy(),
            summary=summary,
        )
