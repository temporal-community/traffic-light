"""Tests for the shared traffic-light domain model."""

from traffic_light.model import GPIO_BY_COLOR, LightColor, LightStates, pin_is_on


def test_gpio_mapping_matches_validated_waveshare_channels() -> None:
    """Each color maps to the hardware channel validated during bring-up."""
    assert GPIO_BY_COLOR == {
        LightColor.GREEN: 26,
        LightColor.YELLOW: 20,
        LightColor.RED: 21,
    }


def test_pin_is_on_treats_low_as_active() -> None:
    """The Waveshare relay board reports a low GPIO as energized."""
    assert pin_is_on("lo") is True
    assert pin_is_on("hi") is False


def test_states_serialize_with_stable_color_names() -> None:
    """The API payload uses one predictable boolean per color."""
    states = LightStates(red=True, yellow=False, green=True)

    assert states.as_dict() == {"red": True, "yellow": False, "green": True}
