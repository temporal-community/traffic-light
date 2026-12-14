"""Shared domain types for traffic-light commands and state."""

from collections.abc import Mapping
from dataclasses import asdict, dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Final


class LightColor(StrEnum):
    """A controllable traffic-light color."""

    GREEN = "green"
    YELLOW = "yellow"
    RED = "red"


GPIO_BY_COLOR: Final[Mapping[LightColor, int]] = MappingProxyType(
    {
        LightColor.GREEN: 26,
        LightColor.YELLOW: 20,
        LightColor.RED: 21,
    }
)


@dataclass(frozen=True, slots=True)
class LightStates:
    """Confirmed on/off state for every light."""

    red: bool
    yellow: bool
    green: bool

    def as_dict(self) -> dict[str, bool]:
        """Return a JSON-compatible state mapping.

        :returns: Boolean state keyed by stable color name.
        """
        return asdict(self)


@dataclass(frozen=True, slots=True)
class SetLightsCommand:
    """Complete GPIO state plus the Pi mode epoch that authorized it."""

    states: LightStates
    epoch: str


def pin_is_on(level: str) -> bool:
    """Interpret an active-low GPIO level.

    :param level: Pin level reported as ``hi`` or ``lo``.
    :returns: ``True`` when the relay is energized.
    :raises ValueError: If the level is not recognized.
    """
    normalized_level = level.lower()
    if normalized_level == "lo":
        return True
    if normalized_level == "hi":
        return False
    raise ValueError(f"Unsupported GPIO level: {level}")
