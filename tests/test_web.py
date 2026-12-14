"""Tests for the Pi-local traffic-light API."""

import asyncio

from httpx import ASGITransport, AsyncClient

from traffic_light.listener import ListeningStatus, WorkflowCounts, WorkflowSignal
from traffic_light.model import LightStates
from traffic_light.web import create_app


class FakeLightService:
    """In-memory stand-in for Temporal Standalone Activity calls."""

    def __init__(self) -> None:
        """Initialize every color off with no recorded commands."""
        self.states = LightStates(red=False, yellow=False, green=False)
        self.commands: list[LightStates] = []
        self.listening = False

    async def set_manual_state(self, states: LightStates) -> LightStates:
        """Apply and record one complete manual command."""
        self.commands.append(states)
        self.states = states
        return states

    async def get_light_state(self) -> LightStates:
        """Return the current fake state."""
        return self.states

    def status(self) -> ListeningStatus:
        """Return the current fake listening status."""
        return ListeningStatus(
            listening=self.listening,
            namespace="example.account",
            counts=WorkflowCounts(healthy=0, retrying=0, completed=0, failed=0),
            last_success_at=None,
            error=None,
            confirmed_states=self.states,
            retrying_workflows=(),
            error_workflows=(),
        )

    async def start_listening(self) -> ListeningStatus:
        """Enable fake listening mode."""
        self.listening = True
        return self.status()

    async def stop_listening(self) -> ListeningStatus:
        """Disable fake listening mode."""
        self.listening = False
        self.states = LightStates(red=False, yellow=False, green=False)
        return self.status()

    async def clear_terminal_states(self) -> ListeningStatus:
        """Return status after a fake clear."""
        return self.status()

    async def initialize(self) -> None:
        """Initialize the fake in all-off manual mode."""
        self.states = LightStates(red=False, yellow=False, green=False)

    async def run_poll_loop(self) -> None:
        """Wait forever until the app lifespan cancels this fake loop."""
        await asyncio.Event().wait()

    async def shutdown(self) -> None:
        """Shut down the fake in all-off manual mode."""
        self.states = LightStates(red=False, yellow=False, green=False)


async def test_get_lights_returns_confirmed_source_of_truth() -> None:
    """The state endpoint returns the service snapshot."""
    service = FakeLightService()
    service.states = LightStates(red=False, yellow=False, green=True)
    transport = ASGITransport(app=create_app(service))
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/api/lights")

    assert response.status_code == 200
    assert response.json() == {"red": False, "yellow": False, "green": True}


async def test_set_light_waits_for_service_and_returns_complete_snapshot() -> None:
    """An absolute UI command returns the confirmed complete state."""
    service = FakeLightService()
    transport = ASGITransport(app=create_app(service))
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.put(
            "/api/lights", json={"red": False, "yellow": True, "green": False}
        )

    assert response.status_code == 200
    assert response.json() == {"red": False, "yellow": True, "green": False}
    assert service.commands == [LightStates(red=False, yellow=True, green=False)]


async def test_set_lights_rejects_incomplete_snapshot() -> None:
    """The API requires all three absolute states before dispatching."""
    service = FakeLightService()
    transport = ASGITransport(app=create_app(service))
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.put("/api/lights", json={"red": True})

    assert response.status_code == 422
    assert service.commands == []


async def test_listener_mode_endpoints_return_shared_server_state() -> None:
    """Monitor, status, clear, and manual mode share Pi-owned state."""
    service = FakeLightService()
    transport = ASGITransport(app=create_app(service))
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        start_response = await client.post("/api/listener/start")
        status_response = await client.get("/api/listener")
        clear_response = await client.post("/api/listener/clear")
        stop_response = await client.post("/api/listener/stop")

    assert start_response.json()["listening"] is True
    assert status_response.json()["listening"] is True
    assert status_response.json()["namespace"] == "example.account"
    assert clear_response.status_code == 200
    assert stop_response.json()["listening"] is False


async def test_root_serves_the_local_control_panel_and_reusable_script() -> None:
    """The app serves manual controls and the listening-mode interface."""
    service = FakeLightService()
    transport = ASGITransport(app=create_app(service))
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        page_response = await client.get("/")
        script_response = await client.get("/static/app.js")

    assert page_response.status_code == 200
    assert "Temporal Traffic Light" in page_response.text
    assert 'id="lights"' in page_response.text
    assert 'id="listen-toggle"' in page_response.text
    assert 'id="clear-terminal"' in page_response.text
    assert 'id="listener-stats"' in page_response.text
    assert 'id="namespace-name"' in page_response.text
    assert 'id="retrying-workflows"' in page_response.text
    assert 'id="error-workflows"' in page_response.text
    assert script_response.status_code == 200
    assert 'const LIGHTS = ["red", "yellow", "green"]' in script_response.text
    assert '"/api/listener/start"' in script_response.text
    assert '"/api/listener/clear"' in script_response.text


async def test_status_exposes_workflow_links_for_retry_and_error() -> None:
    """The web UI can identify the runs behind yellow and red."""
    workflow = WorkflowSignal(
        workflow_id="order-1",
        run_id="run-1",
        reason="Activity retry",
        url="https://cloud.temporal.io/namespaces/example/workflows/order-1/run-1",
    )

    class LinkedService(FakeLightService):
        """Return a monitor status with a retrying run."""

        def status(self) -> ListeningStatus:
            """Expose the linked Workflow signal."""
            original = super().status()
            return ListeningStatus(
                listening=True,
                namespace=original.namespace,
                counts=WorkflowCounts(healthy=0, retrying=1, completed=0, failed=1),
                last_success_at=original.last_success_at,
                error=None,
                confirmed_states=original.confirmed_states,
                retrying_workflows=(workflow,),
                error_workflows=(workflow,),
            )

    transport = ASGITransport(app=create_app(LinkedService()))
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/api/listener")

    assert response.status_code == 200
    assert response.json()["retrying_workflows"][0]["workflow_id"] == "order-1"
    assert response.json()["error_workflows"][0]["url"].endswith("/order-1/run-1")
