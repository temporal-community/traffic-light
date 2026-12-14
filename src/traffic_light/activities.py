"""Temporal Activities that own access to the relay controller."""

import asyncio

from temporalio import activity

from traffic_light.model import LightStates, SetLightsCommand
from traffic_light.relay import RelayAuthority


class RelayActivities:
    """Standalone Activity methods for one relay controller."""

    def __init__(self, authority: RelayAuthority) -> None:
        """Create Activities for a physical or fake controller.

        :param authority: Shared Pi relay authority and command fence.
        """
        self._authority = authority

    @activity.defn(name="get_light_state")
    async def get_light_state(self) -> LightStates:
        """Read the physical source-of-truth state.

        :returns: Confirmed state of every relay.
        """
        return await asyncio.to_thread(self._authority.get_states)

    @activity.defn(name="set_lights")
    async def set_lights(self, command: SetLightsCommand) -> LightStates:
        """Set every relay from one absolute snapshot.

        :param command: Desired state and current command epoch.
        :returns: Confirmed state of every relay.
        """
        return await asyncio.to_thread(
            self._authority.set_states_if_epoch, command.epoch, command.states
        )
