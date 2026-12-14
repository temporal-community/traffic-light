"""Tests for GPIO relay control without hardware access."""

from collections.abc import Sequence

from traffic_light.model import LightStates
from traffic_light.relay import PinctrlRelayController, parse_pinctrl_level


class RecordingRunner:
    """Record pinctrl commands and return configured pin levels."""

    def __init__(self) -> None:
        """Initialize an empty command log with every pin high."""
        self.commands: list[tuple[str, ...]] = []
        self.levels = {26: "hi", 20: "hi", 21: "hi"}

    def __call__(self, command: Sequence[str]) -> str:
        """Emulate the pinctrl subset used by the controller."""
        normalized_command = tuple(command)
        self.commands.append(normalized_command)
        pinctrl_index = next(
            index
            for index, argument in enumerate(normalized_command)
            if argument.endswith("/pinctrl")
        )
        action_index = pinctrl_index + 1
        action = normalized_command[action_index]
        pin = int(normalized_command[action_index + 1])
        if action == "set":
            self.levels[pin] = {"dl": "lo", "dh": "hi"}[normalized_command[-1]]
            return ""
        return f"{pin}: op -- -- | {self.levels[pin]} // GPIO{pin} = output"


def test_parse_pinctrl_level_extracts_active_level() -> None:
    """Readback parsing uses the level after the pinctrl separator."""
    assert parse_pinctrl_level("26: op -- -- | hi // GPIO26 = output") == "hi"
    assert parse_pinctrl_level("21: op -- -- | lo // GPIO21 = output") == "lo"


def test_set_states_writes_one_complete_absolute_snapshot() -> None:
    """A batch command writes every channel before returning its readback."""
    runner = RecordingRunner()
    controller = PinctrlRelayController(runner=runner)

    states = controller.set_states(LightStates(red=True, yellow=False, green=True))

    assert states == LightStates(red=True, yellow=False, green=True)
    assert runner.commands[:3] == [
        ("sudo", "-n", "/usr/bin/pinctrl", "set", "26", "op", "dl"),
        ("sudo", "-n", "/usr/bin/pinctrl", "set", "20", "op", "dh"),
        ("sudo", "-n", "/usr/bin/pinctrl", "set", "21", "op", "dl"),
    ]


def test_all_off_drives_every_channel_high() -> None:
    """The safe state explicitly drives every active-low channel high."""
    runner = RecordingRunner()
    runner.levels = {26: "lo", 20: "lo", 21: "lo"}
    controller = PinctrlRelayController(runner=runner)

    states = controller.all_off()

    assert states == LightStates(red=False, yellow=False, green=False)
    for pin in (26, 20, 21):
        assert ("sudo", "-n", "/usr/bin/pinctrl", "set", str(pin), "op", "dh") in runner.commands
