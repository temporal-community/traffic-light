"""Pi-local FastAPI application for manual and monitoring control."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Final, Protocol

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from traffic_light.listener import ListenerModeError, ListeningStatus
from traffic_light.model import LightStates

STATIC_DIRECTORY: Final = Path(__file__).parent / "static"


class LightService(Protocol):
    """Coordinate manual and listening-mode traffic-light state."""

    async def set_manual_state(self, states: LightStates) -> LightStates:
        """Set all lights manually and return confirmed state."""
        ...

    async def get_light_state(self) -> LightStates:
        """Return confirmed state for every light."""
        ...

    def status(self) -> ListeningStatus:
        """Return current listening status."""
        ...

    async def start_listening(self) -> ListeningStatus:
        """Enable listening mode."""
        ...

    async def stop_listening(self) -> ListeningStatus:
        """Disable listening mode and force all lights off."""
        ...

    async def clear_terminal_states(self) -> ListeningStatus:
        """Acknowledge current terminal Workflow states."""
        ...

    async def initialize(self) -> None:
        """Establish the safe startup state."""
        ...

    async def run_poll_loop(self) -> None:
        """Poll Temporal until cancelled."""
        ...

    async def shutdown(self) -> None:
        """Establish the best-effort safe shutdown state."""
        ...


def create_app(light_service: LightService) -> FastAPI:
    """Create the Pi-local control API.

    :param light_service: Temporal-backed or fake command service.
    :returns: Configured FastAPI application.
    """

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        del application
        await light_service.initialize()
        poll_task = asyncio.create_task(light_service.run_poll_loop())
        try:
            yield
        finally:
            poll_task.cancel()
            with suppress(asyncio.CancelledError):
                await poll_task
            await light_service.shutdown()

    app = FastAPI(title="Temporal Traffic Light", lifespan=lifespan)
    app.mount("/static", StaticFiles(directory=STATIC_DIRECTORY), name="static")

    @app.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        return FileResponse(STATIC_DIRECTORY / "index.html")

    @app.get("/api/lights", response_model=LightStates)
    async def get_lights() -> LightStates:
        return await light_service.get_light_state()

    @app.put("/api/lights", response_model=LightStates)
    async def set_lights(states: LightStates) -> LightStates:
        try:
            return await light_service.set_manual_state(states)
        except ListenerModeError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error

    @app.get("/api/listener", response_model=ListeningStatus)
    async def get_listener() -> ListeningStatus:
        return light_service.status()

    @app.post("/api/listener/start", response_model=ListeningStatus)
    async def start_listener() -> ListeningStatus:
        return await light_service.start_listening()

    @app.post("/api/listener/stop", response_model=ListeningStatus)
    async def stop_listener() -> ListeningStatus:
        return await light_service.stop_listening()

    @app.post("/api/listener/clear", response_model=ListeningStatus)
    async def clear_listener() -> ListeningStatus:
        try:
            return await light_service.clear_terminal_states()
        except ListenerModeError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error

    return app
