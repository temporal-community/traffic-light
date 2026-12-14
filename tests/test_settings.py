"""Tests for shared runtime environment configuration."""

import pytest

from traffic_light.settings import RuntimeSettings


def test_settings_use_safe_local_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    """The web UI is loopback-only and Temporal uses its default port."""
    for variable_name in (
        "TEMPORAL_ADDRESS",
        "TEMPORAL_NAMESPACE",
        "TEMPORAL_API_KEY",
        "TRAFFIC_LIGHT_WEB_HOST",
        "TRAFFIC_LIGHT_WEB_PORT",
    ):
        monkeypatch.delenv(variable_name, raising=False)

    settings = RuntimeSettings.from_environment(load_file=False)

    assert settings.temporal_address == "127.0.0.1:7233"
    assert settings.temporal_namespace == "default"
    assert settings.temporal_api_key is None
    assert settings.web_host == "127.0.0.1"
    assert settings.web_port == 8000


def test_settings_accept_pi_worker_temporal_address(monkeypatch: pytest.MonkeyPatch) -> None:
    """The Pi can target its Cloud namespace through environment variables."""
    monkeypatch.setenv("TEMPORAL_ADDRESS", "192.0.2.10:7233")

    monkeypatch.setenv("TEMPORAL_NAMESPACE", "example.account")
    monkeypatch.setenv("TEMPORAL_API_KEY", "test-key")

    settings = RuntimeSettings.from_environment(load_file=False)

    assert settings.temporal_address == "192.0.2.10:7233"
    assert settings.temporal_namespace == "example.account"
    assert settings.temporal_api_key == "test-key"
