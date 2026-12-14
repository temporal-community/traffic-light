"""Relay controller backed by Raspberry Pi ``pinctrl`` commands."""

import re
import subprocess
import threading
from collections.abc import Sequence
from typing import Final, Protocol
from uuid import uuid4

from traffic_light.model import GPIO_BY_COLOR, LightColor, LightStates, pin_is_on

PINCTRL_PATH: Final = "/usr/bin/pinctrl"
PINCTRL_LEVEL_PATTERN: Final = re.compile(r"\|\s+(hi|lo)\b")


class CommandRunner(Protocol):
    """Execute a system command and return standard output."""

    def __call__(self, command: Sequence[str]) -> str:
        """Run one command.

        :param command: Program and arguments to execute.
        :returns: Captured standard output.
        """
        ...


class StaleRelayCommand(RuntimeError):
    """A delayed Activity belongs to an obsolete control epoch."""


class StateRelay(Protocol):
    """Minimal complete-state GPIO interface used by the Pi authority."""

    def set_states(self, states: LightStates) -> LightStates:
        """Set every channel and return the confirmed state."""
        ...

    def get_states(self) -> LightStates:
        """Read and return every channel."""
        ...


class RelayAuthority:
    """Serialize GPIO access and fence delayed Temporal commands."""

    def __init__(self, controller: StateRelay) -> None:
        """Wrap the single physical relay controller."""
        self._controller = controller
        self._lock = threading.RLock()
        self._epoch = uuid4().hex

    @property
    def epoch(self) -> str:
        """Return the current command epoch."""
        with self._lock:
            return self._epoch

    def invalidate(self) -> str:
        """Reject commands issued before a mode change."""
        with self._lock:
            self._epoch = uuid4().hex
            return self._epoch

    def set_states_if_epoch(self, epoch: str, states: LightStates) -> LightStates:
        """Apply a Temporal command only while its epoch is current."""
        with self._lock:
            if epoch != self._epoch:
                raise StaleRelayCommand("Relay command belongs to a previous mode")
            return self._controller.set_states(states)

    def force_states(self, states: LightStates) -> LightStates:
        """Apply a local fallback and invalidate queued Temporal commands."""
        with self._lock:
            self._epoch = uuid4().hex
            return self._controller.set_states(states)

    def get_states(self) -> LightStates:
        """Read all GPIO pins while holding the shared controller lock."""
        with self._lock:
            return self._controller.get_states()


def run_command(command: Sequence[str]) -> str:
    """Execute a pinctrl command.

    :param command: Program and arguments to execute.
    :returns: Captured standard output.
    :raises subprocess.CalledProcessError: If the command fails.
    """
    completed_process = subprocess.run(
        tuple(command),
        check=True,
        capture_output=True,
        text=True,
    )
    return completed_process.stdout


def parse_pinctrl_level(output: str) -> str:
    """Extract the reported pin level from ``pinctrl get`` output.

    :param output: One line emitted by ``pinctrl get``.
    :returns: ``hi`` or ``lo``.
    :raises ValueError: If no pin level can be found.
    """
    level_match = PINCTRL_LEVEL_PATTERN.search(output)
    if level_match is None:
        raise ValueError(f"Could not parse pinctrl output: {output!r}")
    return level_match.group(1)


class PinctrlRelayController:
    """Control the active-low Waveshare relays using ``pinctrl``."""

    def __init__(self, runner: CommandRunner = run_command) -> None:
        """Create a relay controller.

        :param runner: Injectable system-command runner.
        """
        self._runner = runner

    def get_states(self) -> LightStates:
        """Read the physical GPIO level for every relay.

        :returns: Confirmed active-low state of every light.
        """
        states = {
            color: pin_is_on(self._get_pin_level(pin)) for color, pin in GPIO_BY_COLOR.items()
        }
        return LightStates(
            red=states[LightColor.RED],
            yellow=states[LightColor.YELLOW],
            green=states[LightColor.GREEN],
        )

    def set_states(self, states: LightStates) -> LightStates:
        """Set every relay to one absolute desired snapshot.

        :param states: Desired state of all three relays.
        :returns: Confirmed state of every relay.
        """
        desired_by_color = {
            LightColor.RED: states.red,
            LightColor.YELLOW: states.yellow,
            LightColor.GREEN: states.green,
        }
        for color, pin in GPIO_BY_COLOR.items():
            self._set_pin(pin, "dl" if desired_by_color[color] else "dh")
        return self.get_states()

    def all_off(self) -> LightStates:
        """Drive every channel high and return the safe-state snapshot.

        :returns: Confirmed state of every relay.
        """
        for pin in GPIO_BY_COLOR.values():
            self._set_pin(pin, "dh")
        return self.get_states()

    def _set_pin(self, pin: int, level: str) -> None:
        self._runner(("sudo", "-n", PINCTRL_PATH, "set", str(pin), "op", level))

    def _get_pin_level(self, pin: int) -> str:
        output = self._runner((PINCTRL_PATH, "get", str(pin)))
        return parse_pinctrl_level(output)
