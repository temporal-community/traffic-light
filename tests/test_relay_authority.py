"""Tests for local GPIO ownership and stale Temporal commands."""

import pytest

from traffic_light.model import LightStates
from traffic_light.relay import RelayAuthority, StaleRelayCommand


class FakeRelay:
    """A relay with confirmed in-memory state."""

    def __init__(self) -> None:
        """Start with every channel off."""
        self.states = LightStates(red=False, yellow=False, green=False)

    def set_states(self, states: LightStates) -> LightStates:
        """Apply one complete state."""
        self.states = states
        return states

    def get_states(self) -> LightStates:
        """Return the current state."""
        return self.states


def test_local_fallback_invalidates_queued_temporal_writes() -> None:
    """A late Activity cannot overwrite a manual or outage fallback command."""
    authority = RelayAuthority(FakeRelay())
    old_epoch = authority.epoch
    red = LightStates(red=True, yellow=False, green=False)
    green = LightStates(red=False, yellow=False, green=True)

    authority.force_states(red)

    with pytest.raises(StaleRelayCommand):
        authority.set_states_if_epoch(old_epoch, green)
    assert authority.get_states() == red


def test_previous_process_command_cannot_reach_restarted_relay() -> None:
    """A restart creates a new fence even before any mode switch."""
    previous = RelayAuthority(FakeRelay())
    restarted = RelayAuthority(FakeRelay())

    with pytest.raises(StaleRelayCommand):
        restarted.set_states_if_epoch(
            previous.epoch,
            LightStates(red=True, yellow=False, green=False),
        )
