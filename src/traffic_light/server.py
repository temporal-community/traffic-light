"""Entrypoint for the Pi-hosted monitor, worker, and local web server."""

import asyncio
import logging
from contextlib import suppress
from pathlib import Path

import uvicorn
from temporalio.worker import Worker

from traffic_light.activities import RelayActivities
from traffic_light.listener import ALL_OFF, TemporalVisibilitySource, TrafficLightCoordinator
from traffic_light.relay import PinctrlRelayController, RelayAuthority
from traffic_light.service import TASK_QUEUE, TemporalLightService
from traffic_light.settings import RuntimeSettings, connect_temporal
from traffic_light.web import create_app

LOGGER = logging.getLogger(__name__)


async def run_server(settings: RuntimeSettings) -> None:
    """Run the Pi's GPIO worker and loopback control panel together.

    :param settings: Runtime connection and binding settings.
    """
    controller = PinctrlRelayController()
    authority = RelayAuthority(controller)
    await asyncio.to_thread(authority.force_states, ALL_OFF)
    temporal_client = await connect_temporal(settings, lazy=True)
    light_service = TemporalLightService(temporal_client, lambda: authority.epoch)
    coordinator = TrafficLightCoordinator(
        light_service,
        TemporalVisibilitySource(temporal_client, settings.temporal_namespace),
        authority,
        namespace=settings.temporal_namespace,
        state_path=Path(".traffic-light-clear-at"),
    )
    activities = RelayActivities(authority)

    async def run_worker() -> None:
        """Restart the Cloud poller if its process-level run fails."""
        while True:
            try:
                worker_client = await connect_temporal(settings)
                worker = Worker(
                    worker_client,
                    task_queue=TASK_QUEUE,
                    activities=[activities.set_lights, activities.get_light_state],
                    max_concurrent_activities=1,
                )
                await worker.run()
            except asyncio.CancelledError:
                raise
            except Exception:
                LOGGER.exception("Pi Temporal worker stopped; retrying connection")
                await asyncio.sleep(5)

    app = create_app(coordinator)
    config = uvicorn.Config(
        app,
        host=settings.web_host,
        port=settings.web_port,
        log_level="info",
    )
    worker_task = asyncio.create_task(run_worker())
    try:
        await uvicorn.Server(config).serve()
    finally:
        worker_task.cancel()
        with suppress(asyncio.CancelledError):
            await worker_task
        await coordinator.shutdown()


def main() -> None:
    """Run the Pi-hosted monitor until interrupted."""
    asyncio.run(run_server(RuntimeSettings.from_environment()))


if __name__ == "__main__":
    main()
