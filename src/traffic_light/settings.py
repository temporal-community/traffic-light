"""Environment-backed runtime settings shared by both processes."""

import os
from dataclasses import dataclass
from pathlib import Path

import certifi
from dotenv import load_dotenv
from temporalio.client import Client
from temporalio.service import TLSConfig


@dataclass(frozen=True, slots=True)
class RuntimeSettings:
    """Runtime connection and web binding settings."""

    temporal_address: str
    temporal_namespace: str
    temporal_api_key: str | None
    web_host: str
    web_port: int

    @classmethod
    def from_environment(cls, *, load_file: bool = True) -> "RuntimeSettings":
        """Load settings from environment variables with safe defaults.

        :param load_file: Whether to read a git-ignored ``.env`` first.
        :returns: Parsed runtime settings.
        """
        if load_file:
            load_dotenv()
        return cls(
            temporal_address=os.environ.get("TEMPORAL_ADDRESS", "127.0.0.1:7233"),
            temporal_namespace=os.environ.get("TEMPORAL_NAMESPACE", "default"),
            temporal_api_key=os.environ.get("TEMPORAL_API_KEY") or None,
            web_host=os.environ.get("TRAFFIC_LIGHT_WEB_HOST", "127.0.0.1"),
            web_port=int(os.environ.get("TRAFFIC_LIGHT_WEB_PORT", "8000")),
        )


async def connect_temporal(settings: RuntimeSettings, *, lazy: bool = False) -> Client:
    """Connect to local Temporal or Temporal Cloud from shared settings.

    :param settings: Runtime connection settings.
    :param lazy: Delay network connection for the web/monitor client only.
    :returns: Connected Temporal client.
    """
    tls_config = None
    if settings.temporal_api_key is not None:
        tls_config = TLSConfig(server_root_ca_cert=Path(certifi.where()).read_bytes())
    return await Client.connect(
        settings.temporal_address,
        namespace=settings.temporal_namespace,
        api_key=settings.temporal_api_key,
        tls=tls_config,
        lazy=lazy,
    )
