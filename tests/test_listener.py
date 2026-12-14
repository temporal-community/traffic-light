"""Tests for the Pi-owned monitor and manual mode."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from traffic_light.listener import (
    ListenerModeError,
    TrafficLightCoordinator,
    WorkflowSignal,
    WorkflowSnapshot,
)
from traffic_light.model import LightStates
from traffic_light.relay import RelayAuthority

OFF = LightStates(red=False, yellow=False, green=False)
NOW = datetime(2026, 9, 25, 18, 30, tzinfo=UTC)


def fixed_clock() -> datetime:
    """Return a stable UTC instant."""
    return NOW


def signal(reason: str) -> WorkflowSignal:
    """Create a small identified Workflow run."""
    return WorkflowSignal(reason, f"{reason}-run", reason)


def snapshot(
    *,
    healthy: bool = False,
    retrying: bool = False,
    completed: bool = False,
    failed: bool = False,
) -> WorkflowSnapshot:
    """Create one observed namespace snapshot."""
    return WorkflowSnapshot(
        healthy=(signal("Running"),) if healthy else (),
        retrying=(signal("Activity retry"),) if retrying else (),
        completed=(signal("Completed"),) if completed else (),
        errors=(signal("Failed"),) if failed else (),
        observed_at=NOW,
    )


class FakeRelay:
    """Record actual GPIO state without touching pins."""

    def __init__(self) -> None:
        """Start all lamps off."""
        self.states = OFF

    def set_states(self, states: LightStates) -> LightStates:
        """Apply a local state."""
        self.states = states
        return states

    def get_states(self) -> LightStates:
        """Read local state."""
        return self.states


class FakeLightService:
    """Record commands that would become Standalone Activities."""

    def __init__(self, authority: RelayAuthority) -> None:
        """Keep the shared Pi authority."""
        self.authority = authority
        self.commands: list[LightStates] = []
        self.fail = False

    async def set_lights(self, states: LightStates) -> LightStates:
        """Apply a confirmed Temporal command or simulate Cloud failure."""
        self.commands.append(states)
        if self.fail:
            raise RuntimeError("Cloud unavailable")
        return self.authority.set_states_if_epoch(self.authority.epoch, states)


class FakeWorkflowSource:
    """Return a configured namespace snapshot."""

    def __init__(self) -> None:
        """Begin idle and connected."""
        self.result = snapshot()
        self.error: Exception | None = None
        self.cutoffs: list[datetime] = []

    async def get_snapshot(self, terminal_after: datetime) -> WorkflowSnapshot:
        """Record the cutoff and return the configured result."""
        self.cutoffs.append(terminal_after)
        if self.error is not None:
            raise self.error
        return self.result


def coordinator(
    light_service: FakeLightService,
    source: FakeWorkflowSource,
    authority: RelayAuthority,
    *,
    state_path: Path | None = None,
) -> TrafficLightCoordinator:
    """Build the production coordinator with fake side effects."""
    if state_path is None:
        return TrafficLightCoordinator(
            light_service, source, authority, namespace="example.account", clock=fixed_clock
        )
    return TrafficLightCoordinator(
        light_service,
        source,
        authority,
        namespace="example.account",
        state_path=state_path,
        clock=fixed_clock,
    )


async def test_boot_enters_monitoring_and_applies_independent_colors() -> None:
    """Pi boot starts monitoring without a browser or Mac."""
    authority = RelayAuthority(FakeRelay())
    service = FakeLightService(authority)
    source = FakeWorkflowSource()
    source.result = snapshot(healthy=True, retrying=True, failed=True)
    monitor = coordinator(service, source, authority)

    await monitor.initialize()

    assert monitor.status().listening is True
    assert monitor.status().confirmed_states == LightStates(red=True, yellow=True, green=True)
    assert service.commands == [LightStates(red=True, yellow=True, green=True)]
    assert source.cutoffs == [NOW - timedelta(seconds=60)]


async def test_manual_mode_starts_off_and_survives_cloud_outage() -> None:
    """Manual mode rejects monitor ownership and falls back to local GPIO."""
    authority = RelayAuthority(FakeRelay())
    service = FakeLightService(authority)
    source = FakeWorkflowSource()
    source.result = snapshot(retrying=True)
    monitor = coordinator(service, source, authority)
    await monitor.initialize()

    await monitor.stop_listening()
    service.fail = True
    requested = LightStates(red=False, yellow=False, green=True)
    confirmed = await monitor.set_manual_state(requested)

    assert monitor.status().listening is False
    assert confirmed == requested
    assert authority.get_states() == requested


async def test_manual_commands_are_rejected_during_monitoring() -> None:
    """A manual request cannot override the Pi's monitored mode."""
    authority = RelayAuthority(FakeRelay())
    monitor = coordinator(FakeLightService(authority), FakeWorkflowSource(), authority)

    with pytest.raises(ListenerModeError):
        await monitor.set_manual_state(LightStates(red=True, yellow=False, green=False))


