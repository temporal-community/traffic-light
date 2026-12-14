"""Tests for Standalone Activity behavior."""

from traffic_light.activities import RelayActivities
from traffic_light.model import LightColor, LightStates, SetLightsCommand
from traffic_light.relay import RelayAuthority


class FakeRelayController:
    """In-memory relay controller used by Activity tests."""

    def __init__(self) -> None:
        """Initialize every fake light as off."""
        self.states = {color: False for color in LightColor}

    def get_states(self) -> LightStates:
        """Return the current fake state snapshot."""
        return LightStates(
            red=self.states[LightColor.RED],
            yellow=self.states[LightColor.YELLOW],
            green=self.states[LightColor.GREEN],
        )

    def set_states(self, states: LightStates) -> LightStates:
        """Replace every fake relay state in one batch."""
        self.states = {
            LightColor.RED: states.red,
            LightColor.YELLOW: states.yellow,
            LightColor.GREEN: states.green,
        }
        return self.get_states()

    def all_off(self) -> LightStates:
        """Turn every fake relay off."""
        self.states = {color: False for color in LightColor}
        return self.get_states()


async def test_get_light_state_activity_reads_hardware_source_of_truth() -> None:
    """The read Activity reports the controller state without caching it."""
    controller = FakeRelayController()
    controller.set_states(LightStates(red=False, yellow=False, green=True))
    activities = RelayActivities(RelayAuthority(controller))

    states = await activities.get_light_state()

    assert states == LightStates(red=False, yellow=False, green=True)


async def test_set_lights_activity_applies_one_complete_snapshot() -> None:
    """The batch Activity delegates all three absolute states together."""
    authority = RelayAuthority(FakeRelayController())
    activities = RelayActivities(authority)
    desired = LightStates(red=True, yellow=True, green=False)

    states = await activities.set_lights(SetLightsCommand(states=desired, epoch=authority.epoch))

    assert states == desired