async def test_returning_to_monitoring_clears_manual_lights_before_poll() -> None:
    """Manual lamps cannot linger if the first new Cloud poll fails."""
    authority = RelayAuthority(FakeRelay())
    service = FakeLightService(authority)
    source = FakeWorkflowSource()
    monitor = coordinator(service, source, authority)
    await monitor.stop_listening()
    await monitor.set_manual_state(LightStates(red=False, yellow=True, green=False))
    source.error = RuntimeError("Cloud unavailable")

    await monitor.start_listening()

    assert authority.get_states() == OFF
    assert monitor.status().listening is True


async def test_three_visibility_failures_set_local_red_and_recovery_clears_it() -> None:
    """Cloud outage turns red on locally and a good poll restores live status."""
    authority = RelayAuthority(FakeRelay())
    service = FakeLightService(authority)
    source = FakeWorkflowSource()
    source.error = RuntimeError("Cloud unavailable")
    monitor = coordinator(service, source, authority)

    for _attempt in range(3):
        await monitor.poll_once()
    assert authority.get_states() == LightStates(red=True, yellow=False, green=False)
    assert monitor.status().error == "Cloud unavailable"

    source.error = None
    source.result = snapshot(healthy=True)
    await monitor.poll_once()
    assert authority.get_states() == LightStates(red=False, yellow=False, green=True)
    assert monitor.status().error is None


async def test_three_failed_activity_dispatches_set_local_red() -> None:
    """A missing GPIO worker cannot leave stale healthy lights indefinitely."""
    authority = RelayAuthority(FakeRelay())
    service = FakeLightService(authority)
    service.fail = True
    source = FakeWorkflowSource()
    source.result = snapshot(healthy=True)
    monitor = coordinator(service, source, authority)

    for _attempt in range(3):
        await monitor.poll_once()

    assert authority.get_states() == LightStates(red=True, yellow=False, green=False)
    assert monitor.status().error == "Cloud unavailable"


async def test_manual_mode_uses_immediate_local_gpio_after_known_cloud_outage() -> None:
    """Switching to Manual mode does not wait for a doomed Cloud Activity."""
    authority = RelayAuthority(FakeRelay())
    service = FakeLightService(authority)
    source = FakeWorkflowSource()
    source.error = RuntimeError("Cloud unavailable")
    monitor = coordinator(service, source, authority)
    for _attempt in range(3):
        await monitor.poll_once()

    await monitor.stop_listening()
    await monitor.set_manual_state(LightStates(red=False, yellow=True, green=False))

    assert service.commands == []
    assert authority.get_states() == LightStates(red=False, yellow=True, green=False)


async def test_clear_watermark_survives_pi_restart(tmp_path: Path) -> None:
    """Acknowledged recent terminal events stay hidden after a Pi reboot."""
    state_path = Path(tmp_path) / "clear-at"
    authority = RelayAuthority(FakeRelay())
    source = FakeWorkflowSource()
    monitor = coordinator(FakeLightService(authority), source, authority, state_path=state_path)

    await monitor.clear_terminal_states()
    rebooted = coordinator(FakeLightService(authority), source, authority, state_path=state_path)
    await rebooted.poll_once()

    assert source.cutoffs[-1] == NOW
